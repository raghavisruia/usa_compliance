"""MNT-10: release rules and the changelog.

- Version rule: a release whose changes are only data (usa_compliance/data/, CHANGES/, docs/) is a
  patch release; a release that changes code is a minor release (a major release is the owner's
  decision).
- Changelog: one entry for each change record CHANGES/<YYYY>/<change-id>.md of the release, with its
  title and its "User-facing text".

`python scripts/release.py version <current> <changed file>...` prints the next version.
`python scripts/release.py changelog <release> <change-id>...` prints the changelog of the release.
"""

import glob
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_ONLY = ("usa_compliance/data/", "CHANGES/", "docs/")


def next_version(current: str, changed: list[str]) -> str:
	major, minor, patch = (int(p) for p in current.split(".")[:3])
	if changed and all(path.startswith(DATA_ONLY) for path in changed):
		return f"{major}.{minor}.{patch + 1}"
	return f"{major}.{minor + 1}.0"


def record(change_id: str) -> dict | None:
	"""The change record; None for a record that a later change of the release removed."""
	paths = glob.glob(os.path.join(REPO, "CHANGES", "*", f"{change_id}.md"))
	if not paths:
		return None
	text = open(paths[0], encoding="utf-8").read()
	title = text.splitlines()[0].lstrip("# ").strip()
	match = re.search(r"^## User-facing text\s*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
	return {"change_id": change_id, "title": title, "user_text": match.group(1).strip() if match else ""}


def changelog(release: str, change_ids: list[str]) -> str:
	lines = [f"## {release}", ""]
	for change_id in change_ids:
		r = record(change_id)
		if not r:
			continue
		lines.append(f"- **{r['title']}**: {r['user_text'] or r['title']}")
	if not change_ids:
		lines.append("- No change of the tax data.")
	return "\n".join(lines) + "\n"


def main():
	if len(sys.argv) < 3 or sys.argv[1] not in ("version", "changelog"):
		raise SystemExit(__doc__)
	if sys.argv[1] == "version":
		print(next_version(sys.argv[2], sys.argv[3:]))
	else:
		print(changelog(sys.argv[2], sys.argv[3:]), end="")


if __name__ == "__main__":
	main()
