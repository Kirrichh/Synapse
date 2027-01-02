"""Conservative source queries over actual visits in a single reconstructed execution."""
from collections import Counter
from dataclasses import fields

from .. import ast
from ..application import _iter_child_nodes
from .bindings import BindingHistory, site_of as _site

MAX_CALLS = 64
MAX_DECISIONS = 64
MAX_EXTRA_WITNESSES = 128


class LineQuery:
    """Resolve each opportunity when it occurs, before a later iteration can replace its evidence."""
    def __init__(self, tree, line, call=None, column=None):
        self.line, self.call, self.column = line, call, column
        self.targets = []
        self.guards = {}
        self.simulation = {}
        self._index(tree, None, ())
        self.frames = {}
        self.exception_site = None
        self.answers = []
        self.total = 0
        self.outside = 0
        self.extra = MAX_EXTRA_WITNESSES
        self.bindings = BindingHistory()
        if len(self.targets) == 1:
            self.target, self.owner = self.targets[0]
            self.controls = dict(self.guards[id(self.target)])
            self._open(None, 0)
        else:
            self.target = self.owner = False

    def _index(self, node, owner, guards, simulation=None):
        if isinstance(node, ast.FnDef):
            for statement in node.body:
                self._index(statement, node, ())
            return
        self.guards[id(node)] = guards
        self.simulation[id(node)] = simulation
        # A line-only selection keeps the original outer statement convention.
        if node.line == self.line and (self.column is None or node.column == self.column):
            nested = any(id(target) == guard for guard, _ in guards for target, _ in self.targets)
            wrapper = isinstance(node, ast.ExprStmt) and isinstance(
                node.expr, (ast.AssignStmt, ast.MemberAssignStmt, ast.DreamBlock, ast.IntegrateBlock))
            if not nested and not wrapper and isinstance(node, (
                    ast.IfStmt, ast.ReturnStmt, ast.LetStmt, ast.AssignStmt, ast.MemberAssignStmt,
                    ast.WhileStmt, ast.ForStmt, ast.ExprStmt, ast.IntegrateBlock, ast.DreamBlock, ast.ReceiveBlock)):
                self.targets.append((node, owner))

        for field in fields(node):
            if field.name in ("line", "column", "closure"):
                continue
            control = None
            inner = simulation
            if isinstance(node, ast.IfStmt) and field.name in ("then_body", "else_body"):
                control = field.name == "then_body"
            elif isinstance(node, (ast.ForStmt, ast.WhileStmt)) and field.name == "body":
                control = "iteration"
            elif isinstance(node, ast.ReceiveBlock) and field.name in ("patterns", "else_body"):
                control = "message_received" if field.name == "patterns" else "receive_timeout"
            elif isinstance(node, ast.IntegrateBlock) and field.name == "body":
                control = "transaction_start"
            elif isinstance(node, ast.DreamBlock) and field.name == "body":
                control, inner = "dream_start", id(node)
            path = guards if control is None else guards + ((id(node), control),)
            for child in _iter_child_nodes(getattr(node, field.name)):
                self._index(child, owner, path, inner)

    def _open(self, node, call):
        if self.owner is node and (self.call is None or self.call == call):
            self.frames[call] = {"conditions": {}, "call": call, "resolved": False,
                                 "decisions": [], "counts": Counter(), "outside": False}

    def _context(self, frame, node, inputs=()):
        guards = [frame["conditions"][key] for key, _ in self.guards.get(id(node), ())
                  if key in frame["conditions"]]
        result = {"guards": guards[-16:], **self.bindings.explain(inputs)}
        if len(guards) > 16:
            result["guards_omitted"] = len(guards) - 16
        return result

    def _record(self, frame, reason, witness, in_range, node=None, inputs=()):
        frame["resolved"] = True
        if not in_range:
            frame["outside"] = True
            return
        frame["counts"][reason] += 1
        # Reserve one witness for every shown call. Repeated decisions share an extra budget.
        if len(frame["decisions"]) < MAX_DECISIONS and (not frame["decisions"] or self.extra):
            if frame["decisions"]:
                self.extra -= 1
            if node is not None:
                witness.update(self._context(frame, node, inputs))
            frame["decisions"].append({"reason": reason, "witness": witness})

    def observe(self, node, event, env, *, in_range, receiver, site):
        kind, call = event["kind"], event["call"]
        inputs = self.bindings.observe(node, event, env, receiver, site)
        if kind == "call":
            self._open(node, call)
        elif kind == "exception":
            # The failing call may be outside the query's selected frame.
            self.exception_site = _site(event)
            self.exception_in_range = in_range
        frame = self.frames.get(call)
        if frame is None:
            return
        if kind == "leave":
            self._finish(call)
            return
        if kind == "exception":
            frame["exception"] = {**_site(event), **self._context(frame, node, inputs)}
            return

        key = id(node)
        expected = self.controls.get(key)
        conditions = frame["conditions"]
        reason = None
        if kind in ("branch", "iteration", "message_received", "receive_timeout", "transaction_start", "dream_start"):
            conditions[key] = _site(event)
            if inputs:
                conditions[key]["binding_writes"] = list(inputs)
            if expected is not None:
                if kind == "iteration":
                    frame["resolved"] = False
                elif kind == "branch" and event["taken"] != expected:
                    reason = "OTHER_BRANCH"
                elif kind in ("message_received", "receive_timeout") and kind != expected:
                    reason = kind.upper()
        elif kind == "loop_end":
            visited = conditions.pop(key, None)
            if expected == "iteration" and visited is None:
                reason = "LOOP_NOT_ENTERED"
        elif kind == "skipped_body" and expected == "transaction_start":
            reason = "UNDETERMINED"

        if node is self.target and kind not in ("skipped_body", "replay_boundary"):
            reason = "EXECUTED"
        elif (kind == "return" and not frame["resolved"] and
              (node.line, node.column) < (self.target.line, self.target.column) and
              self.simulation[key] in (None, self.simulation[id(self.target)])):
            reason = "EARLY_RETURN"
        if reason is not None:
            self._record(frame, reason, _site(event), in_range, node, inputs)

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
        if not frame["resolved"] and "exception" in frame:
            self._record(frame, "EXCEPTION", frame["exception"], self.exception_in_range)
        decisions, counts = frame["decisions"], frame["counts"]
        if not decisions and frame["outside"]:
            self.outside += 1
            return
        self.total += 1
        if len(self.answers) >= MAX_CALLS:
            return
        if not decisions:
            answer = {"call": call, "reason": "UNDETERMINED"}
        elif sum(counts.values()) == 1:
            answer = {"call": call, **decisions[0]}
        else:
            answer = {"call": call, "reason": next(iter(counts)) if len(counts) == 1 else "MIXED",
                      "decisions": decisions, "counts": dict(counts),
                      "omitted": sum(counts.values()) - len(decisions)}
        self.answers.append(answer)

    def report(self):
        for call in list(self.frames):
            self._finish(call)
        state = "OBSERVED" if self.total else "CALL_NOT_OBSERVED"
        if self.outside and not self.total:
            state = "NO_DECISION_IN_RANGE"
        if len(self.targets) != 1:
            state = "AMBIGUOUS_LINE" if self.targets else "NO_STATEMENT"
        return {"line": self.line, "state": state, "calls": self.answers, "omitted": self.total-len(self.answers),
                "outside_range": self.outside}
