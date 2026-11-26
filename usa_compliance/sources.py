"""Source registry, manifest and source-derived data (spec section 10, MNT-01, MNT-02).

- `data/sources/registry.yaml`: each official source, its watch method and what uses it.
- `data/sources/manifest.json`: each fetched file, with URL, revision, date, SHA-256 and size.
- `data/*.json`: data that the app derives from a source. Each row has a `source` tag:
  "<SRC-ID> <section>".
"""

import copy
import functools
import json
import os

import frappe

APP_PATH = os.path.dirname(os.path.realpath(__file__))
DATA_PATH = os.path.join(APP_PATH, "data")
SOURCES_PATH = os.path.join(DATA_PATH, "sources")
MANIFEST_FILE = os.path.join(SOURCES_PATH, "manifest.json")
REGISTRY_FILE = os.path.join(SOURCES_PATH, "registry.yaml")


def read_app_file(path: str, mode: str = "r"):
	"""Read a file of the usa_compliance package. A path outside the package is refused."""
	real = os.path.realpath(path)
	if os.path.commonpath([real, APP_PATH]) != APP_PATH:
		raise ValueError(f"{path} is outside the usa_compliance package")
	# The path is checked above, so the file-traversal rule does not apply.
	with open(real, mode) as fh:  # nosemgrep
		return fh.read()


def load_manifest() -> list[dict]:
	return json.loads(read_app_file(MANIFEST_FILE))["files"]


def load_registry() -> list[dict]:
	import yaml

	return yaml.safe_load(read_app_file(REGISTRY_FILE))["sources"]


def load_data(name: str) -> dict:
	"""Load `data/<name>.json`. The parsed file is kept for the process while the file is not
	changed (the time of its last change is part of the key)."""
	path = os.path.join(DATA_PATH, f"{name}.json")
	return copy.deepcopy(_parsed(path, os.path.getmtime(path)))


@functools.lru_cache(maxsize=64)
def _parsed(path: str, mtime: float) -> dict:
	return json.loads(read_app_file(path))


def source_id_of(tag: str) -> str:
	""" "SRC-IRS-01 p.2 box 1" -> "SRC-IRS-01"."""
	return tag.split()[0]


def document_id(entry: dict) -> str:
	return f"{entry['source_id']}-{entry['sha256'][:8]}"


def document_for_source(
	source_id: str, manifest: list[dict] | None = None, file: str | None = None
) -> str | None:
	"""The US Source Document of a source: of the named file, else of its newest fetched file."""
	entries = [
		e for e in (manifest if manifest is not None else load_manifest()) if e["source_id"] == source_id
	]
	if file:
		entries = [e for e in entries if e["file"] == file]
	entries = [e for e in entries if e.get("stored", True)] or entries
	if not entries:
		return None
	newest = max(entries, key=lambda e: e["retrieved_on"])
	return document_id(newest)


def used_by_text(used_by: dict) -> str:
	"""The registry use of a source as short lines: "data files: a.json, b.json"."""
	lines = []
	for key in ("area", "data_files", "code", "print_formats", "tests", "docs"):
		if used_by.get(key):
			lines.append(f"{key.replace('_', ' ')}: {', '.join(used_by[key])}")
	return "\n".join(lines)


def sync_source_documents():
	"""Create or update one US Source Document for each manifest entry (idempotent)."""
	registry = {s["id"]: s for s in load_registry()}
	manifest = load_manifest()
	shipped = {document_id(entry) for entry in manifest}
	for name in frappe.get_all("US Source Document", {"superseded": 0}, pluck="name"):
		if name not in shipped:
			frappe.db.set_value("US Source Document", name, "superseded", 1, update_modified=False)
	for entry in manifest:
		name = document_id(entry)
		source = registry.get(entry["source_id"], {})
		values = {
			"register_id": entry["source_id"],
			"title": entry.get("title") or source.get("title"),
			"issuer": source.get("issuer"),
			"url": entry["url"],
			"revision": entry.get("revision"),
			"retrieved_on": entry["retrieved_on"],
			"sha256": entry["sha256"],
			"size": entry["size"],
			"path": entry["file"],
			"used_by": used_by_text(source.get("used_by") or {}),
			"superseded": 0,
		}
		if frappe.db.exists("US Source Document", name):
			frappe.db.set_value("US Source Document", name, values, update_modified=False)
		else:
			frappe.get_doc({"doctype": "US Source Document", "document_id": name, **values}).insert(
				ignore_permissions=True
			)
