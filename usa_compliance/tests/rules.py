"""Static rule checks of spec section 13.2 and 20.2. Pure Python, no Frappe import.

The rule test module and scripts/check_readiness.py both call these functions. Each function
returns a list of problems: one string for each, with the file and the line.
"""

import ast
import io
import json
import os
import re
import tokenize

PACKAGE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(PACKAGE)
BENCH = os.path.dirname(os.path.dirname(REPO))

# Values of spec section 11 that must never be a literal in code (DEC-008).
YEARLY_INTEGERS = {
	600,
	2000,
	2500,
	5000,
	10000,
	12300,
	20000,
	20300,
	32000,
	1000000,
	2560000,
	4090000,
	10000000,
	32000000,
	33000000,
}
YEARLY_FLOATS = {0.24}
NOT_YEARLY_MARK = "not-yearly:"
SKIP_DIRS = {"tests", "data", "node_modules", "__pycache__", "public/dist", "dist"}


def code_files(exts=(".py", ".js", ".html", ".vue")):
	for root, dirs, files in os.walk(PACKAGE):
		rel = os.path.relpath(root, PACKAGE)
		parts = set(rel.split(os.sep))
		if parts & SKIP_DIRS or rel.startswith("public/dist"):
			dirs[:] = []
			continue
		for name in sorted(files):
			if name.endswith(exts) and not name.startswith("test_"):
				yield os.path.join(root, name)


def _rel(path):
	return os.path.relpath(path, REPO)


def yearly_literals():
	problems = []
	for path in code_files():
		with open(path) as fh:
			text = fh.read()
		lines = text.splitlines()
		if path.endswith(".py"):
			hits = _python_numbers(text)
		else:
			hits = _js_numbers(text)
		for lineno, value in hits:
			line = lines[lineno - 1] if lineno - 1 < len(lines) else ""
			if NOT_YEARLY_MARK in line:
				continue
			problems.append(
				f"{_rel(path)}:{lineno}: yearly value {value} is a literal; read it with tax_year.get_value"
			)
	return problems


def _python_numbers(text):
	"""Numbers in the code, and strings that hold only a number ("2000", "0.24")."""
	out = []
	for tok in tokenize.generate_tokens(io.StringIO(text).readline):
		if tok.type not in (tokenize.NUMBER, tokenize.STRING):
			continue
		try:
			value = ast.literal_eval(tok.string)
		except ValueError, SyntaxError:
			continue
		if isinstance(value, str):
			value = _number_in_string(value)
		if value is not None and _is_yearly(value):
			out.append((tok.start[0], tok.string))
	return out


def _number_in_string(text):
	text = text.strip().replace(",", "").replace("_", "").lstrip("$")
	try:
		return int(text) if text.isdigit() else float(text)
	except ValueError:
		return None


def report_and_print_json():
	"""Report queries, print format HTML and other JSON fixtures that hold a yearly value."""
	problems = []
	for root, dirs, files in os.walk(PACKAGE):
		dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
		if not any(part in root.split(os.sep) for part in ("report", "print_format", "number_card", "page")):
			continue
		for name in files:
			if name.endswith(".json"):
				path = os.path.join(root, name)
				with open(path) as fh:
					for lineno, value in _js_numbers(fh.read().replace("\\n", " ")):
						problems.append(f"{_rel(path)}:{lineno}: yearly value {value} is a literal")
	return problems


def doctype_defaults():
	"""A DocType field default that holds a yearly value."""
	problems = []
	for root, dirs, files in os.walk(PACKAGE):
		dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
		for name in files:
			if not name.endswith(".json") or os.path.basename(root) != name[:-5]:
				continue
			path = os.path.join(root, name)
			with open(path) as fh:
				doc = json.load(fh)
			if doc.get("doctype") != "DocType":
				continue
			for field in doc.get("fields", []):
				value = _number_in_string(str(field.get("default") or ""))
				if value is not None and _is_yearly(value):
					problems.append(
						f"{_rel(path)}: default {field.get('default')} of {field['fieldname']} is a yearly value"
					)
	return problems


JS_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d[\d_]*)(\.\d+)?(?![\w.])")


def _js_numbers(text):
	out = []
	for lineno, line in enumerate(text.splitlines(), 1):
		stripped = line.strip()
		if stripped.startswith("//"):
			continue
		for m in JS_NUMBER.finditer(line):
			parts = [m.group(1) + (m.group(2) or "")]
			if "," in m.group(1):
				parts += m.group(1).split(",")
			for raw in parts:
				raw = raw.replace("_", "").replace(",", "")
				value = float(raw) if "." in raw else int(raw)
				if _is_yearly(value):
					out.append((lineno, m.group(0)))
					break
	return out


def all_yearly_literals():
	return yearly_literals() + doctype_defaults() + report_and_print_json()


def _is_yearly(value):
	if isinstance(value, bool):
		return False
	if isinstance(value, int):
		return value in YEARLY_INTEGERS
	if isinstance(value, float):
		return value in YEARLY_FLOATS or (value.is_integer() and int(value) in YEARLY_INTEGERS)
	return False


def throws_without_title():
	"""Each frappe.throw has a title (spec section 4.4)."""
	problems = []
	for path in code_files((".py",)):
		with open(path) as fh:
			tree = ast.parse(fh.read(), path)
		for node in ast.walk(tree):
			if not isinstance(node, ast.Call):
				continue
			func = node.func
			if (
				isinstance(func, ast.Attribute)
				and func.attr == "throw"
				and isinstance(func.value, ast.Name)
				and func.value.id == "frappe"
			):
				has_title = any(k.arg == "title" for k in node.keywords) or len(node.args) >= 3
				if not has_title:
					problems.append(f"{_rel(path)}:{node.lineno}: frappe.throw without a title")
	return problems


def js_throws_without_title():
	"""Each frappe.throw in JS passes an object with a `title` key (checked on the whole call)."""
	problems = []
	for path in code_files((".js",)):
		with open(path) as fh:
			text = fh.read()
		for m in re.finditer(r"frappe\.throw\(", text):
			call = call_text(text, m.end())
			if not re.search(r"(^|[{,\s])title\s*[:,}]", call):
				lineno = text.count("\n", 0, m.start()) + 1
				problems.append(f"{_rel(path)}:{lineno}: frappe.throw in JS without a title")
	return problems


def call_text(text, start):
	"""The text of a call up to its closing parenthesis, with the content of each string removed."""
	depth, i, quote, out = 1, start, None, []
	while i < len(text) and depth:
		char = text[i]
		if quote:
			if char == "\\":
				i += 1
			elif char == quote:
				quote = None
				out.append(char)
		elif char in "'\"`":
			quote = char
			out.append(char)
		else:
			depth += {"(": 1, ")": -1}.get(char, 0)
			out.append(char)
		i += 1
	return "".join(out[:-1])


def whitelist_problems():
	"""Each whitelisted method names its HTTP methods (frappe-app-dev, DEC-018)."""
	problems = []
	for path in code_files((".py",)):
		with open(path) as fh:
			tree = ast.parse(fh.read(), path)
		for node in ast.walk(tree):
			if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
				continue
			for deco in node.decorator_list:
				target = deco.func if isinstance(deco, ast.Call) else deco
				name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", None)
				if name == "whitelist":
					keywords = {k.arg for k in deco.keywords} if isinstance(deco, ast.Call) else set()
					if "methods" not in keywords:
						problems.append(
							f"{_rel(path)}:{node.lineno}: whitelisted {node.name} has no methods=[...]"
						)
	return problems


def custom_field_problems(custom_fields: dict, unscoped: frozenset = frozenset()):
	"""Each custom field has the prefix us_, an insert_after, and a depends_on (spec 4.4, 13.2).

	`unscoped` names "DocType.fieldname" pairs that need no depends_on, for example a field
	inside a section or tab whose depends_on already hides it.
	"""
	problems = []
	for doctype, fields in custom_fields.items():
		for f in fields:
			name = f"{doctype}.{f['fieldname']}"
			if not f["fieldname"].startswith("us_"):
				problems.append(f"{name}: no us_ prefix")
			if not f.get("insert_after"):
				problems.append(f"{name}: no insert_after")
			needs_scope = f.get("fieldtype") in ("Section Break", "Tab Break") or name not in unscoped
			if f.get("fieldtype") == "Column Break":
				needs_scope = False
			if needs_scope and not f.get("depends_on") and not f.get("hidden"):
				problems.append(f"{name}: no depends_on with the scope flag")
	return problems


def lucide_icon_names():
	sprite = os.path.join(BENCH, "apps", "frappe", "frappe", "public", "icons", "lucide", "icons.svg")
	with open(sprite) as fh:
		return set(re.findall(r'<symbol[^>]*id="icon-([^"]+)"', fh.read()))


def unknown_icons(names):
	known = lucide_icon_names()
	return [f"icon {n} is not in the lucide sprite" for n in sorted(set(names)) if n and n not in known]


def load_json(path):
	with open(path) as fh:
		return json.load(fh)
