"""Shared helpers of the extractors (MNT-03). Deterministic: no network, no clock, no LLM.

Each extractor: `python -I scripts/extract/<SRC-ID>.py --out <dir>` writes its data files at their
package paths under <dir>. With no --out it writes into the package. The stored sources are read from
the region folder of compliance-maintenance (scripts/maintenance_paths.py, DEC-063).
"""

import argparse
import html
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import maintenance_paths

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PKG = os.path.join(REPO, "usa_compliance")


def source_path(source_id, name):
	return maintenance_paths.source_path(source_id, name)


def read_text(source_id, name):
	with open(source_path(source_id, name), encoding="utf-8", errors="replace") as fh:
		return fh.read()


def html_text(raw):
	"""Plain text of an HTML page, with single spaces."""
	raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
	raw = re.sub(r"<[^>]+>", " ", raw)
	return re.sub(r"\s+", " ", html.unescape(raw)).strip()


def require(text, quote, source):
	"""Stop when the source no longer states the quote: a person must check the change."""
	normalized = re.sub(r"\s+", " ", text)
	if quote not in normalized:
		raise SystemExit(f"{source}: the source no longer contains: {quote!r}")
	return quote


def write(data_file, payload):
	parser = argparse.ArgumentParser()
	parser.add_argument("--out", default=PKG)
	args = parser.parse_args()
	path = os.path.join(args.out, data_file)
	os.makedirs(os.path.dirname(path), exist_ok=True)
	with open(path, "w", encoding="utf-8") as fh:
		json.dump(payload, fh, indent=1, ensure_ascii=False)
		fh.write("\n")


def pdf_page(source_id, name, page):
	"""The text of one page (1-based) of a stored PDF, with single spaces. Uses pypdf, so run the
	extractor in the bench Python."""
	import logging

	import pypdf

	logging.disable(logging.WARNING)
	reader = pypdf.PdfReader(source_path(source_id, name))
	text = reader.pages[page - 1].extract_text() or ""
	return re.sub(
		r"\s+",
		" ",
		text.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"'),
	)


def header(source_id):
	return {
		"$comment": f"Built by scripts/extract/{source_id}.py. Do not edit.",
		"extractor": f"scripts/extract/{source_id}.py",
	}


def poppler_page(source_id, name, page, layout=False):
	"""The text of one page (1-based) of a stored PDF by pdftotext (poppler), with single spaces and
	the hyphens of line breaks joined. For PDFs whose pypdf text splits words. With `layout`, the
	lines keep the layout of the page (for a table beside a column of text)."""
	import subprocess

	if layout:
		return subprocess.run(
			["pdftotext", "-layout", "-f", str(page), "-l", str(page), source_path(source_id, name), "-"],
			capture_output=True,
			text=True,
			check=True,
		).stdout
	text = subprocess.run(
		["pdftotext", "-f", str(page), "-l", str(page), source_path(source_id, name), "-"],
		capture_output=True,
		text=True,
		check=True,
	).stdout
	text = text.replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
	text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
	return re.sub(r"\s+", " ", text)
