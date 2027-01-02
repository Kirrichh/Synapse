"""One ordered stream per interpreter. No ambient observer and no writes to replay history."""
from __future__ import annotations

from collections import Counter
import hashlib
import itertools
import json
import math

BLOCK = 512
MAX_BLOCKS = 8192
MAX_PREVIEWS = 65536
_MISSING = object()


class MissingRecord(Exception):
    """The next operation needs information outside the recording."""


def preview(value, depth=0):
    """Detach a bounded JSON preview, without invoking user conversions or iterators."""
    t = type(value)
    if value is None or t is bool or (t is int and value.bit_length() <= 256) or (
            t is float and math.isfinite(value)) or (t is str and len(value) <= 128):
        return value
    if depth < 3 and t in (list, tuple, dict):
        if t is dict:
            items = {k: preview(v, depth+1) for k, v in itertools.islice(value.items(), 16)
                     if type(k) is str and len(k) <= 64}
        else:
            items = [preview(v, depth+1) for v in value[:16]]
        return items if len(items) == len(value) else {"sample": items, "size": len(value)}
    return {"omitted": True}


class ExecutionPath:
    def __init__(self, *, offline=False, limit=0, start=0, stop=None, lines=(), values=False, why=None):
        self.offline = offline
        self.limit, self.lines, self.start = limit, set(lines), start
        self.stop = stop
        self.preview_bytes = MAX_PREVIEWS if values and lines else 0
        self.why = why
        self.events = []
        self._selected = 0
        self.frames = [0]
        self.counts = Counter()
        self._visits = Counter()
        self.total = 0
        self._block = hashlib.sha256()
        self.blocks = []
        self.gaps = 0
        self.transaction = None
        self.last_error = None

    def emit(self, kind, node, value=_MISSING, *, env=None, receiver=None, site=None, **data):
        line, column = node.line, node.column
        index = self.total
        self.total += 1
        self.counts[kind] += 1
        if index < MAX_BLOCKS * BLOCK:
            # One bounded control record per line. The common events avoid a JSON encoder per visit.
            if not data:
                detail = ""
            elif kind == "branch":
                detail = "1" if data["taken"] else "0"
            else:
                detail = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
            raw = f"{kind}:{line}:{column}:{self.frames[-1]}:{detail}\n"
            self._block.update(raw.encode("ascii"))
            if self.total % BLOCK == 0:
                self.blocks.append(self._block.hexdigest())
                self._block = hashlib.sha256()
        if not self.offline and not self.limit and self.why is None:
            return
        selected = not self.lines or line in self.lines
        key = (kind, line, column)
        if selected or self.why is not None:
            self._visits[key] += 1
        in_range = index >= self.start and (self.stop is None or index < self.stop)
        selected = selected and in_range
        if selected:
            self._selected += 1
        keep = selected and len(self.events) < self.limit
        if not keep and self.why is None:
            return
        event = {"index": index, "kind": kind, "line": line, "column": column,
                 "call": self.frames[-1], "visit": self._visits[key], **data}
        if self.transaction is not None:
            event.update(transaction=self.transaction, scope="ATTEMPT")
        if self.why is not None:
            self.why.observe(node, event, env, in_range=in_range, receiver=receiver, site=site)
        if keep:
            if value is not _MISSING and self.preview_bytes:
                sample = preview(value)
                size = len(json.dumps(sample))
                if size <= self.preview_bytes:
                    event["value"] = sample
                    self.preview_bytes -= size
                else:
                    event["value_omitted"] = True
            self.events.append(event)

    def enter(self, fn, site, env=None):
        parent = self.frames[-1]
        self.frames.append(self.counts["call"] + 1)
        if site is None:
            self.emit("call", fn, env=env, parent=parent)
        else:
            self.emit("call", fn, env=env, site=site, parent=parent, caller_line=site.line, caller_column=site.column)

    def leave(self, fn):
        self.emit("leave", fn)
        self.frames.pop()

    def fault(self, node, error):
        if self.last_error is error:
            # The same exception crosses several blocks and calls. Its origin is one path event.
            if self.why is not None and not isinstance(error, MissingRecord):
                self.why.propagate_exception(self.frames[-1], node)
            return
        if isinstance(error, MissingRecord):
            self.emit("replay_boundary", node)
        else:
            self.emit("exception", node, exception=type(error).__name__)
        self.last_error = error

    def model(self, node, event, prompt_hash):
        self.emit("model_request", node)
        if self.offline and (not event or "result" not in event or event.get("prompt_hash") != prompt_hash
                             or event.get("model") != node.model or event.get("temperature") != node.temperature
                             or event.get("max_tokens") != node.max_tokens):
            raise MissingRecord()

    def gap(self, node):
        self.gaps += 1
        self.emit("skipped_body", node)

    def fingerprint(self):
        blocks = list(self.blocks)
        capacity = MAX_BLOCKS * BLOCK
        if self.total % BLOCK and self.total < capacity:
            blocks.append(self._block.hexdigest())
        return {"blocks": blocks, "count": self.total, "block_size": BLOCK, "gaps": self.gaps,
                "lost": [capacity, self.total] if self.total > capacity else None}

    def report(self):
        report = {"events": self.events, "counts": dict(self.counts), "total": self.total,
                  "omitted_from_selection": self._selected - len(self.events), "gaps": self.gaps}
        if self.why is not None:
            report["why"] = self.why.report()
        return report
