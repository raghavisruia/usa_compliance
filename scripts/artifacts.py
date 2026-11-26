"""List the artifacts of one source (MNT-04): data rows, code paths, tests, golden files.

Usage: python scripts/artifacts.py <SRC-ID> [--tests-only]
Tags: `"source": "<ID> ..."` in data JSON, `# SRC: <ID> ...` (or `// SRC: <ID>`) in code,
`@source("<ID>", ...)` on tests in test_*.py files, the ID in a golden file sidecar.
"""

import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(REPO, "usa_compliance")
TEXT_EXT = (".py", ".js", ".json", ".html", ".md", ".yaml", ".csv", ".txt", ".vue")
SKIP_DIRS = ("node_modules", "__pycache__", "dist", "sources")
ID = r"SRC-[A-Z]+-[0-9]+"
DATA_TAG = re.compile(r'"source":\s*"(' + ID + r")\b")
CODE_TAG = re.compile(r"(?:#|//)\s*SRC:([^\n]*)")
ANY_ID = re.compile(ID)


def index(pkg=PKG):
	"""{source ID: {"data": [...], "code": [...], "test": [...], "golden": [...]}} for every tag."""
	repo = os.path.dirname(pkg)
	found = {}

	def add(sid, kind, ref):
		found.setdefault(sid, {"data": [], "code": [], "test": [], "golden": []})[kind].append(ref)

	for root, dirs, files in os.walk(pkg):
		dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
		for name in sorted(files):
			if not name.endswith(TEXT_EXT):
				continue
			path = os.path.join(root, name)
			rel = os.path.relpath(path, repo)
			try:
				with open(path, encoding="utf-8") as fh:
					lines = fh.readlines()
			except UnicodeDecodeError:
				continue
			golden = f"{os.sep}golden{os.sep}" in rel
			if golden and name.endswith(".source.md"):
				for sid in sorted(set(ANY_ID.findall("".join(lines)))):
					add(sid, "golden", rel)
				continue
			in_data = rel.startswith(os.path.join("usa_compliance", "data") + os.sep)
			for i, line in enumerate(lines, 1):
				if in_data:
					for sid in DATA_TAG.findall(line):
						add(sid, "data", f"{rel}:{i}")
				for m in CODE_TAG.finditer(line):
					kind = "golden" if golden else ("test" if name.startswith("test_") else "code")
					for sid in ANY_ID.findall(m.group(1)):
						add(sid, kind, f"{rel}:{i}")
			if name.startswith("test_") and name.endswith(".py"):
				for sid, lineno in decorator_tags("".join(lines)):
					add(sid, "test", f"{rel}:{lineno}")
	return found


def decorator_tags(source):
	"""(source ID, line) of each @source(...) decorator of a test module. Comments and strings are not tags."""
	import ast

	out = []
	for node in ast.walk(ast.parse(source)):
		if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
			for deco in node.decorator_list:
				if isinstance(deco, ast.Call) and getattr(deco.func, "id", None) == "source":
					out += [(arg.value, deco.lineno) for arg in deco.args if isinstance(arg, ast.Constant)]
	return out


def find(source_id, pkg=PKG, tags=None):
	tags = index(pkg) if tags is None else tags
	return tags.get(source_id, {"data": [], "code": [], "test": [], "golden": []})


def test_modules(source_id, pkg=PKG):
	return sorted(
		{ref.split(":")[0][: -len(".py")].replace(os.sep, ".") for ref in find(source_id, pkg)["test"]}
	)


def main():
	source_id = sys.argv[1]
	if "--tests-only" in sys.argv:
		print("\n".join(test_modules(source_id)))
		return 0
	found = find(source_id)
	for kind, refs in found.items():
		for ref in refs:
			print(f"{kind}\t{ref}")
	print(f"{source_id}: " + ", ".join(f"{len(v)} {k}" for k, v in found.items()))
	return 0


if __name__ == "__main__":
	sys.exit(main())
