"""Source-derived data and source citations (spec section 10, MNT-01, MNT-02, DEC-063).

A site keeps no source file, manifest or registry: they live in the compliance-maintenance
repository, and only the scripts read them.
- `data/*.json`: data that the app derives from a source. Each row has a `source` tag:
  "<SRC-ID> <section>".
- `data/source_citations.json`: the citation of each fetched source, built by
  scripts/build_citations.py.
"""

import copy
import functools
import json
import os

APP_PATH = os.path.dirname(os.path.realpath(__file__))
DATA_PATH = os.path.join(APP_PATH, "data")


def read_app_file(path: str, mode: str = "r"):
	"""Read a file of the usa_compliance package. A path outside the package is refused."""
	real = os.path.realpath(path)
	if os.path.commonpath([real, APP_PATH]) != APP_PATH:
		raise ValueError(f"{path} is outside the usa_compliance package")
	# The path is checked above, so the file-traversal rule does not apply.
	with open(real, mode) as fh:  # nosemgrep
		return fh.read()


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


def citation(source_id: str, file: str | None = None) -> dict | None:
	"""The citation of a source (title, issuer, revision, URL, SHA-256) from
	data/source_citations.json: of the named file (a manifest path, "sources/<SRC-ID>/<name>"), else
	of the newest file of the source. None for a source or file that is not fetched."""
	for row in load_data("source_citations")["rows"]:
		if row["source_id"] != source_id:
			continue
		files = row.pop("files", [])
		if not file:
			return row
		named = next((f for f in files if f["file"] == file), None)
		return {**row, **named} if named else None
	return None


def source_name(tag: str) -> str:
	"""The readable name of a source tag for a user, from its citation:
	"SRC-IRS-94 keep_records.html: ..." -> "IRS: How long should I keep records?". The tag itself
	when the source is not fetched."""
	source_id = source_id_of(tag)
	parts = tag.split(None, 1)
	file = parts[1].split(":")[0].split()[0] if len(parts) > 1 else None
	cited = (file and citation(source_id, f"sources/{source_id}/{file}")) or citation(source_id)
	if not cited:
		return tag
	issuer = cited.get("issuer")
	if not issuer or any(part.strip() in cited["title"] for part in issuer.split("/")):
		return cited["title"]
	return f"{issuer}: {cited['title']}"
