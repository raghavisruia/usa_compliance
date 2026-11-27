"""P13 (version-16 backport): a static check that each frappe and erpnext name the app imports exists
in the version-16 branch of the framework.

`python scripts/check_compat.py <frappe version-16 tree> <erpnext version-16 tree>` lists, for each
`from frappe... import x` and `from erpnext... import x` of the app, the names that the version-16
tree does not have. A name that the core change branch feat/us-accounting adds (core changes C1 to
C17, owner step X7) is listed apart: the app needs those core changes on version-16 too.
"""

import ast
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTERNAL = "<star import of a library>"
BENCH_APPS = os.path.dirname(REPO)


def imports(path: str) -> list[tuple[str, str, int]]:
	tree = ast.parse(open(path, encoding="utf-8").read())
	out = []
	for node in ast.walk(tree):
		if (
			isinstance(node, ast.ImportFrom)
			and node.module
			and node.module.split(".")[0] in ("frappe", "erpnext")
		):
			for alias in node.names:
				out.append((node.module, alias.name, node.lineno))
	return out


def module_file(tree: str, module: str) -> str | None:
	base = os.path.join(tree, *module.split("."))
	for candidate in (base + ".py", os.path.join(base, "__init__.py")):
		if os.path.exists(candidate):
			return candidate
	return None


def defined_names(path: str, tree_root: str | None = None, seen: set | None = None) -> set:
	"""The top-level names of a module: defs, classes, assignments and imports, also inside if, try
	and with blocks, and the names of a star import (followed in the same tree)."""
	seen = seen if seen is not None else set()
	if path in seen:
		return set()
	seen.add(path)
	tree = ast.parse(open(path, encoding="utf-8").read())
	names = set()

	def visit(body):
		for node in body:
			if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
				names.add(node.name)
			elif isinstance(node, ast.Assign):
				for target in node.targets:
					for t in ast.walk(target):
						if isinstance(t, ast.Name):
							names.add(t.id)
			elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
				names.add(node.target.id)
			elif isinstance(node, ast.Import):
				names.update((a.asname or a.name).split(".")[0] for a in node.names)
			elif isinstance(node, ast.ImportFrom):
				for a in node.names:
					if a.name == "*" and tree_root:
						module = resolve(node, path)
						target = module_file(tree_root, module) if module else None
						if target:
							names.update(defined_names(target, tree_root, seen))
						else:
							# A star import of a library (for example pypika): its names are not known here
							names.add(EXTERNAL)
					else:
						names.add(a.asname or a.name)
			elif isinstance(node, ast.If | ast.Try | ast.With):
				for part in ("body", "orelse", "finalbody"):
					visit(getattr(node, part, []) or [])
				for handler in getattr(node, "handlers", []) or []:
					visit(handler.body)

	visit(tree.body)
	return names


def resolve(node, path: str) -> str | None:
	"""The absolute module of an ImportFrom (relative imports from the path of the module)."""
	if not node.level:
		return node.module
	parts = path.split(os.sep)
	package = parts[: len(parts) - node.level]
	# The module path from the app package folder (the second "frappe" or "erpnext")
	for app in ("frappe", "erpnext"):
		if app in package:
			start = len(package) - 1 - package[::-1].index(app)
			mod = ".".join(package[start:])
			return f"{mod}.{node.module}" if node.module else mod
	return None


def core_files(app: str) -> set:
	"""The files that the core change branch changes or adds (against its build base)."""
	repo = os.path.join(BENCH_APPS, app)
	base = {"frappe": "gate/core-base-frappe", "erpnext": "gate/core-base-erpnext"}[app]
	out = subprocess.run(
		["git", "-C", repo, "diff", "--name-only", f"{base}...HEAD"], capture_output=True, text=True
	)
	return set(out.stdout.split())


def check(frappe_tree: str, erpnext_tree: str) -> dict:
	trees = {"frappe": frappe_tree, "erpnext": erpnext_tree}
	core = {app: core_files(app) for app in trees}
	missing, needs_core, checked = [], [], 0
	for dirpath, _dirs, files in os.walk(os.path.join(REPO, "usa_compliance")):
		for name in files:
			if not name.endswith(".py"):
				continue
			path = os.path.join(dirpath, name)
			for module, imported, line in imports(path):
				checked += 1
				app = module.split(".")[0]
				target = module_file(trees[app], module)
				names = defined_names(target, trees[app]) if target else set()
				ok = target and (
					imported == "*"
					or imported in names
					or EXTERNAL in names
					or module_file(trees[app], f"{module}.{imported}")
				)
				if ok:
					continue
				rel = os.path.relpath(path, REPO)
				local = module_file(os.path.join(BENCH_APPS, app), f"{module}.{imported}") or module_file(
					os.path.join(BENCH_APPS, app), module
				)
				local_rel = os.path.relpath(local, os.path.join(BENCH_APPS, app)) if local else None
				row = f"{rel}:{line}: {module}.{imported}"
				(needs_core if local_rel in core[app] else missing).append(row)
	return {"checked": checked, "missing": sorted(set(missing)), "needs_core": sorted(set(needs_core))}


def main():
	if len(sys.argv) != 3:
		raise SystemExit(__doc__)
	result = check(sys.argv[1], sys.argv[2])
	print(f"compat: {result['checked']} imports checked")
	for row in result["needs_core"]:
		print(f"NEEDS CORE CHANGE  {row}")
	for row in result["missing"]:
		print(f"MISSING IN V16     {row}")
	raise SystemExit(1 if result["missing"] else 0)


if __name__ == "__main__":
	main()
