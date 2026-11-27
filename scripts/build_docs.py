"""MNT-14: build the user docs from the data files.

Each template docs/src/<name>.md (Jinja) becomes docs/<name>.md. The functions of a template:
value(key, year) (a row of data/tax_year_values.json: the row of the tax year, else the latest row
with an effective date in or before the year), data(name) (a data file), rule(name, key) (a rule row of a data file),
money(amount) and month(number).

`python scripts/build_docs.py` writes the docs; `--check` exits 1 when a built doc differs from the
one in the repository (the gate and the test use it).
"""

import calendar
import json
import os
import sys

import jinja2

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(REPO, "usa_compliance", "data")
SRC = os.path.join(REPO, "docs", "src")
OUT = os.path.join(REPO, "docs")


def data(name: str) -> dict:
	with open(os.path.join(DATA, f"{name}.json")) as fh:
		return json.load(fh)


def value(key: str, year: int):
	"""The value of the tax year: its row, else the latest row with an effective date in or before
	the year (a docs page always names its year, so a value shipped before its date is not shown
	as the value of today, MNT-06)."""
	rows = [r for r in data("tax_year_values")["rows"] if r["key"] == key and not r.get("jurisdiction")]
	# A value that takes effect during the year is not the value of the whole year: the value in
	# effect on January 1 is
	rows = [r for r in rows if r.get("tax_year") == year] or [
		r for r in rows if r.get("effective_from") and r["effective_from"] <= f"{year}-01-01"
	]
	if not rows:
		raise SystemExit(f"build_docs: no value of {key} for {year}")
	return sorted(rows, key=lambda r: (r.get("tax_year") or 0, r.get("effective_from") or ""))[-1]["value"]


def rule(name: str, key: str):
	"""The value of a rule row of a data file with a table "rules"."""
	return next(r["value"] for r in data(name)["tables"]["rules"] if r["rule"] == key)


def money(amount) -> str:
	return f"${float(amount):,.0f}" if float(amount) == int(float(amount)) else f"${float(amount):,.2f}"


def month(number: int) -> str:
	return calendar.month_name[int(number)]


def build() -> dict:
	env = jinja2.Environment(
		loader=jinja2.FileSystemLoader(SRC), undefined=jinja2.StrictUndefined, keep_trailing_newline=True
	)
	out = {}
	for name in sorted(os.listdir(SRC)):
		if name.endswith(".md"):
			out[name] = env.get_template(name).render(
				value=value,
				data=data,
				rule=rule,
				money=money,
				month=month,
				note="built by scripts/build_docs.py",
			)
	return out


def main():
	check = "--check" in sys.argv
	stale = []
	for name, text in build().items():
		path = os.path.join(OUT, name)
		current = open(path).read() if os.path.exists(path) else None
		if check:
			if current != text:
				stale.append(name)
		elif current != text:
			with open(path, "w") as fh:
				fh.write(text)
	if stale:
		print("docs differ from the data: " + ", ".join(stale) + " (run python scripts/build_docs.py)")
		raise SystemExit(1)


if __name__ == "__main__":
	main()
