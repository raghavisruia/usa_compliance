"""Build usa_compliance/data/source_citations.json from the registry and manifest of region us (DEC-063).

Usage: python scripts/build_citations.py [--region <region folder>] [--package <package folder>]

A site keeps no source file, manifest or registry: each data value cites its source by this file.
One row for each source ID of the manifest, from its newest stored file (or its newest file when
none is stored), sorted by source ID. `files` lists each file of the source, so that a value can cite
the file it names in `source_file` (MNT-06: a value of tax year 2025 cites the 2025 revision).
The source check fails when the file differs from a new build.
"""

import argparse
import json
import os
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from maintenance_paths import manifest_path, region_dir, registry_path

DATA_FILE = os.path.join("data", "source_citations.json")
COMMENT = (
	"The citation of each official source: built by scripts/build_citations.py from "
	"compliance-maintenance regions/us; do not edit"
)


def newest_file(entries: list[dict]) -> dict:
	"""The newest stored file of a source, else its newest file."""
	stored = [e for e in entries if e.get("stored", True)] or entries
	return max(stored, key=lambda e: e["retrieved_on"])


def build(region: str) -> dict:
	with open(manifest_path(region)) as fh:
		manifest = json.load(fh)["files"]
	with open(registry_path(region)) as fh:
		registry = {s["id"]: s for s in yaml.safe_load(fh)["sources"]}
	by_source = {}
	for entry in manifest:
		by_source.setdefault(entry["source_id"], []).append(entry)
	rows = []
	for source_id in sorted(by_source):
		entry = newest_file(by_source[source_id])
		source = registry.get(source_id, {})
		rows.append(
			{
				"source_id": source_id,
				"title": entry.get("title") or source.get("title") or "",
				"issuer": source.get("issuer") or "",
				"revision": entry.get("revision") or "",
				"url": entry["url"],
				"sha256": entry["sha256"],
				"retrieved_on": entry["retrieved_on"],
				# A source that the registry no longer lists: kept, because older values cite it.
				"superseded": source_id not in registry,
				"files": [
					{
						"file": e["file"],
						"title": e.get("title") or source.get("title") or "",
						"revision": e.get("revision") or "",
						"url": e["url"],
						"sha256": e["sha256"],
						"retrieved_on": e["retrieved_on"],
					}
					for e in sorted(by_source[source_id], key=lambda e: e["file"])
				],
			}
		)
	return {"$comment": COMMENT, "rows": rows}


def render(region: str) -> str:
	return json.dumps(build(region), indent=1, ensure_ascii=False) + "\n"


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("--region", default=None)
	parser.add_argument("--package", default=os.path.join(REPO, "usa_compliance"))
	args = parser.parse_args()
	region = args.region or region_dir()
	with open(os.path.join(args.package, DATA_FILE), "w", encoding="utf-8") as fh:
		fh.write(render(region))
	print(f"{DATA_FILE}: {len(build(region)['rows'])} sources")
	return 0


if __name__ == "__main__":
	sys.exit(main())
