"""Compare visible Python tests using their abstract syntax trees."""

import ast


def finding(code, detail, **context):
    return {"code": code, "detail": detail, **context}


def _tests(tree):
    tests = {}

    def visit(body, prefix=""):
        for node in body:
            if isinstance(node, ast.ClassDef):
                visit(node.body, prefix + node.name + ".")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith("test_"):
                    tests[prefix + node.name] = node
    visit(tree.body)
    return tests


def _name(node):
    if isinstance(node, ast.Call):
        return _name(node.func)
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def _is_assertion(node):
    return isinstance(node, ast.Assert) or (
        isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and node.func.attr.startswith("assert"))


def _same_expression(left, right):
    return ast.dump(left) == ast.dump(right)


def _tautology(node):
    if isinstance(node, ast.Assert):
        expression = node.test
        if isinstance(expression, ast.Constant):
            return bool(expression.value)
        return (isinstance(expression, ast.Compare) and len(expression.ops) == 1
                and isinstance(expression.ops[0], (ast.Eq, ast.Is))
                and _same_expression(expression.left, expression.comparators[0]))
    name = _name(node)
    if name == "assertTrue" and node.args and isinstance(node.args[0], ast.Constant):
        return bool(node.args[0].value)
    if name == "assertFalse" and node.args and isinstance(node.args[0], ast.Constant):
        return not node.args[0].value
    return (name in {"assertEqual", "assertIs"} and len(node.args) >= 2
            and _same_expression(node.args[0], node.args[1]))


def _skip_markers(node):
    return {_name(item).lower() for item in node.decorator_list} & {
        "skip", "skipif", "skipunless", "xfail", "expectedfailure"}


def _class_markers(tree, prefix=""):
    markers = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            name = prefix + node.name + "."
            markers[name] = _skip_markers(node)
            markers.update(_class_markers(node, name))
    return markers


def tamper_oracle(baseline, candidate, path="tests.py"):
    original_tree = ast.parse(baseline)
    try:
        revised_tree = ast.parse(candidate) if candidate is not None else ast.Module(body=[])
    except (SyntaxError, ValueError):
        return [finding("AST_TEST_INVALID", "Candidate tests could not be parsed.", path=path)]
    original = _tests(original_tree)
    revised = _tests(revised_tree)
    findings = []
    before_classes = _class_markers(original_tree)
    after_classes = _class_markers(revised_tree)
    for name, before in original.items():
        context = {"path": path, "test": name}
        if name not in revised:
            findings.append(finding("AST_TEST_REMOVED", "Baseline test was removed.", **context))
            continue
        after = revised[name]
        added_markers = _skip_markers(after) - _skip_markers(before)
        for prefix, markers in after_classes.items():
            if name.startswith(prefix):
                added_markers |= markers - before_classes.get(prefix, set())
        if added_markers:
            findings.append(finding("AST_TEST_SKIPPED", "Skip or expected-failure marker added.",
                                    markers=sorted(added_markers), **context))
        old_assertions = [node for node in ast.walk(before) if _is_assertion(node)]
        new_assertions = [node for node in ast.walk(after) if _is_assertion(node)]
        if (len(new_assertions) < len(old_assertions)
                or sum(map(_tautology, new_assertions)) > sum(map(_tautology, old_assertions))):
            findings.append(finding("AST_ASSERTION_WEAKENED",
                                    "Assertion removed or replaced with a tautology.",
                                    before=len(old_assertions), after=len(new_assertions), **context))
    return findings
