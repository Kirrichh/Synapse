"""Bounded backward links for observed Syn reads. Never evaluate an expression to explain it."""
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from weakref import WeakKeyDictionary

from .. import ast
from ..durable_profile import _walk

MAX_LINKS = 4096
MAX_FIELDS = 256
MAX_INPUTS = 16
MAX_ANCESTORS = 32


def site_of(event):
    return {k: event[k] for k in ("kind", "line", "column", "index", "call", "visit", "taken",
                                  "caller_line", "caller_column", "transaction", "scope") if k in event}


@dataclass
class _Evaluation:
    reads: dict = field(default_factory=dict)
    iterables: dict = field(default_factory=dict)
    returned: dict | None = None
    simulations: int = 0


class BindingHistory:
    """Track definitions in their actual lexical environments and reads in their dynamic calls."""
    def __init__(self):
        self.current = _Evaluation()
        self.parents = []
        self.writes = WeakKeyDictionary()
        self.fields = OrderedDict()
        self.links = OrderedDict()
        self.operands = {}
        self.incomplete = False

    @staticmethod
    def _scope(env, name):
        while env is not None and name not in env.variables:
            env = env.parent
        return env

    def read(self, node, env):
        scope = self._scope(env, node.name)
        if scope is not None:
            self.current.reads[id(node)] = self.writes.get(scope, {}).get(node.name, ())

    def member_read(self, node, obj):
        entry = self.fields.get((id(obj), node.member))
        if entry is not None and entry[0] is obj:
            self.current.reads[id(node)] = (entry[1],)

    def _unique(self, groups):
        sites = {}
        for group in groups:
            for site in group:
                sites[site["index"]] = site
                if len(sites) > MAX_INPUTS:
                    self.incomplete = True
                    return tuple(sites.values())[:MAX_INPUTS]
        return tuple(sites.values())

    def _enter(self, node, event, env, site):
        self.parents.append((self.current, site))
        if env is not None and site is not None:
            # Arguments have already been evaluated. Bind each parameter to its own sources.
            bound = self.writes.setdefault(env, {})
            for name, argument in zip(node.params, site.args):
                groups = [self.current.reads.pop(id(part), ()) for part in _walk(argument)]
                bound[name] = self._unique([(site_of(event),), *groups])
        self.current = _Evaluation()

    def _inputs(self, node):
        # Some successful statements (e.g. assertions) have no path event. Their reads
        # cannot become the inputs of the next observed statement. Exclude nested bodies.
        key = id(node)
        if key not in self.operands:
            parts = [getattr(node, name, None) for name in ("condition", "iterable", "expr", "value")]
            if isinstance(node, ast.MemberAssignStmt):
                parts.append(node.target)
            self.operands[key] = {id(item) for item in _walk(parts)
                                  if isinstance(item, (ast.Variable, ast.MemberAccess, ast.CallExpr))}
        sources = self.operands[key]
        inputs = self._unique(sites for ref, sites in self.current.reads.items() if ref in sources)
        self.current.reads.clear()
        return inputs

    def observe(self, node, event, env, receiver, site):
        kind = event["kind"]
        if kind == "call":
            self._enter(node, event, env, site)
            return ()
        if kind == "leave":
            returned = self.current.returned
            self.current, caller = self.parents.pop()
            if caller is not None and returned is not None:
                self.current.reads[id(caller)] = (returned,)
            return ()
        if kind == "skipped_body":
            # A committed transaction may have replaced any previously observed definition.
            self.incomplete = True
            self.writes.clear()
            self.fields.clear()
            self.current.reads.clear()
            return ()
        if kind in ("dream_start", "dream_completed"):
            self.current.simulations += 1 if kind == "dream_start" else -1
            self.current.reads.clear()
            return ()
        if kind not in ("let", "assign", "member_write", "branch", "iteration", "loop_end",
                        "return", "expression", "exception"):
            return ()

        inputs = self._inputs(node)
        if isinstance(node, ast.ForStmt):
            if kind == "iteration":
                inputs = self.current.iterables.setdefault(id(node), inputs)
            elif kind == "loop_end":
                inputs = self.current.iterables.pop(id(node), inputs)

        if kind in ("let", "assign", "member_write", "return") or (
                kind == "iteration" and isinstance(node, ast.ForStmt)):
            definition = site_of(event)
            self.links[event["index"]] = inputs
            if len(self.links) > MAX_LINKS:
                self.links.popitem(last=False)
            if kind == "return":
                if not self.current.simulations:
                    self.current.returned = definition
            elif kind == "member_write":
                # Keep the actual receiver while indexed so an id reused after GC cannot match.
                key = (id(receiver), node.member)
                self.fields[key] = (receiver, definition)
                self.fields.move_to_end(key)
                if len(self.fields) > MAX_FIELDS:
                    self.fields.popitem(last=False)
                    self.incomplete = True
            elif env is not None:
                name = node.name if kind == "let" else node.var if kind == "iteration" else node.target
                scope = self._scope(env, name)
                if scope is not None:
                    self.writes.setdefault(scope, {})[name] = (definition,)
        return inputs

    def explain(self, inputs):
        """Return a flat bounded slice. Parent indices always refer to earlier observations."""
        result = {"binding_writes": list(inputs)}
        pending = deque(inputs)
        seen = {s["index"] for s in inputs}
        ancestors = []
        edges = []
        incomplete = self.incomplete
        while pending:
            site = pending.popleft()
            if site["kind"] == "call":
                continue
            parents = self.links.get(site["index"])
            if parents is None:
                incomplete = True
                continue
            for parent in parents:
                index = parent["index"]
                if index not in seen:
                    if len(ancestors) == MAX_ANCESTORS:
                        incomplete = True
                        continue
                    seen.add(index)
                    ancestors.append(parent)
                    pending.append(parent)
                edges.append([site["index"], index])
        if edges:
            result.update(dependencies=ancestors, read_from=edges)
        if incomplete:
            result["dependencies_incomplete"] = True
        return result
