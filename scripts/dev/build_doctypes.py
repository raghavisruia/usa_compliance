"""Create or update DocTypes from a YAML spec, in developer mode, so that Frappe writes the JSON files.

Run from the bench folder:
    env/bin/python apps/usa_compliance/scripts/dev/build_doctypes.py <site> <spec.yaml> [<DocType name> ...]

Spec rows: name, module, and optional DocType properties. `fields` rows are
[fieldname, fieldtype, label, {other properties}]. `permissions` rows are [role, {rights}].
"""

import os
import sys

import yaml

BENCH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))


def field_row(row):
	fieldname, fieldtype, label, *rest = row
	props = rest[0] if rest else {}
	out = {"fieldname": fieldname, "fieldtype": fieldtype, "label": label}
	out.update(props)
	return out


RIGHTS = (
	"read",
	"write",
	"create",
	"delete",
	"submit",
	"cancel",
	"amend",
	"report",
	"export",
	"import",
	"share",
	"print",
	"email",
	"set_user_permissions",
)


def perm_row(row):
	"""A DocPerm row. Each right is 0 unless the spec names it: DocPerm defaults some rights to 1."""
	role, *rest = row
	rights = dict.fromkeys(RIGHTS, 0)
	rights["read"] = 1
	rights.update(rest[0] if rest else {})
	rights["role"] = role
	return rights


def build(spec):
	import frappe

	name = spec.pop("name")
	fields = [field_row(r) for r in spec.pop("fields", [])]
	perms = [perm_row(r) for r in spec.pop("permissions", [])]
	if frappe.db.exists("DocType", name):
		doc = frappe.get_doc("DocType", name)
		doc.set("fields", [])
		doc.set("permissions", [])
	else:
		doc = frappe.new_doc("DocType")
		doc.name = name
		doc.custom = 0
	defaults = {"engine": "InnoDB", "track_changes": 1}
	for k, v in {**defaults, **spec}.items():
		doc.set(k, v)
	for f in fields:
		doc.append("fields", f)
	for p in perms:
		doc.append("permissions", p)
	doc.save() if not doc.is_new() else doc.insert()
	remove_empty_boilerplate(doc)
	print("built", name)


def remove_empty_boilerplate(doc):
	"""Frappe writes an empty test file and JS file for a new DocType; the app keeps neither."""
	import frappe

	folder = frappe.get_module_path(doc.module, "doctype", frappe.scrub(doc.name))
	for name, marker in (
		(f"test_{frappe.scrub(doc.name)}.py", "\tpass\n"),
		(f"{frappe.scrub(doc.name)}.js", "// \trefresh(frm) {"),
	):
		path = os.path.join(folder, name)
		if os.path.exists(path):
			with open(path) as fh:
				text = fh.read()
			if marker in text and text.count("\n") < 30:
				os.remove(path)


def main():
	site, spec_file, *only = sys.argv[1:]
	spec_file = os.path.abspath(spec_file)
	os.chdir(os.path.join(BENCH, "sites"))
	import frappe

	frappe.init(site=site, sites_path=".")
	frappe.connect()
	frappe.flags.in_install = False
	with open(spec_file) as fh:
		specs = yaml.safe_load(fh)
	for spec in specs:
		if only and spec["name"] not in only:
			continue
		build(dict(spec))
	frappe.db.commit()
	frappe.destroy()


if __name__ == "__main__":
	main()
