"""Fill the fields of one registry entry in registry.yaml of region us (compliance-maintenance, DEC-063),
and keep the comments.

Usage: python scripts/dev/registry_entry.py <spec.yaml> [--region <region folder>]
The spec is a list of {id, and the fields to set}. An id that is not in the registry is added at
the end, with the fields of the spec. Used by each phase to record its sources (MNT-01).
"""

import argparse
import os
import re
import sys

import yaml

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from maintenance_paths import region_dir, registry_path


def dump_value(value):
	return (
		yaml.safe_dump(value, default_flow_style=True, width=1000, allow_unicode=True)
		.strip()
		.removesuffix("...")
		.strip()
	)


def set_field(block, key, value, indent="  "):
	"""Replace `key: ...` (one line) in the block, or append it."""
	pattern = re.compile(rf"^{indent}{re.escape(key)}:.*$", re.M)
	line = f"{indent}{key}: {dump_value(value)}"
	if pattern.search(block):
		return pattern.sub(lambda _m: line, block, count=1)
	return block.rstrip("\n") + "\n" + line + "\n"


def update(text, spec):
	sid = spec.pop("id")
	m = re.search(rf"^- id: {re.escape(sid)}\n(?:  .*\n|    .*\n)*", text, re.M)
	if not m:
		entry = {"id": sid, **spec}
		return (
			text.rstrip("\n")
			+ "\n"
			+ yaml.safe_dump([entry], sort_keys=False, allow_unicode=True, width=1000)
		)
	block = m.group(0)
	used_by = spec.pop("used_by", None)
	for key, value in spec.items():
		block = set_field(block, key, value)
	if used_by:
		for key, value in used_by.items():
			block = set_field(block, key, value, indent="    ")
	return text[: m.start()] + block + text[m.end() :]


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("spec")
	parser.add_argument("--region", default=None)
	args = parser.parse_args()
	registry = registry_path(args.region or region_dir())
	with open(args.spec) as fh:
		specs = yaml.safe_load(fh)
	with open(registry) as fh:
		text = fh.read()
	for spec in specs:
		text = update(text, dict(spec))
	yaml.safe_load(text)
	with open(registry, "w") as fh:
		fh.write(text)


if __name__ == "__main__":
	main()
