"""Bench commands of the app."""

import click
from frappe.commands import get_site, pass_context


@click.command("usa-compliance-self-check")
@click.option(
	"--force",
	is_flag=True,
	help="Run the golden part on a site that does not allow tests. Only the commits of frappe.db are held back: use it on a copy of the site, or with the scheduler paused.",
)
@pass_context
def self_check(context, force=False):
	"""MNT-13: build the sample outputs and compare them with the data and golden files."""
	import frappe

	from usa_compliance.maintenance.self_check import run

	site = get_site(context)
	frappe.init(site=site)
	frappe.connect()
	try:
		report = run(force=force)
	finally:
		frappe.destroy()
	for row in report["results"]:
		click.echo(
			f"{'SKIP' if row.get('skipped') else 'PASS' if row['ok'] else 'FAIL'}  {row['check']}"
			+ (f"\n      {row['detail']}" if row["detail"] else "")
		)
	click.echo("SELF-CHECK PASS" if report["ok"] else "SELF-CHECK FAIL")
	if not report["ok"]:
		raise SystemExit(1)


commands = [self_check]
