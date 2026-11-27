"""P13 (spec section 19): the traceability matrix. It reads the requirement rows of section 7 and the
MNT rows of section 20 of the spec, the phase of each (section 14), and the status and evidence of
each requirement in the Requirements tables of phase-reports-usa/P<NN>.md (a later phase report wins:
for example PTP-05 live in P12).

`python scripts/dev/traceability.py <spec> <phase-reports-usa>` prints the matrix (Markdown) and a
list of the requirements that no report covers.
"""

import glob
import os
import re
import sys

ID = re.compile(r"^\| ([A-Z]+-\d+)(?: \(([A-Z]\d)\))? \| (.+?) \|")
PHASE_OF = {
	"WS": "P01",
	"TR": "P01",
	"LOC": "P01",
	"PTP": "P02",
	"INF": "P03",
	"CHK": "P04",
	"ACH": "P05",
	"PP": "P05",
	"SEC": "P05",
	"DEP": "P06",
	"BNK": "P06",
	"ST": "P07",
	"TAX": "P08",
	"FA": "P09",
	"SL": "P10",
	"OTH": "P10",
	"PAY": "P11",
	"UX": "all",
	"MIG": "P03",
	"MNT": "P00",
}
EXCEPTIONS = {
	"LOC-07": "P08",
	"LOC-08": "P03",
	"LOC-09": "P12",
	"LOC-10": "P08",
	"LOC-11": "P01",
	"INF-13": "P12",
	"INF-17": "P12",
	"MIG-02": "P07",
	"MNT-10": "P13",
	"MNT-11": "P13",
	"MNT-12": "P13",
	"MNT-13": "P13",
	"MNT-14": "P13",
	"PAY-05": "P11",
}


def requirements(spec: str) -> list[dict]:
	out, seen = [], set()
	for line in open(spec, encoding="utf-8"):
		m = ID.match(line)
		if not m or m.group(1) in seen:
			continue
		cells = [c.strip() for c in line.strip().strip("|").split("|")]
		seen.add(m.group(1))
		# The UX, MIG and MNT rows of the spec have no level column
		level = next((c for c in cells if c in ("MUST", "SHOULD", "NICE")), "—")
		out.append({"id": m.group(1), "addition": m.group(2), "text": cells[1][:90], "level": level})
	return out


def normalize(status: str) -> str:
	"""One status: "met", or "BLOCKED:<step>" when the row names a step (the built part is in the
	evidence)."""
	steps = sorted(set(re.findall(r"BLOCKED:(X\d+)", status)))
	if steps:
		return "BLOCKED:" + ",".join(steps)
	return "met" if status.startswith("met") else status


def statuses(reports: str) -> dict:
	"""{requirement: (phase, status, evidence)} from the Requirements tables of the reports; a row
	"<ID> (live)" is kept as its own row."""
	out = {}
	for path in sorted(glob.glob(os.path.join(reports, "P[0-9][0-9].md"))):
		phase = os.path.basename(path)[:3]
		for line in open(path, encoding="utf-8"):
			m = re.match(r"^\| ([A-Z]+-\d+)( \(live\))?[^|]*\| ([^|]+) \| (.*)\|\s*$", line)
			if not m:
				continue
			status = m.group(3).strip()
			if not status.startswith(("met", "BLOCKED", "not met")):
				continue
			key = m.group(1) + (" (live)" if m.group(2) else "")
			evidence = m.group(4).strip()
			if status != normalize(status):
				evidence = f"{status}; {evidence}"
			out[key] = (phase, normalize(status), evidence)
	return out


def phase_of(rid: str) -> str:
	return EXCEPTIONS.get(rid) or PHASE_OF.get(rid.split("-")[0], "?")


def main():
	spec, reports = sys.argv[1], sys.argv[2]
	reqs = requirements(spec)
	found = statuses(reports)
	print("| Requirement | Level | Phase | Status | Evidence |")
	print("|---|---|---|---|---|")
	missing = []
	for r in reqs:
		phase, status, evidence = found.get(r["id"], (phase_of(r["id"]), "", ""))
		if not status:
			missing.append(r["id"])
		print(
			f"| {r['id']}{' (' + r['addition'] + ')' if r['addition'] else ''} | {r['level']} | {phase} | {status} | {evidence.replace('|', '/')} |"
		)
		if r["id"] + " (live)" in found:
			p, s, e = found[r["id"] + " (live)"]
			print(f"| {r['id']} (live) | {r['level']} | {p} | {s} | {e.replace('|', '/')} |")
	print()
	print(f"<!-- {len(reqs)} requirements, {len(missing)} with no status: {', '.join(missing)} -->")


if __name__ == "__main__":
	main()
