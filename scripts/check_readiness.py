"""Maintenance readiness checks of the gate (spec section 20.2, MNT-01 to MNT-07).

Usage: python scripts/check_readiness.py [<comma-separated SRC-IDs of the phase>] [--package <folder>]
       [--region <folder>]
The registry and the stored sources live in the region folder of compliance-maintenance (DEC-063,
scripts/maintenance_paths.py).
1. registry.yaml is valid against schemas/registry.schema.json of compliance-maintenance.
2. Each source of the phase, and each source that a data row or a code path is tagged with, has a
   registry entry whose used_by is not empty and names each tagged file.
3. Each extractor of the registry rebuilds its data files byte for byte from the stored source.
   Interface: `python -I <extractor> --out <dir>` writes each data file at its package path under <dir>.
4. Each source that a data row or a code path is tagged with has at least one test that carries
   @source("<ID>").
5. No value of spec section 11 is a literal in the code.
6. Each golden file has a build-method sidecar (<file>.source.md with "Source:" and "Method:").
7. Each source ID in a tag (data, code, test, golden) is in the registry, once.
8. Each data file with tagged rows is built by an extractor (MNT-03). data/tax_year_values.json is
   kept by hand from the cited sources (spec section 11) and is the only exemption.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile

import jsonschema
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PKG = os.path.join(REPO, "usa_compliance")
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)

from maintenance_paths import ENV as MAINTENANCE_ENV
from maintenance_paths import region_dir, registry_path, schema_path

from scripts.artifacts import index
from usa_compliance.tests import rules

EMPTY = {"data": [], "code": [], "test": [], "golden": []}
HAND_KEPT_DATA = {"data/tax_year_values.json"}


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("phase_sources", nargs="?", default="")
	parser.add_argument("--package", default=PKG)
	parser.add_argument("--region", default=None)
	parser.add_argument("--no-lint", action="store_true")
	args = parser.parse_args()
	phase_sources = [s for s in args.phase_sources.split(",") if s]
	region = args.region or region_dir()
	problems, summary = readiness(args.package, phase_sources, lint=not args.no_lint, region=region)
	for p in problems:
		print("  " + p)
	print(summary)
	return 1 if problems else 0


def readiness(pkg, phase_sources, lint=True, region=None):
	problems = []
	region = region or region_dir()
	with open(registry_path(region)) as fh:
		registry = yaml.safe_load(fh)["sources"]
	with open(schema_path("registry.schema.json", region)) as fh:
		schema = json.load(fh)
	by_id = {}
	validator = jsonschema.Draft202012Validator(schema)
	for entry in registry:
		if entry["id"] in by_id:
			problems.append(f"registry {entry['id']}: the ID is in the registry twice")
		by_id[entry["id"]] = entry
		for err in validator.iter_errors(entry):
			problems.append(f"registry {entry.get('id')}: {err.message}")
		problems += url_problems(entry)
	problems += unextracted_data(pkg, registry)

	all_tags = index(pkg)
	for sid in sorted(set(all_tags) - set(by_id)):
		first = next(ref for refs in all_tags[sid].values() for ref in refs)
		problems.append(f"{sid}: a tag names this source, but it is not in registry.yaml ({first})")
	tags = {sid: all_tags.get(sid, EMPTY) for sid in by_id}
	tagged = {sid for sid, found in tags.items() if found["data"] or found["code"]}
	problems += used_by_problems(sorted(set(phase_sources) | tagged), by_id, tags)
	for sid in sorted(tagged):
		if not tags[sid]["test"]:
			problems.append(f'{sid}: data or code is tagged with it, but no test carries @source("{sid}")')
	for entry in registry:
		if entry.get("extractor"):
			data_files = entry.get("used_by", {}).get("data_files", [])
			problems += check_extractor(pkg, entry["id"], entry["extractor"], data_files, region)
	if lint:
		problems += rules.all_yearly_literals()
	problems += golden_problems(pkg)
	summary = (
		f"readiness: {len(registry)} registry entries, {len(phase_sources)} phase sources, "
		f"{len(tagged)} tagged sources, {len(problems)} problems"
	)
	return problems, summary


def url_problems(entry):
	"""Each URL of the registry is an https URL with a host (the schema format "uri" needs a library)."""
	from urllib.parse import urlparse

	out = []
	for url in [*entry.get("urls", []), entry.get("watch", {}).get("index_url") or ""]:
		parsed = urlparse(url)
		if url and (parsed.scheme != "https" or not parsed.netloc or " " in url):
			out.append(f"registry {entry['id']}: {url} is not an https URL")
	return out


def unextracted_data(pkg, registry):
	"""Data files with tagged rows that no extractor of the registry builds."""
	built = {
		data_file
		for entry in registry
		if entry.get("extractor")
		for data_file in entry.get("used_by", {}).get("data_files", [])
	}
	problems = []
	data = os.path.join(pkg, "data")
	for root, _dirs, files in os.walk(data):
		for name in files:
			if not name.endswith(".json"):
				continue
			rel = os.path.relpath(os.path.join(root, name), pkg)
			with open(os.path.join(root, name)) as fh:
				content = json.load(fh)
			rows = content.get("rows", []) + [r for t in content.get("tables", {}).values() for r in t]
			if (
				any(isinstance(r, dict) and r.get("source") for r in rows)
				and rel not in built | HAND_KEPT_DATA
			):
				problems.append(
					f"{rel}: tagged rows, but no extractor of the registry builds the file (MNT-03)"
				)
	return problems


def used_by_problems(source_ids, by_id, tags):
	problems = []
	for sid in source_ids:
		entry = by_id.get(sid)
		if not entry:
			problems.append(f"{sid}: not in registry.yaml")
			continue
		used = entry.get("used_by") or {}
		if not any(used.get(k) for k in ("data_files", "code", "tests", "print_formats")):
			problems.append(f"{sid}: used_by has no data file, code, print format or test")
			continue
		named = (
			set(used.get("data_files", [])) | set(used.get("code", [])) | set(used.get("print_formats", []))
		)
		for ref in tags.get(sid, EMPTY)["data"] + tags.get(sid, EMPTY)["code"]:
			path = ref.split(":")[0].removeprefix("usa_compliance/")
			if path not in named:
				problems.append(f"{sid}: {path} carries the tag, but used_by does not name it")
	return problems


def check_extractor(pkg, sid, extractor, data_files, region):
	"""Run the extractor in a copy that holds only the scripts and the stored sources of the region
	(a maintenance folder that the copy names in $COMPLIANCE_MAINTENANCE_PATH), so that it cannot
	copy a shipped data file, and compare each data file byte for byte."""
	import shutil

	repo = os.path.dirname(pkg)
	if not os.path.exists(os.path.join(repo, extractor)):
		return [f"{sid}: extractor {extractor} does not exist"]
	if not data_files:
		return [f"{sid}: the extractor has no data file in used_by.data_files"]
	problems = []
	with tempfile.TemporaryDirectory() as tmp:
		copy = os.path.join(tmp, "repo")
		shutil.copytree(os.path.join(repo, "scripts"), os.path.join(copy, "scripts"))
		maintenance = os.path.join(tmp, "maintenance")
		region_copy = os.path.join(maintenance, "regions", "us")
		os.makedirs(region_copy)
		if os.path.isdir(os.path.join(region, "sources")):
			shutil.copytree(os.path.join(region, "sources"), os.path.join(region_copy, "sources"))
		out = os.path.join(tmp, "out")
		cmd = [sys.executable, "-I", os.path.join(copy, extractor), "--out", out]
		env = {**os.environ, MAINTENANCE_ENV: maintenance}
		result = subprocess.run(cmd, capture_output=True, cwd=copy, env=env)
		if result.returncode != 0:
			return [f"{sid}: extractor failed: {result.stderr.decode()[-400:]}"]
		for data_file in data_files:
			if data_file in HAND_KEPT_DATA:
				# Kept by hand (DEC-019): no extractor writes it; its rows cite their source.
				continue
			built = os.path.join(out, data_file)
			shipped = os.path.join(pkg, data_file)
			if not os.path.exists(built):
				problems.append(f"{sid}: the extractor did not write {data_file}")
				continue
			if not os.path.exists(shipped):
				problems.append(f"{sid}: {data_file} is not in the package")
				continue
			with open(built, "rb") as a, open(shipped, "rb") as b:
				if a.read() != b.read():
					problems.append(f"{sid}: extractor output differs from {data_file}")
	return problems


def golden_problems(pkg):
	out = []
	root = os.path.join(pkg, "tests", "golden")
	for dirpath, _dirs, files in os.walk(root):
		for name in files:
			if name.endswith(".source.md") or name == "README.md":
				continue
			sidecar = os.path.join(dirpath, name + ".source.md")
			rel = os.path.relpath(os.path.join(dirpath, name), os.path.dirname(pkg))
			if not os.path.exists(sidecar):
				out.append(f"{rel}: no build-method sidecar {name}.source.md")
				continue
			with open(sidecar) as fh:
				text = fh.read()
			if "Source:" not in text or "Method:" not in text:
				out.append(f"{rel}: the sidecar needs a Source: line and a Method: line")
			year = os.path.relpath(dirpath, root).split(os.sep)[0]
			if not year.isdigit():
				out.append(f"{rel}: golden files live in tests/golden/<tax_year>/")
	return out


if __name__ == "__main__":
	sys.exit(main())
