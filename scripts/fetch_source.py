"""Fetch one official source file of region us and record it (spec section 10.2, MNT-02, DEC-063).

Usage:
  python -I scripts/fetch_source.py <SRC-ID> <url> --revision "<revision>" [--name <file name>]
      [--text-pages 3,4] [--title "<title>"]

A thin wrapper of `compliance_maintenance.fetch.fetch("us", ...)` of the compliance-maintenance
repository (found by scripts/maintenance_paths.py); run it in the bench Python (pypdf):
- The file goes to regions/us/sources/<SRC-ID>/<name>, and its manifest row is added (or replaced).
- With --text-pages, the PDF itself is not stored (DEC-013): the text of the named pages is.
- A row is added to phase-reports-usa/SOURCES.md, as before.
After a fetch, run scripts/build_citations.py so that the app cites the new file.
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from maintenance_paths import maintenance_root

BENCH = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SOURCES_MD = os.path.join(BENCH, "phase-reports-usa", "SOURCES.md")


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("source_id")
	parser.add_argument("url")
	parser.add_argument("--revision", required=True)
	parser.add_argument("--name")
	parser.add_argument("--title", default="")
	parser.add_argument("--text-pages")
	args = parser.parse_args()

	sys.path.insert(0, maintenance_root())
	from compliance_maintenance.fetch import fetch

	rows = fetch("us", args.source_id, args.url, args.revision, args.name, args.title, args.text_pages)
	with open(SOURCES_MD, "a") as fh:
		for row in rows:
			fh.write(
				f"| {row['source_id']} | {row['file']} | {row['url']} | {row['retrieved_on']} | "
				f"{row['sha256']} | {row['revision']} |\n"
			)
	for row in rows:
		print(f"{row['file']} {row['sha256']} {row['size']}")
	return 0


if __name__ == "__main__":
	sys.exit(main())
