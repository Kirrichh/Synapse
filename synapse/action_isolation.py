"""Install a permanent syscall allowlist in a dedicated Linux action worker."""
from __future__ import annotations

import ctypes as c
import errno
import mmap

# libseccomp's public ABI. Names are resolved for the native architecture.
_ALLOW = 0x7FFF0000
_DENY = 0x00050000 | errno.EPERM
_EQ = 4
_MASKED_EQ = 7


class _Argument(c.Structure):
    _fields_ = [("index", c.c_uint), ("op", c.c_int),
                ("a", c.c_uint64), ("b", c.c_uint64)]


def restrict_worker() -> None:
    """Called after trusted setup and input read, before parsing any user data.

    No open, read, socket, process creation, executable mapping or exec calls.
    libseccomp enables no_new_privs as part of loading the filter. Failure of
    any step must abort the worker, never fall back to unfiltered execution.
    """
    lib = c.CDLL("libseccomp.so.2")
    lib.seccomp_init.argtypes = [c.c_uint32]
    lib.seccomp_init.restype = c.c_void_p
    lib.seccomp_release.argtypes = [c.c_void_p]
    lib.seccomp_release.restype = None
    lib.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
    lib.seccomp_rule_add_array.argtypes = [
        c.c_void_p, c.c_uint32, c.c_int, c.c_uint, c.POINTER(_Argument)]
    lib.seccomp_load.argtypes = [c.c_void_p]
    context = lib.seccomp_init(_DENY)
    if not context:
        raise RuntimeError("cannot create syscall policy")

    def allow(name, *conditions):
        number = lib.seccomp_syscall_resolve_name(name.encode("ascii"))
        rules = (_Argument * len(conditions))(*conditions)
        if number < 0 or lib.seccomp_rule_add_array(context, _ALLOW, number, len(rules), rules):
            raise RuntimeError("cannot configure syscall policy")

    try:
        for name in ("exit", "exit_group", "close", "munmap", "brk", "mremap", "madvise",
                     "futex", "rt_sigreturn", "rt_sigaction", "rt_sigprocmask",
                     "clock_gettime", "getpid", "gettid", "getrandom", "sched_yield"):
            allow(name)
        allow("mmap", _Argument(2, _MASKED_EQ, mmap.PROT_EXEC, 0),
              _Argument(3, _MASKED_EQ, mmap.MAP_ANONYMOUS, mmap.MAP_ANONYMOUS))
        allow("write", _Argument(0, _EQ, 1, 0))
        if lib.seccomp_load(context):
            raise RuntimeError("cannot activate syscall policy")
    finally:
        lib.seccomp_release(context)
