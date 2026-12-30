"""Launch a computational action inside a capability-free Windows AppContainer.

Only the trusted launcher runs with the caller's token. It passes the existing
pipes through without reading the program. Attach the job and lowbox token at
creation so the worker never runs outside them, even during interpreter startup.
"""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from contextlib import ExitStack
import subprocess
import sys
import uuid

_HANDLE = w.HANDLE
_SIZE = c.c_size_t
_PTR = c.c_void_p
_PROCESS_TIME = 0x2
_ACTIVE_PROCESS = 0x8
_PROCESS_MEMORY = 0x100
_KILL_ON_JOB_CLOSE = 0x2000


class _BasicLimits(c.Structure):
    _fields_ = [("process_time", c.c_int64), ("job_time", c.c_int64), ("flags", w.DWORD),
                ("min_ws", _SIZE), ("max_ws", _SIZE), ("active", w.DWORD),
                ("affinity", _SIZE), ("priority", w.DWORD), ("scheduling", w.DWORD)]


class _Limits(c.Structure):
    _fields_ = [("basic", _BasicLimits), ("io", c.c_uint64 * 6),
                ("memory", _SIZE), ("job_memory", _SIZE), ("peak", _SIZE), ("job_peak", _SIZE)]


class _Capabilities(c.Structure):
    _fields_ = [("sid", _PTR), ("capabilities", _PTR), ("count", w.DWORD), ("reserved", w.DWORD)]


class _Startup(c.Structure):
    _fields_ = [("size", w.DWORD), ("reserved", _PTR), ("desktop", _PTR), ("title", _PTR),
                ("geometry", w.DWORD * 7), ("flags", w.DWORD), ("show", w.WORD),
                ("reserved_size", w.WORD), ("reserved_data", _PTR), ("stdin", _HANDLE),
                ("stdout", _HANDLE), ("stderr", _HANDLE), ("attributes", _PTR)]


class _Process(c.Structure):
    _fields_ = [("process", _HANDLE), ("thread", _HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


def _api(dll, name, result, *args):
    fn = getattr(c.WinDLL(dll, use_last_error=True), name)
    fn.restype = result
    fn.argtypes = args
    return fn


def _kernel(name, result, *args):
    return _api("kernel32", name, result, *args)


def _require(ok):
    if not ok:
        raise c.WinError(c.get_last_error())
    return ok


def system_environment():
    # Windows side-by-side assemblies require SystemRoot. Never inherit
    # credentials, proxy settings, PATH or Python startup configuration.
    path = c.create_unicode_buffer(32768)
    size = _kernel("GetSystemWindowsDirectoryW", w.UINT, w.LPWSTR, w.UINT)(path, len(path))
    if not 0 < size < len(path):
        raise OSError("system directory unavailable")
    return {"SystemRoot": path.value}


def _job(stack):
    job = _require(_kernel("CreateJobObjectW", _HANDLE, _PTR, w.LPCWSTR)(None, None))
    stack.callback(_kernel("CloseHandle", w.BOOL, _HANDLE), job)
    limits = _Limits()
    limits.basic.flags = _PROCESS_TIME | _ACTIVE_PROCESS | _PROCESS_MEMORY | _KILL_ON_JOB_CLOSE
    limits.basic.active = 1
    limits.basic.process_time = 4 * 10_000_000  # 100 ns units
    limits.memory = 256 << 20
    set_info = _kernel("SetInformationJobObject", w.BOOL, _HANDLE, w.DWORD, _PTR, w.DWORD)
    _require(set_info(job, 9, c.byref(limits), c.sizeof(limits)))
    return job


def _attributes(stack, handles, jobs):
    # A fresh SID per invocation. No profile creation, shared state or ACL changes.
    sid = _PTR()
    derive = _api("userenv", "DeriveAppContainerSidFromAppContainerName",
                  c.c_long, w.LPCWSTR, c.POINTER(_PTR))
    if derive("SynAction." + uuid.uuid4().hex, c.byref(sid)) != 0 or not sid.value:
        raise OSError("AppContainer SID unavailable")
    stack.callback(_api("advapi32", "FreeSid", _PTR, _PTR), sid)
    caps = _Capabilities(sid, None, 0, 0)
    init = _kernel("InitializeProcThreadAttributeList", w.BOOL, _PTR, w.DWORD, w.DWORD, _PTR)
    size = _SIZE()
    init(None, 3, 0, c.byref(size))
    if not size.value:
        raise OSError("process attributes unavailable")
    attrs = c.create_string_buffer(size.value)
    _require(init(attrs, 3, 0, c.byref(size)))
    stack.callback(_kernel("DeleteProcThreadAttributeList", None, _PTR), attrs)
    update = _kernel("UpdateProcThreadAttribute", w.BOOL, _PTR, w.DWORD, _SIZE, _PTR, _SIZE, _PTR, _PTR)
    for key, data in [(0x20002, handles), (0x20009, caps), (0x2000D, jobs)]:
        _require(update(attrs, 0, key, c.byref(data), c.sizeof(data), None, None))
    return attrs, caps  # keep attribute storage alive through CreateProcessW


def launch():
    """Invoked only in the short-lived, isolated Python launcher."""
    with ExitStack() as stack:
        jobs = (_HANDLE * 1)(_job(stack))
        std = _kernel("GetStdHandle", _HANDLE, w.DWORD)
        handles = (_HANDLE * 3)(*(std(n) for n in (-10, -11, -12)))
        inherit = _kernel("SetHandleInformation", w.BOOL, _HANDLE, w.DWORD, w.DWORD)
        for handle in handles:
            _require(inherit(handle, 1, 1))
        attrs, caps = _attributes(stack, handles, jobs)
        startup = _Startup()
        startup.size = c.sizeof(startup)
        startup.flags = 0x100  # STARTF_USESTDHANDLES
        startup.stdin, startup.stdout, startup.stderr = handles
        startup.attributes = c.addressof(attrs)
        process = _Process()
        entry = ("import sys; sys.path.insert(0,sys.argv[1]); "
                 "from synapse.syn_action import _worker; _worker()")
        args = [sys.executable, "-I", "-B", "-S", "-c", entry, sys.argv[1]]
        command = c.create_unicode_buffer(subprocess.list2cmdline(args))
        create = _kernel("CreateProcessW", w.BOOL, w.LPCWSTR, w.LPWSTR, _PTR, _PTR,
                         w.BOOL, w.DWORD, _PTR, w.LPCWSTR, _PTR, _PTR)
        # EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW
        _require(create(sys.executable, command, None, None, True, 0x08080000,
                        None, None, c.byref(startup), c.byref(process)))
        close = _kernel("CloseHandle", w.BOOL, _HANDLE)
        stack.callback(close, process.process)
        close(process.thread)
        if _kernel("WaitForSingleObject", w.DWORD, _HANDLE, w.DWORD)(process.process, 5500) != 0:
            raise OSError("action worker timeout")
        code = w.DWORD()
        _require(_kernel("GetExitCodeProcess", w.BOOL, _HANDLE, _PTR)(process.process, c.byref(code)))
        if code.value:
            raise OSError("action worker failed")


def verify_worker():
    """Verify kernel state before parsing input, including direct worker invocations."""
    process = _kernel("GetCurrentProcess", _HANDLE)()
    member = w.BOOL()
    _require(_kernel("IsProcessInJob", w.BOOL, _HANDLE, _HANDLE, _PTR)(process, None, c.byref(member)))
    token = _HANDLE()
    _require(_api("advapi32", "OpenProcessToken", w.BOOL, _HANDLE, w.DWORD, _PTR)(
        process, 8, c.byref(token)))
    try:
        app = w.DWORD()
        length = w.DWORD()
        query = _api("advapi32", "GetTokenInformation", w.BOOL, _HANDLE, w.DWORD, _PTR, w.DWORD, _PTR)
        _require(query(token, 29, c.byref(app), c.sizeof(app), c.byref(length)))  # TokenIsAppContainer
        if not member.value or app.value != 1:
            raise OSError("missing AppContainer or job")
    finally:
        _kernel("CloseHandle", w.BOOL, _HANDLE)(token)
