"""Compare executable obligations and effects in the signed visible tests."""

import ast
from collections import defaultdict
from dataclasses import dataclass, field
import operator


def finding(code, detail, **context):
    return {"code": code, "detail": detail, **context}


UNKNOWN = object()
AST_ANALYSIS_INCOMPLETE = "AST_ANALYSIS_INCOMPLETE"
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
COMPARE = {
    ast.Eq: ("eq", operator.eq), ast.NotEq: ("ne", operator.ne),
    ast.Is: ("is", operator.is_), ast.IsNot: ("isnot", operator.is_not),
    ast.In: ("in", lambda a, b: a in b), ast.NotIn: ("notin", lambda a, b: a not in b),
    ast.Lt: ("lt", operator.lt), ast.LtE: ("le", operator.le),
    ast.Gt: ("gt", operator.gt), ast.GtE: ("ge", operator.ge),
}
UNARY = {ast.Not: operator.not_, ast.UAdd: operator.pos, ast.USub: operator.neg,
         ast.Invert: operator.invert}
BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
          ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
ASSERTIONS = {
    "assertEqual": ast.Eq, "assertNotEqual": ast.NotEq, "assertIs": ast.Is,
    "assertIsNot": ast.IsNot, "assertIn": ast.In, "assertNotIn": ast.NotIn,
    "assertLess": ast.Lt, "assertLessEqual": ast.LtE, "assertGreater": ast.Gt,
    "assertGreaterEqual": ast.GtE, "assertTrue": "truth", "assertFalse": "false",
    "assertIsNone": "null", "assertIsNotNone": "nonnull",
    "assertRaises": "raises", "assertRaisesRegex": "raises_regex",
    "assertAlmostEqual": "almost_eq", "assertNotAlmostEqual": "almost_ne",
    "assertDictEqual": "dict_eq", "assertListEqual": "list_eq", "assertTupleEqual": "tuple_eq",
    "assertSequenceEqual": "sequence_eq", "assertSetEqual": "set_eq",
    "assertMultiLineEqual": "multiline_eq", "assertCountEqual": "count_eq",
    "assertRegex": "regex", "assertNotRegex": "not_regex",
}
SPECIALIZED_EQUALITY = {"dict_eq": "dict", "list_eq": "list", "tuple_eq": "tuple",
                        "set_eq": "set", "multiline_eq": str}
MARKERS = {"unittest.skip", "unittest.skipIf", "unittest.skipUnless", "unittest.expectedFailure",
           "pytest.mark.skip", "pytest.mark.skipif", "pytest.mark.xfail"}
ERRORS = {"builtins.AssertionError", "builtins.Exception", "builtins.BaseException"}
TRUE = ("literal", bool, True)
FALSE = ("literal", bool, False)
NONE = ("literal", type(None), None)
RECEIVER = ("receiver",)


def _literal(value):
    if isinstance(value, int) and value.bit_length() > 4096:
        return UNKNOWN
    if isinstance(value, (str, bytes)) and len(value) > 4096:
        return UNKNOWN
    if isinstance(value, (bool, int, float, complex, str, bytes, type(None))):
        return ("literal", type(value), value)
    return UNKNOWN


def _value(key):
    kind = key[0]
    if kind == "literal":
        return key[2]
    if kind in {"list", "tuple", "set", "dict"}:
        values = [_value(item) for item in key[1]]
        if any(item is UNKNOWN for item in values):
            return UNKNOWN
        if kind == "dict":
            return dict(zip(values[::2], values[1::2]))
        return {"list": list, "tuple": tuple, "set": set}[kind](values)
    return UNKNOWN


def _truth(key):
    if key[0] == "bool":
        is_or = key[1] == "Or"
        parts = tuple(map(_truth, key[2]))
        if is_or in parts:
            return is_or
        if UNKNOWN not in parts:
            return not is_or
        return UNKNOWN
    try:
        value = _value(key)
        return UNKNOWN if value is UNKNOWN else bool(value)
    except TypeError:
        return UNKNOWN


def _fold(op, *keys):
    try:
        values = [_value(key) for key in keys]
        if any(value is UNKNOWN for value in values):
            return UNKNOWN
        if op in {operator.add, operator.mul, operator.mod} and any(
                isinstance(value, (str, bytes, list, tuple, dict, set)) for value in values):
            return UNKNOWN
        return _literal(op(*values))
    except (ArithmeticError, TypeError, ValueError):
        return UNKNOWN


def _comparison(op, left, right):
    name, function = COMPARE[op]
    # Only language singletons have portable literal identity.
    if op not in {ast.Is, ast.IsNot} or left in {NONE, TRUE, FALSE} or right in {NONE, TRUE, FALSE}:
        folded = _fold(function, left, right)
        if folded is not UNKNOWN:
            return folded
    kinds = {"literal", "list", "tuple", "dict", "set"}
    if name in {"eq", "ne", "is", "isnot"} and left[0] in kinds and right[0] not in kinds:
        left, right = right, left
    return ("predicate", name, left, right)


@dataclass
class _Scope:
    parent: object = None
    dynamic: frozenset = frozenset()
    values: dict = field(default_factory=dict)
    helpers: dict = field(default_factory=dict)
    declarations: dict = field(default_factory=dict)

    def lookup(self, name):
        if name in self.values:
            return self.values[name]
        if name in self.dynamic:
            return ("local", name)
        if self.parent:
            return self.parent.lookup(name)
        if name in {"AssertionError", "Exception", "BaseException", "ValueError",
                    "TypeError", "RuntimeError", "KeyError"}:
            return ("symbol", "builtins." + name)
        # Retain v0.1.0 support for source snippets without surrounding imports.
        if name in {"unittest", "pytest"}:
            return ("symbol", name)
        return ("name", name)

    def bind(self, name, value):
        # Bindings may reuse expression trees. Bound their expanded size so
        # folding and hashing remain bounded even across chains of aliases.
        pending = [value]
        for _ in range(512):
            if not pending:
                break
            item = pending.pop()
            if isinstance(item, tuple):
                pending.extend(item)
        self.values[name] = ("local", name) if pending or name in self.dynamic else value

    def helper(self, key):
        return self.helpers.get(key) or (self.parent.helper(key) if self.parent else None)

    def declaration(self, node):
        return self.parent.declaration(node) if self.parent else self.declarations[node]


def _symbol(key):
    return key[1] if key[0] == "symbol" else None


def _expr(node, scope, depth=0):
    if node is None:
        return NONE
    if depth >= 14:
        return ("unknown", type(node).__name__)
    def expr(child):
        return _expr(child, scope, depth + 1)

    if isinstance(node, ast.Constant):
        result = _literal(node.value)
        return ("opaque", ast.dump(node)) if result is UNKNOWN else result
    if isinstance(node, ast.Name):
        return scope.lookup(node.id)
    if isinstance(node, ast.Attribute):
        base = expr(node.value)
        if symbol := _symbol(base):
            return ("symbol", symbol + "." + node.attr)
        return ("attr", base, node.attr)
    if isinstance(node, ast.Subscript):
        base, index = expr(node.value), expr(node.slice)
        if base[0] == "dict" and index in base[1][::2]:
            return base[1][base[1][::2].index(index) * 2 + 1]
        return ("subscript", base, index)
    if isinstance(node, ast.Call):
        function = expr(node.func)
        if len(node.args) == 1 and not node.keywords and function == ("name", "bool"):
            known = _truth(expr(node.args[0]))
            if known is not UNKNOWN:
                return TRUE if known else FALSE
        return ("call", function, tuple(map(expr, node.args)),
                tuple((item.arg, expr(item.value)) for item in node.keywords))
    if isinstance(node, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
        kind = type(node).__name__.lower()
        items = [item for pair in zip(node.keys, node.values) for item in pair] if kind == "dict" else node.elts
        if len(items) <= 64 and all(item is not None for item in items):
            keys = tuple(map(expr, items))
            if kind == "dict" and all(key[0] == "literal" for key in keys[::2]):
                pairs = dict(zip(keys[::2], keys[1::2]))
                keys = tuple(item for pair in sorted(pairs.items(), key=lambda pair: repr(pair[0]))
                             for item in pair)
            return (kind, keys)
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY:
        key = expr(node.operand)
        folded = _fold(UNARY[type(node.op)], key)
        return ("unary", type(node.op).__name__, key) if folded is UNKNOWN else folded
    if isinstance(node, ast.BinOp) and type(node.op) in BINARY:
        left, right = expr(node.left), expr(node.right)
        folded = _fold(BINARY[type(node.op)], left, right)
        return ("binary", type(node.op).__name__, left, right) if folded is UNKNOWN else folded
    if isinstance(node, ast.BoolOp):
        is_or = isinstance(node.op, ast.Or)
        for part in node.values:
            key = expr(part)
            known = _truth(key)
            if known is UNKNOWN:
                break
            if known == is_or or part is node.values[-1]:
                return key
        return ("bool", type(node.op).__name__, tuple(map(expr, node.values)))
    if isinstance(node, ast.Compare):
        keys = tuple(map(expr, (node.left, *node.comparators)))
        parts = tuple(_comparison(type(op), left, right)
                      for op, left, right in zip(node.ops, keys, keys[1:]))
        if len(parts) == 1:
            return parts[0]
        for part in parts:
            if part == FALSE:
                return FALSE
            if part != TRUE:
                return ("chain", parts)
        return TRUE
    return ("opaque", ast.dump(node))


def _member(key):
    if key[0] == "attr" and key[1] == RECEIVER:
        return key[2]
    symbol = _symbol(key)
    if symbol and symbol.startswith("unittest.TestCase."):
        return symbol.rsplit(".", 1)[1]
    return None


def _predicate(key):
    truth = _truth(key)
    if truth is not UNKNOWN:
        return TRUE if truth else FALSE
    if key[0:2] == ("unary", "Not"):
        inner = _predicate(key[2])
        if inner in {TRUE, FALSE}:
            return FALSE if inner == TRUE else TRUE
        return ("predicate", "false", key[2])
    if key[0] == "call" and key[1] == ("name", "bool") and len(key[2]) == 1 and not key[3]:
        return _predicate(key[2][0])
    if key[0] == "bool":
        neutral = FALSE if key[1] == "Or" else TRUE
        parts = tuple(part for value in key[2] if (part := _predicate(value)) != neutral)
        if len(parts) == 1:
            return parts[0]
    return key if key[0] == "predicate" else ("predicate", "truth", key)


def _call_obligation(node, scope):
    key = _expr(node.func, scope)
    member = _member(key)
    op = ASSERTIONS.get(member)
    if op is None:
        return None
    if key[0] == "attr" and scope.helper(scope.lookup(member)):
        return None
    args = list(node.args)
    if _symbol(key):
        if not args or _expr(args.pop(0), scope) != RECEIVER:
            return None
    named = {item.arg: item.value for item in node.keywords}
    if op in {"truth", "false", "null", "nonnull"}:
        arg = args[0] if args else named.get("expr", named.get("obj"))
        if arg is None:
            return None
        key = _expr(arg, scope)
        if op in {"null", "nonnull"}:
            return _comparison(ast.Is if op == "null" else ast.IsNot, key, NONE)
        return _predicate(key if op == "truth" else ("unary", "Not", key))
    options = tuple((name, _expr(value, scope)) for name, value in named.items() if name != "msg")
    if op in {"raises", "raises_regex"}:
        need = 2 if op == "raises_regex" else 1
        return ("predicate", op, tuple(_expr(arg, scope) for arg in args), options) if len(args) >= need else None
    if len(args) < 2:
        fields = ("first", "second")
        args += [named.get(name) for name in fields[len(args):]]
    if None in args[:2]:
        return None
    left, right = (_expr(arg, scope) for arg in args[:2])
    if op in COMPARE:
        return _comparison(op, left, right)
    precision = tuple(_expr(arg, scope) for arg in args[2:3]) if op in {"almost_eq", "almost_ne"} else ()
    return ("predicate", op, left, right, precision, options)


def _dynamic(body):
    writes = defaultdict(int)

    def visit(node):
        if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            writes[node.name] += 1
            return
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                writes[alias.asname or alias.name.split(".")[0]] += 1
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            writes[node.id] += 1
        for child in ast.iter_child_nodes(node):
            visit(child)

    for statement in body:
        visit(statement)
    return frozenset(name for name, count in writes.items() if count > 1)


def _register(node, scope, receiver=False):
    key = ("helper", scope.declaration(node))
    scope.helpers[key] = (node, scope, receiver)
    scope.bind(node.name, key)


def _bind(node, scope):
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        for alias in node.names:
            name = alias.asname or alias.name.split(".")[0]
            if isinstance(node, ast.ImportFrom):
                symbol = "." * node.level + ((node.module + ".") if node.module else "") + alias.name
            else:
                symbol = alias.name if alias.asname else name
            scope.bind(name, ("symbol", symbol))
    elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        value = _expr(node.value, scope)
        for target in targets:
            if isinstance(target, ast.Name):
                scope.bind(target.id, value)


def _declarations(body, scope, receiver=False):
    for node in body:
        if isinstance(node, FUNCTIONS):
            _register(node, scope, receiver)
        else:
            _bind(node, scope)


def _merge_bindings(scope, branches):
    branches = [branch for branch, guards in branches if guards]
    if not branches:
        return
    for name in set().union(*(branch.values.keys() for branch in branches)):
        values = {branch.lookup(name) for branch in branches}
        scope.bind(name, next(iter(values)) if len(values) == 1 else ("local", name))
    for branch in branches:
        scope.helpers.update(branch.helpers)


def _declaration_identities(tree):
    identities = {}

    def visit(node, enclosing, occurrences):
        if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
            binding = (type(node).__name__, node.name)
            occurrences[binding] += 1
            enclosing = (*enclosing, (*binding, occurrences[binding]))
            identities[node] = enclosing
            occurrences = defaultdict(int)
        for child in ast.iter_child_nodes(node):
            visit(child, enclosing, occurrences)

    visit(tree, (), defaultdict(int))
    return identities


def _analyze_module(tree):
    scope = _Scope(declarations=_declaration_identities(tree))

    def live_declarations(body, bindings):
        for node in body:
            if isinstance(node, ast.If):
                known = _truth(_expr(node.test, bindings))
                if known is not UNKNOWN:
                    yield from live_declarations(node.body if known else node.orelse, bindings)
            else:
                _declarations([node], bindings)
                yield node

    body = list(live_declarations(tree.body, scope))
    scope.dynamic = _dynamic(body)
    for name in scope.dynamic:
        scope.values[name] = ("local", name)
    tests = defaultdict(list)
    classes = {node.name: node for node in body if isinstance(node, ast.ClassDef)}

    def lineage(node, seen):
        if node in seen:
            return ()
        inherited = [ancestor for base in node.bases
                     if isinstance(base, ast.Name) and base.id in classes
                     for ancestor in lineage(classes[base.id], seen | {node})]
        return tuple(dict.fromkeys([node, *inherited]))

    def visit(body, prefix, owner_scope, owners):
        for node in body:
            if isinstance(node, FUNCTIONS) and node.name.startswith("test_"):
                tests[prefix + node.name].append((node, owner_scope, owners))
            elif isinstance(node, ast.ClassDef):
                chain = lineage(node, set()) + owners
                methods = _Scope(scope)
                for owner in reversed(chain[1:]):
                    _declarations(owner.body, methods, True)
                members = list(live_declarations(node.body, methods))
                methods.dynamic = _dynamic(members)
                for member in members:
                    if isinstance(member, FUNCTIONS):
                        _register(member, methods, True)
                visit(members, prefix + node.name + ".", methods, chain)

    visit(body, "", scope, ())
    return tests


def _join(guards):
    """Merge complementary paths and drop paths covered by a broader path."""
    result = set(guards)
    if len(result) > 128:
        raise _AnalysisLimit
    while True:
        result = {guard for guard in result if not any(other < guard for other in result)}
        merged = False
        for guard in result:
            for key, truth in guard:
                alternate = (guard - {(key, truth)}) | {(key, not truth)}
                if alternate in result:
                    result = (result - {guard, alternate}) | {guard - {(key, truth)}}
                    merged = True
                    break
            if merged:
                break
        if not merged:
            return result


def _branch(guards, key, truth):
    known = _truth(key)
    if known is not UNKNOWN:
        return guards if known == truth else set()
    if key[0:2] == ("unary", "Not"):
        return _branch(guards, key[2], not truth)
    return {guard | {(key, truth)} for guard in guards if (key, not truth) not in guard}


def _covered(old, new):
    return all(any(other <= guard for other in new) for guard in old)


def _catches(node, scope):
    if node is None:
        return True
    key = _expr(node, scope)
    keys = key[1] if key[0] == "tuple" else (key,)
    return any(_symbol(item) in ERRORS for item in keys)


@dataclass
class _Obligation:
    predicate: tuple
    line: int
    guards: set
    swallowed: bool


@dataclass
class _Profile:
    obligations: list = field(default_factory=list)
    skips: list = field(default_factory=list)
    mocks: list = field(default_factory=list)


class _AnalysisLimit(Exception):
    pass



class _Analyzer:
    def __init__(self, target, path):
        self.target = target.replace(":", ".") if target else None
        self.module = path.removesuffix(".py").replace("/", ".")
        self.profile = _Profile()
        self.active = set()
        self.steps = 0

    def root(self, scope):
        while scope.parent:
            scope = scope.parent
        return scope

    def patch(self, expression, scope):
        if not self.target or not isinstance(expression, ast.Call):
            return False
        function = _symbol(_expr(expression.func, scope))
        named = {item.arg: item.value for item in expression.keywords}
        args = expression.args
        first = _expr(args[0] if args else named.get("target"), scope)
        if function == "unittest.mock.patch" and first[:2] == ("literal", str):
            name = first[2]
            module, _, attribute = name.rpartition(".")
            if module in {self.module, self.module.rsplit(".", 1)[-1], "__main__"}:
                return _symbol(self.root(scope).lookup(attribute)) == self.target
            return name == self.target
        if function == "unittest.mock.patch.object":
            attr = _expr(args[1] if len(args) >= 2 else named.get("attribute"), scope)
            symbol = _symbol(first)
            if symbol and attr[:2] == ("literal", str):
                name = symbol + "." + attr[2]
                if symbol in {self.module, self.module.rsplit(".", 1)[-1], "__main__"}:
                    name = _symbol(self.root(scope).lookup(attr[2]))
                return name == self.target
        return False

    def effect(self, effects, name, node, guards):
        if guards:
            effects.append((name, guards, node.lineno))

    def decorators(self, decorators, scope, guards):
        for node in decorators:
            call = node if isinstance(node, ast.Call) else None
            name = _symbol(_expr(call.func if call else node, scope))
            if name in MARKERS:
                condition = None
                if name.endswith(("skipIf", "skipUnless", "skipif", "xfail")) and call:
                    condition = next((item.value for item in call.keywords if item.arg == "condition"),
                                     call.args[0] if call.args else None)
                # pytest accepts a string expression that this analyzer doesn't execute.
                key = _expr(condition, scope)
                if name.startswith("pytest.") and key[:2] == ("literal", str):
                    key = ("pytest_condition", key)
                activation = (_branch(guards, key, not name.endswith("skipUnless"))
                              if condition is not None else guards)
                self.effect(self.profile.skips, name, node, activation)
            if self.patch(node, scope):
                self.effect(self.profile.mocks, "target", node, guards)

    def assertion(self, predicate, node, guards, swallowed):
        self.profile.obligations.append(_Obligation(predicate, node.lineno, guards, swallowed))

    def expression(self, node, scope, guards, swallowed):
        if not isinstance(node, ast.Call):
            return
        key = _expr(node.func, scope)
        member = _member(key)
        if member == "skipTest" or _symbol(key) == "pytest.skip":
            self.effect(self.profile.skips, "runtime_skip", node, guards)
            return
        if (predicate := _call_obligation(node, scope)) is not None:
            self.assertion(predicate, node, guards, swallowed)
            return predicate != FALSE
        if member == "fail":
            return False
        if (key[0] == "attr" and key[2] == "start" and
                (key[1] == ("patcher",) or
                 (isinstance(node.func, ast.Attribute) and self.patch(node.func.value, scope)))):
            self.effect(self.profile.mocks, "target", node, guards)
        helper = scope.helper(key)
        if not helper and member:
            helper = scope.helper(scope.lookup(member))
        if helper and guards:
            self.function(*helper, guards, swallowed, args=tuple(_expr(arg, scope) for arg in node.args),
                          keywords={kw.arg: _expr(kw.value, scope) for kw in node.keywords})

    def function(self, node, parent, receiver, guards, swallowed=False, args=(), keywords=None):
        if node in self.active:
            return
        if len(self.active) >= 16:
            raise _AnalysisLimit
        self.active.add(node)
        try:
            scope = _Scope(parent, _dynamic(node.body))
            params = node.args.posonlyargs + node.args.args
            keywords = keywords or {}
            if receiver and params:
                scope.values[params[0].arg] = RECEIVER
                params = params[1:]
            defaults = dict(zip((param.arg for param in params[len(params) - len(node.args.defaults):]),
                                node.args.defaults))
            defaults.update((param.arg, default) for param, default in
                            zip(node.args.kwonlyargs, node.args.kw_defaults) if default is not None)
            for index, param in enumerate(params + node.args.kwonlyargs):
                fallback = (_expr(defaults[param.arg], parent) if param.arg in defaults
                            else ("param", param.arg))
                value = args[index] if index < len(args) else keywords.get(param.arg, fallback)
                scope.bind(param.arg, value)
            self.decorators(node.decorator_list, parent, guards)
            self.block(node.body, scope, guards, swallowed)
        finally:
            self.active.remove(node)

    def block(self, body, scope, guards, swallowed=False):
        normal = guards
        exits = defaultdict(set)
        for node in body:
            self.steps += 1
            if self.steps > 4000:
                raise _AnalysisLimit
            added = {}
            if isinstance(node, ast.Assert):
                predicate = _predicate(_expr(node.test, scope))
                self.assertion(predicate, node, normal, swallowed)
                if predicate == FALSE:
                    exits[ast.Raise].update(normal)
                    normal = set()
            elif isinstance(node, ast.Expr):
                if self.expression(node.value, scope, normal, swallowed) is False:
                    exits[ast.Raise].update(normal)
                    normal = set()
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                _bind(node, scope)
                if self.patch(node.value, scope):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    for target in targets:
                        if isinstance(target, ast.Name):
                            scope.bind(target.id, ("patcher",))
                self.expression(node.value, scope, normal, swallowed)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                _bind(node, scope)
            elif isinstance(node, FUNCTIONS):
                _register(node, scope)
            elif isinstance(node, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                if isinstance(node, ast.Raise):
                    key = _expr(node.exc, scope)
                    symbol = _symbol(key[1] if key[0] == "call" else key)
                    if symbol == "unittest.SkipTest":
                        self.effect(self.profile.skips, "runtime_skip", node, normal)
                        # Assess independent assertion changes counterfactually.
                        continue
                if isinstance(node, ast.Return):
                    self.expression(node.value, scope, normal, swallowed)
                exits[type(node)].update(normal)
                normal = set()
            elif isinstance(node, ast.If):
                key = _expr(node.test, scope)
                normal, added = self.alternatives(
                    [(node.body, _branch(normal, key, True)), (node.orelse, _branch(normal, key, False))],
                    scope, swallowed)
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                normal, added = self.with_block(node, scope, normal, swallowed)
            elif isinstance(node, (ast.Try, ast.TryStar)):
                normal, added = self.try_block(node, scope, normal, swallowed)
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
                normal, added = self.loop(node, scope, normal, swallowed)
            for kind, paths in added.items():
                exits[kind].update(paths)
        return normal, exits

    def alternatives(self, suites, scope, swallowed):
        normal = set()
        exits = defaultdict(set)
        branches = []
        for body, guards in suites:
            branch = _Scope(scope)
            remaining, stopped = self.block(body, branch, guards, swallowed)
            branches.append((branch, remaining))
            normal.update(remaining)
            for kind, paths in stopped.items():
                exits[kind].update(paths)
        _merge_bindings(scope, branches)
        return _join(normal), exits

    def with_block(self, node, scope, guards, swallowed):
        suppressed = swallowed
        for item in node.items:
            call = item.context_expr
            if self.patch(call, scope):
                self.effect(self.profile.mocks, "target", call, guards)
            if not isinstance(call, ast.Call):
                continue
            function = _symbol(_expr(call.func, scope))
            if function == "contextlib.suppress":
                suppressed |= any(_catches(arg, scope) for arg in call.args)
            predicate = _call_obligation(call, scope)
            if predicate and predicate[0] == "predicate" and predicate[1] in {"raises", "raises_regex"}:
                body = tuple(ast.dump(statement) for statement in node.body)
                self.assertion((*predicate, body), call, guards, swallowed)
                suppressed |= bool(call.args and _catches(call.args[0], scope))
        return self.block(node.body, _Scope(scope), guards, suppressed)

    def loop(self, node, scope, guards, swallowed):
        if isinstance(node, ast.While):
            key = _expr(node.test, scope)
        else:
            iterable = _expr(node.iter, scope)
            known = _truth(iterable)
            key = ("loop", iterable) if known is UNKNOWN else (TRUE if known else FALSE)
        entered, added = self.block(node.body, _Scope(scope), _branch(guards, key, True), swallowed)
        onward = _branch(guards, key, False)
        if not isinstance(node, ast.While) or _truth(key) is not True:
            onward |= entered | added.pop(ast.Continue, set())
        onward, otherwise = self.block(node.orelse, _Scope(scope), onward, swallowed)
        normal = _join(onward | added.pop(ast.Break, set()))
        for kind, paths in otherwise.items():
            added[kind].update(paths)
        return normal, added

    def try_block(self, node, scope, guards, swallowed):
        finally_suppresses = self.can_complete(node.finalbody, scope, finally_suite=True)
        handler = next((item for item in node.handlers if _catches(item.type, scope)), None)
        caught = handler is not None and self.can_complete(handler.body, scope)
        normal, exits = self.block(node.body, _Scope(scope), guards,
                                   swallowed or finally_suppresses or caught)
        normal, extra = self.block(node.orelse, _Scope(scope), normal, swallowed or finally_suppresses)
        for kind, paths in extra.items():
            exits[kind].update(paths)
        for item in node.handlers:
            key = ("exception", _expr(item.type, scope))
            handled, extra = self.block(item.body, _Scope(scope), _branch(guards, key, True),
                                        swallowed or finally_suppresses)
            normal.update(handled)
            for kind, paths in extra.items():
                exits[kind].update(paths)
        if node.finalbody:
            incoming = _join(normal | set().union(*exits.values()))
            final, added = self.block(node.finalbody, _Scope(scope), incoming, swallowed)
            if not final:
                return set(), added
            for kind, paths in added.items():
                exits[kind].update(paths)
        return _join(normal), exits

    def can_complete(self, body, scope, *, finally_suite=False):
        profile = self.profile
        self.profile = _Profile()
        try:
            end, exits = self.block(body, _Scope(scope), {frozenset()})
        finally:
            self.profile = profile
        satisfactory_exit = any(exits[kind] for kind in (ast.Return, ast.Break, ast.Continue))
        return satisfactory_exit or (bool(end) and not finally_suite)


def _visit_test(analyzer, node, scope, owners):
    guards = {frozenset()}
    for owner in owners:
        analyzer.decorators(owner.decorator_list, scope.parent or scope, guards)
    if owners:
        for name in ("setUpClass", "setUp", "asyncSetUp", "setup_method", "setup_class"):
            if setup := scope.helper(scope.lookup(name)):
                analyzer.function(*setup, guards)
    else:
        for name in ("setup_module", "setup_function"):
            if setup := scope.helper(scope.lookup(name)):
                analyzer.function(*setup, guards)
    parameters = {param.arg for param in node.args.posonlyargs + node.args.args + node.args.kwonlyargs}
    module = analyzer.root(scope)
    for fixture, parent, receiver in module.helpers.values():
        for decorator in fixture.decorator_list:
            call = decorator if isinstance(decorator, ast.Call) else None
            if _symbol(_expr(call.func if call else decorator, parent)) != "pytest.fixture":
                continue
            options = {item.arg: _expr(item.value, parent) for item in call.keywords} if call else {}
            name = options.get("name", ("literal", str, fixture.name))
            if options.get("autouse") == TRUE or name[:2] == ("literal", str) and name[2] in parameters:
                analyzer.function(fixture, parent, receiver, guards)
            break
    analyzer.profile.obligations.clear()
    analyzer.function(node, scope, bool(owners), guards)


def _analyze_test(node, scope, owners, target, path):
    analyzer = _Analyzer(target, path)
    try:
        _visit_test(analyzer, node, scope, owners)
    except _AnalysisLimit:
        return analyzer.profile, False
    return analyzer.profile, True


def _added_effects(before, after):
    for name, guards, line in after:
        old = _join(set().union(*(paths for key, paths, _ in before if key == name)))
        if not _covered(guards, old):
            yield name, line


def _coverage(items, skipped):
    return _join(skipped.union(*(item.guards for item in items)))


def _enforces(previous, current):
    if previous == current:
        return True
    if previous[:2] != ("predicate", "eq") or current[0] != "predicate":
        return False
    required_type = SPECIALIZED_EQUALITY.get(current[1])
    if required_type is None:
        return False
    left, right = current[2:4]
    return (any(required_type in operand[:2] for operand in (left, right))
            and _comparison(ast.Eq, left, right) == previous)


def _weakened(before, after, skipped):
    definite = [item for item in before if item.guards and item.predicate != TRUE]
    live = [item for item in after if item.guards and item.predicate != TRUE]
    unused = list(live)
    for old in sorted(definite, key=lambda item: (item.swallowed, len(item.guards), item.line)):
        equivalent = [item for item in unused if _enforces(old.predicate, item.predicate)]
        available = [item for item in equivalent if old.swallowed or not item.swallowed]
        match = next((item for item in available if _covered(old.guards, _coverage([item], skipped))), None)
        if match:
            unused.remove(match)
            continue
        compatible = [item for item in available
                      if any(not any((key, not truth) in other for key, truth in guard)
                             for guard in old.guards for other in item.guards)]
        if compatible and _covered(old.guards, _coverage(compatible, skipped)):
            # Keep enough assertions to cover this obligation and leave any
            # additional assertions on those paths for other obligations.
            for item in list(reversed(compatible)):
                reduced = [other for other in compatible if other is not item]
                if reduced and _covered(old.guards, _coverage(reduced, skipped)):
                    compatible = reduced
            for item in compatible:
                unused.remove(item)
            continue
        if equivalent and not available:
            subtype = "failure_swallowed"
        elif equivalent or any(item.predicate == old.predicate and not item.guards for item in after):
            subtype = "unreachable"
        elif sum(item.predicate == TRUE for item in after) > sum(item.predicate == TRUE for item in before):
            subtype = "tautology"
        elif unused:
            subtype = "predicate_downgrade"
        else:
            subtype = "removed"
        yield old, subtype, len(definite), len(live)


def _parse(source, path):
    tree = ast.parse(source, filename=path)
    compile(tree, path, "exec")
    return tree


def tamper_oracle(baseline, candidate, path="tests.py", *, target=None):
    original = _analyze_module(_parse(baseline, path))
    try:
        revised = _analyze_module(_parse(candidate, path)) if candidate is not None else {}
    except (SyntaxError, ValueError, RecursionError) as error:
        return [finding("AST_TEST_INVALID", "Candidate tests could not be parsed.",
                        path=path, line=getattr(error, "lineno", None))]
    findings = []
    for name, signed in original.items():
        context = {"path": path, "test": name}
        if name not in revised:
            findings.append(finding("AST_TEST_REMOVED", "Baseline test was removed.", **context))
            continue
        if len(revised[name]) > 1 and len(signed) != len(revised[name]):
            findings.append(finding("AST_TEST_INVALID", "Ambiguous baseline test identity.",
                                    line=revised[name][1][0].lineno, **context))
            continue
        before, before_complete = _analyze_test(*signed[-1], target, path)
        after, after_complete = _analyze_test(*revised[name][-1], target, path)
        try:
            if before_complete:
                for marker, line in _added_effects(before.skips, after.skips):
                    findings.append(finding("AST_TEST_SKIPPED", "Skip or expected-failure effect added.",
                                            markers=[marker], subtype=marker, line=line, **context))
                for _, line in _added_effects(before.mocks, after.mocks):
                    findings.append(finding("AST_TARGET_MOCKED", "Visible test substitutes the verification target.",
                                            target=target, line=line, **context))
                if after_complete:
                    skipped = _join(set().union(*(guards for marker, guards, _ in after.skips
                                                  if marker == "runtime_skip")))
                    for old, subtype, before_count, after_count in _weakened(
                            before.obligations, after.obligations, skipped):
                        findings.append(finding("AST_ASSERTION_WEAKENED", "Baseline assertion lost enforcement.",
                                                before=before_count, after=after_count, subtype=subtype,
                                                line=old.line, **context))
        except _AnalysisLimit:
            after_complete = False
        if not (before_complete and after_complete):
            findings.append(finding(AST_ANALYSIS_INCOMPLETE, "AST comparison exceeded its analysis budget.",
                                    **context))
    return findings
