"""Rules of gate check 2 for core test files (spec section 0.3 item 2, DEC-016).

An existing core test must not change. A core test file may get new tests.
- Each top-level statement of the base version of a test file stays, with the same code.
- Each class keeps its bases, keywords, decorators and its statements that are not functions.
- Each function and method keeps its code. New functions, methods and classes may be added.
- A test file is a file named test_*.py, any file under a tests/ or test/ folder, and any
  test_records.json. A deleted or renamed test file, or a changed file that is not Python, is a change.
- New code may not switch a base test off: no name defined twice at the top level, no new method on
  a base class except a test (test*) or a helper (_name), no new load_tests, setUpModule or
  tearDownModule, and no import that binds a name of the base again.
- Each test of the base (Class.test_x) must run and pass in the current run (`base_test_ids`).
- Each changed core source file needs a test module that the phase map names for it (`covers`).
"""

import ast
import unittest


def is_test_file(path: str) -> bool:
	parts = path.split("/")
	return (
		parts[-1].startswith("test_")
		or parts[-1] == "test_records.json"
		or bool({"tests", "test"} & set(parts[:-1]))
	)


def definitions(source: str) -> dict[str, str]:
	"""{name: ast dump} of each top-level statement, each class header and each function or method."""
	out = {}

	def visit(nodes, prefix):
		for index, node in enumerate(nodes):
			if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
				out[f"{prefix}{node.name}"] = ast.dump(node)
			elif isinstance(node, ast.ClassDef):
				header = ast.ClassDef(
					name=node.name,
					bases=node.bases,
					keywords=node.keywords,
					decorator_list=node.decorator_list,
					body=[
						stmt
						for stmt in node.body
						if not isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
					],
					type_params=getattr(node, "type_params", []),
				)
				out[f"{prefix}{node.name} (class header)"] = ast.dump(header)
				visit(node.body, f"{prefix}{node.name}.")
			elif not prefix and not isinstance(node, ast.Import | ast.ImportFrom):
				dump = ast.dump(node)
				out[f"statement {dump[:60]}... #{index}"] = dump

	visit(ast.parse(source).body, "")
	return out


def import_bindings(source: str) -> dict[str, str]:
	"""{bound name: "module.name"} of each top-level import."""
	out = {}
	for node in ast.parse(source).body:
		if isinstance(node, ast.Import):
			for alias in node.names:
				out[(alias.asname or alias.name).split(".")[0]] = alias.name
		elif isinstance(node, ast.ImportFrom):
			for alias in node.names:
				out[alias.asname or alias.name] = f"{'.' * node.level}{node.module or ''}.{alias.name}"
	return out


def changed_imports(old_source: str, new_source: str) -> list[str]:
	"""An import of the base must still bind the same name to the same object. Ruff may merge
	import lines; that keeps each binding, so it is not a change."""
	old, new = import_bindings(old_source), import_bindings(new_source)
	return [f"the import of {name}" for name, target in sorted(old.items()) if new.get(name) != target]


def changed_definitions(old_source: str, new_source: str) -> list[str]:
	"""Base statements, class headers, functions and methods that are gone or changed, and new
	top-level statements that are not a function, a class or an import (they can overwrite a test)."""
	old, new = definitions(old_source), definitions(new_source)
	old_statements = {dump for name, dump in old.items() if name.startswith("statement ")}
	new_statements = {dump for name, dump in new.items() if name.startswith("statement ")}
	changed = []
	for name, dump in old.items():
		if name.startswith("statement "):
			if dump not in new_statements:
				changed.append("a top-level statement")
		elif new.get(name) != dump:
			changed.append(name)
	for _dump in new_statements - old_statements:
		changed.append("an added top-level statement")
	return sorted(changed) + changed_imports(old_source, new_source)


GUARDED_MODULE_NAMES = ("load_tests", "setUpModule", "tearDownModule")


def top_level_names(tree) -> list[str]:
	names = []
	for node in tree.body:
		if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
			names.append(node.name)
		elif isinstance(node, ast.Import | ast.ImportFrom):
			names += [(alias.asname or alias.name).split(".")[0] for alias in node.names]
		elif isinstance(node, ast.Assign):
			names += [t.id for t in node.targets if isinstance(t, ast.Name)]
	return names


def class_methods(tree) -> dict[str, set[str]]:
	return {
		node.name: {m.name for m in node.body if isinstance(m, ast.FunctionDef | ast.AsyncFunctionDef)}
		for node in tree.body
		if isinstance(node, ast.ClassDef)
	}


def switch_off_problems(old_source: str, new_source: str) -> list[str]:
	"""New code that can stop a base test from running."""
	old, new = ast.parse(old_source), ast.parse(new_source)
	problems = []
	new_names = top_level_names(new)
	old_names = set(top_level_names(old))
	for name in sorted({n for n in new_names if new_names.count(n) > 1}):
		problems.append(f"{name} is defined twice")
	for name in sorted(set(new_names) - old_names):
		if name in GUARDED_MODULE_NAMES:
			problems.append(f"new {name}")
	old_import_dumps = {ast.dump(node) for node in old.body if isinstance(node, ast.Import | ast.ImportFrom)}
	for node in new.body:
		if isinstance(node, ast.Import | ast.ImportFrom) and ast.dump(node) not in old_import_dumps:
			for name in top_level_names(ast.Module(body=[node], type_ignores=[])):
				if name in old_names:
					problems.append(f"an import binds {name} again")
	old_methods, new_methods = class_methods(old), class_methods(new)
	for cls, methods in old_methods.items():
		for method in sorted(new_methods.get(cls, set()) - methods):
			plain_helper = method.startswith("_") and not method.startswith("__")
			is_hook = hasattr(unittest.TestCase, method) or method.startswith(("_call", "_get", "_run"))
			if is_hook or not (method.startswith("test") or plain_helper):
				problems.append(f"new {cls}.{method}")
	return problems


def base_test_ids(source: str) -> set[str]:
	"""The test IDs (Class.test_x) that a base test file defines."""
	return {
		f"{cls}.{method}"
		for cls, methods in class_methods(ast.parse(source)).items()
		for method in methods
		if method.startswith("test")
	}


def test_file_problems(name_status: list[str], read_old, read_new, retired: dict | None = None) -> list[str]:
	"""`name_status`: lines of `git diff -M --name-status <base>`. `read_old(path)` and
	`read_new(path)` give the text of a file at the base and now. `retired`: {path: reason} of the
	tests of a core feature that a spec core change removes; the reason must name it (C<n>)."""
	import re

	problems = []
	for line in name_status:
		parts = line.split("\t")
		status, paths = parts[0], parts[1:]
		old_path = paths[0]
		if not is_test_file(old_path):
			continue
		reason = (retired or {}).get(old_path)
		if reason is not None:
			if not re.search(r"\bC\d+\b", reason):
				problems.append(f"{old_path}: retired, but the reason names no spec core change (C<n>)")
			continue
		if status.startswith("D"):
			problems.append(f"{old_path}: deleted")
		elif status.startswith("R"):
			problems.append(f"{old_path}: renamed to {paths[1]}")
		elif status.startswith("M") and not old_path.endswith(".py"):
			problems.append(f"{old_path}: changed (test data)")
		elif status.startswith("M"):
			old, new = read_old(old_path), read_new(old_path)
			changed = changed_definitions(old, new) + switch_off_problems(old, new)
			if changed:
				problems.append(f"{old_path}: changed {', '.join(changed)}")
	return problems


FRONT_END = (".js", ".css", ".scss", ".vue", ".html")
UI_COVER = "ui:"


def uncovered_files(
	changed_files: list[str],
	covers: dict[str, list[str]],
	test_modules: list[str],
	ui_screens: list[str] = (),
) -> list[str]:
	"""Changed core files (not tests) with no listed test module in `covers`. Each kind of file
	counts: code, DocType JSON, CSV, patches.txt, deleted files. Only an empty __init__.py is free.

	A Python test does not run front-end code, so a JS, CSS, Vue or HTML file needs a cover
	"ui:<screen>" that names a UI screen of the phase."""
	problems = []
	for path in changed_files:
		if is_test_file(path):
			continue
		modules = covers.get(path, [])
		screens = [m[len(UI_COVER) :] for m in modules if m.startswith(UI_COVER)]
		tests = [m for m in modules if not m.startswith(UI_COVER)]
		if not modules:
			problems.append(f"{path}: no test module covers it (add it to `covers`)")
		elif not set(tests) <= set(test_modules):
			problems.append(f"{path}: its covering test module is not in test_modules")
		elif not set(screens) <= set(ui_screens):
			problems.append(f"{path}: its covering UI screen is not in the ui list of the phase")
		elif path.endswith(FRONT_END) and not screens:
			problems.append(f"{path}: front-end code needs a UI screen that runs it (`ui:<screen>`)")
	return problems
