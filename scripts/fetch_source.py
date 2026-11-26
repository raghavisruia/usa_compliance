"""Fetch one official source file and record it (spec section 10.2, MNT-02).

Usage:
  python -I scripts/fetch_source.py <SRC-ID> <url> --revision "<revision>" [--name <file name>]
      [--text-pages 3,4] [--title "<title>"]

- The file goes to usa_compliance/data/sources/<SRC-ID>/<name>.
- A manifest row is added (or replaced for the same file): source_id, file, url, title, revision,
  retrieved_on, sha256, size.
- A row is added to phase-reports-usa/SOURCES.md.
- With --text-pages, the PDF itself is not stored (DEC-013): the manifest keeps its URL, SHA-256 and
  size with "stored": false, and the text of the named pages (1-based) is stored as <name>.pages.txt
  with its own manifest row. An extractor reads the text file.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import date

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(REPO, "usa_compliance")
BENCH = os.path.dirname(os.path.dirname(REPO))
MANIFEST = os.path.join(PKG, "data", "sources", "manifest.json")
SOURCES_MD = os.path.join(BENCH, "phase-reports-usa", "SOURCES.md")
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


def download(url, path):
	subprocess.run(["curl", "-sSfL", "--max-time", "300", "-A", USER_AGENT, "-o", path, url], check=True)


def digest(path):
	h = hashlib.sha256()
	with open(path, "rb") as fh:
		for chunk in iter(lambda: fh.read(1 << 16), b""):
			h.update(chunk)
	return h.hexdigest()


def pdf_pages_text(path, pages):
	"""Text of the given 1-based pages, run in the bench Python (pypdf), isolated."""
	code = (
		"import sys, pypdf\n"
		"r = pypdf.PdfReader(sys.argv[1])\n"
		"for n in sys.argv[2].split(','):\n"
		"    sys.stdout.write(f'=== page {n}\\n' + (r.pages[int(n) - 1].extract_text() or '') + '\\n')\n"
	)
	python = os.path.join(BENCH, "env", "bin", "python")
	out = subprocess.run(
		[python, "-I", "-c", code, path, pages], check=True, capture_output=True, text=True
	).stdout
	return out


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("source_id")
	parser.add_argument("url")
	parser.add_argument("--revision", required=True)
	parser.add_argument("--name")
	parser.add_argument("--title", default="")
	parser.add_argument("--text-pages")
	args = parser.parse_args()

	name = args.name or os.path.basename(args.url.split("?")[0]) or "index.html"
	folder = os.path.join(PKG, "data", "sources", args.source_id)
	os.makedirs(folder, exist_ok=True)
	today = date.today().isoformat()
	rows = []
	with tempfile.TemporaryDirectory() as tmp:
		fetched = os.path.join(tmp, name)
		download(args.url, fetched)
		full = {
			"source_id": args.source_id,
			"file": os.path.join("data", "sources", args.source_id, name),
			"url": args.url,
			"title": args.title,
			"revision": args.revision,
			"retrieved_on": today,
			"sha256": digest(fetched),
			"size": os.path.getsize(fetched),
		}
		if args.text_pages:
			full["stored"] = False
			text_name = name + ".pages.txt"
			text_path = os.path.join(folder, text_name)
			with open(text_path, "w") as fh:
				fh.write(f"# Text of pages {args.text_pages} of {args.url} (SHA-256 {full['sha256']})\n")
				fh.write(pdf_pages_text(fetched, args.text_pages))
			rows = [
				full,
				{
					**full,
					"file": os.path.join("data", "sources", args.source_id, text_name),
					"sha256": digest(text_path),
					"size": os.path.getsize(text_path),
					"stored": True,
					"excerpt_of": full["file"],
				},
			]
		else:
			os.replace(fetched, os.path.join(folder, name))
			rows = [full]

	with open(MANIFEST) as fh:
		manifest = json.load(fh)
	files = {row["file"] for row in rows}
	manifest["files"] = [r for r in manifest["files"] if r["file"] not in files] + rows
	manifest["files"].sort(key=lambda r: (r["source_id"], r["file"]))
	with open(MANIFEST, "w") as fh:
		json.dump(manifest, fh, indent=1)
		fh.write("\n")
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
