"""Source check of the gate (spec section 10.3). Exit code 0 when all rules hold.

Usage: python scripts/check_sources.py [--package <usa_compliance package folder>] [--region <folder>]

The sources live in the compliance-maintenance repository (DEC-063): the region folder holds
registry.yaml, manifest.json and sources/<SRC-ID>/<files> (see scripts/maintenance_paths.py).
1. Each file under sources/<SRC-ID>/ of the region has a manifest row with a matching SHA-256 and size.
2. Each manifest row has all its keys, names a file under sources/<its SRC-ID>/ that exists,
   and a source ID of the registry. A row with "stored": false records a file that is not kept
   in the repository (DEC-013): it needs a stored excerpt row that names it in "excerpt_of".
3. Each row of each data JSON file (data/ and its subfolders) has a `source` tag whose ID has a
   manifest row. A data file has `rows` (a list) or `tables` (a dict of lists).
   data/source_citations.json is exempt: its rows are the citations themselves (`source_id`).
4. Each shipped US Tax Year Value row has a fetched source, or confirmed false and a note.
5. data/source_citations.json is byte for byte the output of scripts/build_citations.py.
"""

import argparse
import hashlib
import json
import os
import sys

import yaml

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "scripts"))

from build_citations import DATA_FILE as CITATIONS_FILE
from build_citations import render as render_citations
from maintenance_paths import manifest_path, region_dir, registry_path

DATA_KEYS = {"$comment", "extractor", "rows", "tables"}
MANIFEST_KEYS = ("source_id", "file", "url", "revision", "retrieved_on", "sha256", "size")


def sha256(path):
	h = hashlib.sha256()
	with open(path, "rb") as fh:
		for chunk in iter(lambda: fh.read(1 << 16), b""):
			h.update(chunk)
	return h.hexdigest()


def manifest_problems(region, manifest, registry):
	problems = []
	excerpts = {
		row.get("excerpt_of") for row in manifest if row.get("excerpt_of") and row.get("stored", True)
	}
	for i, row in enumerate(manifest):
		missing = [k for k in MANIFEST_KEYS if k not in row]
		if missing:
			problems.append(f"manifest row {i}: missing {', '.join(missing)}")
			continue
		folder = os.path.join("sources", row["source_id"]) + os.sep
		if not os.path.normpath(row["file"]).startswith(folder):
			problems.append(f"manifest: {row['file']} is not under {folder}")
			continue
		if row["source_id"] not in registry:
			problems.append(f"manifest: {row['source_id']} is not in registry.yaml")
		if row.get("stored") is False:
			if row["file"] not in excerpts:
				problems.append(f"manifest: {row['file']} is not stored and has no stored excerpt")
			continue
		path = os.path.join(region, row["file"])
		if not os.path.exists(path):
			problems.append(f"manifest: {row['file']} does not exist")
			continue
		if sha256(path) != row["sha256"]:
			problems.append(f"manifest: SHA-256 of {row['file']} does not match")
		if os.path.getsize(path) != row["size"]:
			problems.append(f"manifest: size of {row['file']} does not match")
	return problems


def unlisted_files(region, manifest):
	sources = os.path.join(region, "sources")
	listed = {row.get("file") for row in manifest}
	problems = []
	for root, _dirs, files in os.walk(sources):
		for name in files:
			if name.startswith("."):
				continue
			rel = os.path.relpath(os.path.join(root, name), region)
			if rel not in listed:
				problems.append(f"{rel}: no manifest row")
	return problems


def data_files(pkg):
	data = os.path.join(pkg, "data")
	for root, dirs, files in os.walk(data):
		dirs[:] = sorted(dirs)
		for name in sorted(files):
			if not name.startswith("."):
				yield os.path.join(root, name)


def iter_rows(data):
	"""Rows of a data file: the list `rows`, or each list in the dict `tables`."""
	if not isinstance(data, dict) or not (
		isinstance(data.get("rows"), list) or isinstance(data.get("tables"), dict)
	):
		raise ValueError("a data file needs `rows` (a list) or `tables` (a dict of lists)")
	if not isinstance(data.get("$comment", ""), str) or not isinstance(data.get("extractor") or "", str):
		raise ValueError("`$comment` and `extractor` hold text only")
	extra = set(data) - DATA_KEYS
	if extra:
		raise ValueError(f"keys with no source tag: {', '.join(sorted(extra))} (put each value in a row)")
	yield from data.get("rows", [])
	for table in data.get("tables", {}).values():
		yield from table


def data_problems(pkg, registry, fetched, manifest_files):
	problems, count = [], 0
	for path in data_files(pkg):
		rel = os.path.relpath(path, pkg)
		if not path.endswith(".json"):
			problems.append(
				f"{rel}: a data file is JSON with source tags; keep source files in compliance-maintenance"
			)
			continue
		if rel == CITATIONS_FILE:
			continue
		with open(path) as fh:
			data = json.load(fh)
		try:
			rows = list(iter_rows(data))
		except ValueError as e:
			problems.append(f"{rel}: {e}")
			continue
		seen = set()
		for i, row in enumerate(rows):
			count += 1
			tag = row.get("source") if isinstance(row, dict) else None
			if not tag:
				problems.append(f"{rel} row {i}: no source tag")
				continue
			sid = tag.split()[0]
			if rel == os.path.join("data", "tax_year_values.json"):
				problems += tax_year_row_problems(rel, i, row, seen, manifest_files)
				if sid not in registry:
					problems.append(f"{rel} row {i}: {sid} is not in the registry")
				elif sid not in fetched and (row.get("confirmed") or not row.get("notes")):
					problems.append(
						f"{rel} row {i}: {sid} is not fetched, so the row needs confirmed false and a note"
					)
			elif sid not in fetched:
				problems.append(f"{rel} row {i}: {sid} has no manifest row")
	return problems, count


def tax_year_row_problems(rel, i, row, seen, manifest_files):
	"""The rules of the US Tax Year Value controller, so that a bad shipped row never breaks migrate."""
	from usa_compliance.value_rules import (
		period_format_code,
		period_problem_code,
		row_identity,
		value_problem_code,
	)

	problems = []
	if not row.get("key") or not row.get("value_type"):
		return [f"{rel} row {i}: needs a key and a value_type"]
	if code := period_format_code(row.get("tax_year"), row.get("effective_from")):
		return [f"{rel} row {i}: {code} (write the tax year as an integer, the date as YYYY-MM-DD)"]
	if code := period_problem_code(row.get("tax_year"), row.get("effective_from")):
		problems.append(f"{rel} row {i}: {code} (set tax_year or effective_from)")
	source_file = row.get("source_file")
	if source_file and manifest_files.get(source_file) != (row.get("source") or "").split(" ")[0]:
		problems.append(f"{rel} row {i}: source_file {source_file} is not a manifest file of its source")
	if code := value_problem_code(row["value_type"], row.get("value")):
		problems.append(f"{rel} row {i}: {code} for type {row['value_type']}")
	identity = row_identity(row)
	if identity in seen:
		problems.append(f"{rel} row {i}: the same key and period is in the file twice")
	seen.add(identity)
	return problems


def citation_problems(pkg, region):
	path = os.path.join(pkg, CITATIONS_FILE)
	if not os.path.exists(path):
		return [f"{CITATIONS_FILE}: missing (run scripts/build_citations.py)"]
	with open(path, encoding="utf-8") as fh:
		if fh.read() != render_citations(region):
			return [f"{CITATIONS_FILE}: not current (run scripts/build_citations.py)"]
	return []


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("--package", default=os.path.join(REPO, "usa_compliance"))
	parser.add_argument("--region", default=None)
	args = parser.parse_args()
	pkg, region = args.package, args.region or region_dir()
	with open(manifest_path(region)) as fh:
		manifest = json.load(fh)["files"]
	with open(registry_path(region)) as fh:
		registry = {s["id"] for s in yaml.safe_load(fh)["sources"]}
	problems = manifest_problems(region, manifest, registry) + unlisted_files(region, manifest)
	problems += citation_problems(pkg, region)
	fetched = {row.get("source_id") for row in manifest}
	manifest_files = {row.get("file"): row.get("source_id") for row in manifest}
	found, data_rows = data_problems(pkg, registry, fetched, manifest_files)
	problems += found
	for p in problems:
		print("  " + p)
	print(f"source check: {len(manifest)} manifest files, {data_rows} data rows, {len(problems)} problems")
	return 1 if problems else 0


if __name__ == "__main__":
	sys.exit(main())
