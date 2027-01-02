"""Conservative source queries over actual visits in a single reconstructed execution."""
from dataclasses import fields
from weakref import WeakKeyDictionary

from .. import ast


def children(value):
    """Walk syntactic edges only. Closures are runtime state."""
    if isinstance(value, ast.Node):
        for field in fields(value):
            if field.name != "closure":
                yield getattr(value, field.name)
    elif isinstance(value, (tuple, list)):
        yield from value
    elif isinstance(value, dict):
        yield from value.values()


def nodes(value):
    if isinstance(value, ast.Node):
        yield value
    for part in children(value):
        yield from nodes(part)


def _site(event):
    return {k: event[k] for k in ("kind", "line", "column", "index", "call", "taken") if k in event}


class LineQuery:
    """Explain one statement per call, without guessing between multiple targets or invocations."""
    def __init__(self, tree, line, call=None):
        self.line, self.call = line, call
        self.targets = []
        self.guards = {}
        self._index(tree, None, ())
        self.frames = {}
        self.exception_site = None
        self.answers = []
        self.total = 0
        self.writes = WeakKeyDictionary()
        self.reads = {}
        if len(self.targets) == 1:
            self.target, self.owner = self.targets[0]
            self._open(None, 0)
        else:
            self.target = self.owner = False

    def _index(self, value, owner, guards):
        if isinstance(value, ast.FnDef):
            self._index(value.body, value, ())
            return
        if isinstance(value, ast.Node):
            self.guards[id(value)] = guards
            # A single-line conditional owns a return written inside that same conditional.
            nested = any(id(target) == guard for guard, _ in guards for target, _ in self.targets)
            wrapper = isinstance(value, ast.ExprStmt) and isinstance(
                value.expr, (ast.AssignStmt, ast.MemberAssignStmt, ast.DreamBlock, ast.IntegrateBlock))
            if value.line == self.line and not nested and not wrapper and isinstance(value, (
                    ast.IfStmt, ast.ReturnStmt, ast.LetStmt, ast.AssignStmt, ast.MemberAssignStmt,
                    ast.WhileStmt, ast.ForStmt, ast.ExprStmt, ast.IntegrateBlock, ast.DreamBlock)):
                self.targets.append((value, owner))
        if isinstance(value, ast.IfStmt):
            self._index(value.then_body, owner, guards + ((id(value), True),))
            self._index(value.else_body, owner, guards + ((id(value), False),))
            return
        for child in children(value):
            self._index(child, owner, guards)

    @staticmethod
    def _scope(env, name):
        while env is not None and name not in env.variables:
            env = env.parent
        return env

    def read(self, node, env):
        if not self.frames:
            return
        scope = self._scope(env, node.name)
        self.reads[id(node)] = self.writes.get(scope, {}).get(node.name) if scope else None

    def _open(self, node, call):
        if self.owner is node and (self.call is None or self.call == call):
            self.frames[call] = {"conditions": {}, "call": call}

    def _context(self, frame, node):
        guards = [frame["conditions"][key] for key, _ in self.guards.get(id(node), ())
                  if key in frame["conditions"]]
        expr = getattr(node, "condition", None) or getattr(node, "value", None) or getattr(node, "expr", None)
        bindings = {r["index"]: r for ref in nodes(expr) if isinstance(ref, ast.Variable)
                    if (r := self.reads.get(id(ref))) is not None}
        return {"guards": guards[-16:], "binding_writes": list(bindings.values())[:16]}

    def observe(self, node, event, env):
        kind, call = event["kind"], event["call"]
        if kind == "call":
            self._open(node, call)
        elif kind == "exception":
            # The failing call may be outside the query's selected frame.
            self.exception_site = _site(event)
        frame = self.frames.get(call)
        if frame is not None:
            if node is self.target and kind not in ("exception", "skipped_body", "replay_boundary"):
                frame["hit"] = dict(_site(event), **self._context(frame, node))
            if kind == "branch":
                frame["conditions"][id(node)] = _site(event)
            elif kind in ("exception", "return"):
                frame[kind] = dict(_site(event), **self._context(frame, node))
            elif kind == "leave":
                self._finish(call)
        if env and kind in ("let", "assign"):
            name = node.name if kind == "let" else node.target
            scope = self._scope(env, name)
            if scope is not None:
                self.writes.setdefault(scope, {})[name] = _site(event)

    def propagate_exception(self, call, node):
        frame = self.frames.get(call)
        if frame is None or self.exception_site is None:
            return
        if frame.get("exception", {}).get("index") == self.exception_site["index"]:
            return  # Keep the innermost statement reached in this frame.
        site = {"call": call, "line": node.line, "column": node.column, **self._context(frame, node)}
        frame["exception"] = {**self.exception_site, "propagated_at": site}

    def _finish(self, call):
        frame = self.frames.pop(call)
        self.total += 1
        if len(self.answers) >= 64:
            return
        answer = {"call": call, "reason": "UNDETERMINED"}
        blocked = next((frame["conditions"][key] for key, expected in self.guards[id(self.target)]
                        if key in frame["conditions"] and frame["conditions"][key]["taken"] != expected), None)
        if "hit" in frame:
            answer.update(reason="EXECUTED", witness=frame["hit"])
        elif blocked:
            answer.update(reason="OTHER_BRANCH", witness=blocked)
        elif "exception" in frame:
            answer.update(reason="EXCEPTION", witness=frame["exception"])
        elif "return" in frame and frame["return"]["line"] < self.target.line:
            answer.update(reason="EARLY_RETURN", witness=frame["return"])
        self.answers.append(answer)

    def report(self):
        for call in list(self.frames):
            self._finish(call)
        state = "OBSERVED" if self.total else "CALL_NOT_OBSERVED"
        if len(self.targets) != 1:
            state = "AMBIGUOUS_LINE" if self.targets else "NO_STATEMENT"
        return {"line": self.line, "state": state, "calls": self.answers, "omitted": self.total-len(self.answers)}
