"""Economic nexus tracker (ST-08): the sales of a company by ship-to state against the threshold
of each state (Economic Nexus Rule, from SRC-SST-05)."""

import frappe
from frappe.utils import add_days, add_months, flt, get_first_day, get_last_day, getdate

from usa_compliance.sources import load_data
from usa_compliance.us_sales_tax.exemption import ship_to_states

# A state is "Near" at this share of its threshold (an app choice, DEC-153)
NEAR_SHARE = 0.8


def make_rules():
	"""The rules of the source, made or brought up to date (the marketplace flag that an admin set
	stays)."""
	for row in load_data("economic_nexus_rules")["tables"]["rules"]:
		values = {
			"amount_threshold": row["amount_threshold"],
			"amount_comparison": row["amount_comparison"],
			"count_threshold": row["count_threshold"],
			"join": row["join"],
			"period_rule": row["period_rule"],
			"effective_from": row["effective_from"] or None,
			"source_document": row["source"],
		}
		if frappe.db.exists("Economic Nexus Rule", row["state"]):
			frappe.db.set_value("Economic Nexus Rule", row["state"], values, update_modified=False)
		else:
			frappe.get_doc({"doctype": "Economic Nexus Rule", "state": row["state"], **values}).insert(
				ignore_permissions=True
			)


# The period rules that the source states; for another state the tracker assumes the previous or
# the current calendar year and says so on the row
STATED_PERIODS = (
	"Previous calendar year",
	"Previous 12 months",
	"Preceding four sales tax quarters",
	"Previous or current calendar year",
)
ASSUMED = "(assumed: the source states no period)"


def quarter_first_month(state: str) -> int:
	"""The first month of a sales tax quarter of the state (SRC-SST-05 state pages), else 1."""
	for row in load_data("economic_nexus_rules")["tables"].get("sales_tax_quarters", []):
		if row["state"] == state:
			return row["first_month"]
	return 1


def periods(rule, on_date) -> list[tuple]:
	"""The periods to measure, as of the date: one or two (previous or current year)."""
	on_date = getdate(on_date)
	year_start = getdate(f"{on_date.year}-01-01")
	previous = (getdate(f"{on_date.year - 1}-01-01"), getdate(f"{on_date.year - 1}-12-31"))
	current = (year_start, on_date)
	twelve = (add_days(add_months(on_date, -12), 1), on_date)
	if rule.period_rule == "Previous calendar year":
		return [previous]
	if rule.period_rule == "Previous 12 months":
		return [twelve]
	if rule.period_rule == "Preceding four sales tax quarters":
		# The quarters of the state (New York: March to May, and so on), else calendar quarters
		first = quarter_first_month(rule.state)
		quarter_start = get_first_day(add_months(on_date, -((on_date.month - first) % 3)))
		return [(add_months(quarter_start, -12), add_days(quarter_start, -1))]
	if rule.period_rule == "Previous or current calendar year":
		return [previous, current]
	# Not stated in the source: the previous or the current calendar year, the usual rule
	return [previous, current]


def exceeds(rule, amount: float, count: int) -> bool:
	over_amount = flt(rule.amount_threshold) and (
		amount > flt(rule.amount_threshold)
		if rule.amount_comparison == ">"
		else amount >= flt(rule.amount_threshold)
	)
	over_count = bool(rule.count_threshold) and count >= int(rule.count_threshold)
	if rule.join == "and":
		return bool(over_amount and over_count)
	return bool(over_amount or over_count)


def sales_by_state(company: str, from_date, to_date, marketplace: bool) -> dict:
	sales = {}
	invoices = frappe.get_all(
		"Sales Invoice",
		filters={"company": company, "docstatus": 1, "posting_date": ["between", [from_date, to_date]]},
		fields=[
			"name",
			"base_net_total",
			"shipping_address_name",
			"customer_address",
			"us_marketplace_sale",
			"is_return",
			"is_consolidated",
		],
	)
	states = ship_to_states(invoices)
	# A consolidated invoice of the till is as many sales as the POS Invoices in it
	merged = [inv.name for inv in invoices if inv.is_consolidated]
	pos_counts = {}
	if merged:
		for row in frappe.get_all(
			"POS Invoice",
			filters={"consolidated_invoice": ["in", merged], "docstatus": 1, "is_return": 0},
			fields=["consolidated_invoice", {"COUNT": "*", "as": "n"}],
			group_by="consolidated_invoice",
		):
			pos_counts[row.consolidated_invoice] = row.n
	for inv in invoices:
		if inv.us_marketplace_sale and not marketplace:
			continue
		state = states.get(inv.name)
		if not state:
			continue
		amount, count = sales.get(state, (0.0, 0))
		sales[state] = (
			amount + flt(inv.base_net_total),
			count + (0 if inv.is_return else pos_counts.get(inv.name, 1)),
		)
	return sales


def tracker(company: str, on_date) -> list[dict]:
	"""For each state with a rule: the sales and transactions of the measured period, the
	threshold and the status (Exceeded, Near, Below), and the registration if any."""
	# A registration counts while it is in force on the date
	registered = {
		row.state
		for row in frappe.get_all(
			"Tax Registration",
			filters={"company": company, "tax_type": "Sales and use", "start_date": ["<=", on_date]},
			fields=["state", "end_date"],
		)
		if not row.end_date or getdate(row.end_date) >= getdate(on_date)
	}
	rows = []
	cache = {}
	for rule in frappe.get_all("Economic Nexus Rule", fields=["*"], order_by="state"):
		best = None
		for start, end in periods(rule, on_date):
			# A rule counts only for a period that ends after it took effect
			if rule.effective_from and getdate(end) < getdate(rule.effective_from):
				continue
			key = (start, end, bool(rule.marketplace_included))
			if key not in cache:
				cache[key] = sales_by_state(company, start, end, bool(rule.marketplace_included))
			amount, count = cache[key].get(rule.state, (0.0, 0))
			candidate = (exceeds(rule, amount, count), amount, count, start, end)
			best = max(best or candidate, candidate, key=lambda c: (c[0], c[1]))
		if not best:
			continue
		over, amount, count, start, end = best
		share = amount / flt(rule.amount_threshold) if flt(rule.amount_threshold) else 0
		status = "Exceeded" if over else "Near" if share >= NEAR_SHARE else "Below"
		if not amount and not count:
			continue
		rows.append(
			{
				"state": rule.state,
				"sales": flt(amount, 2),
				"transactions": count,
				"amount_threshold": rule.amount_threshold,
				"count_threshold": rule.count_threshold,
				"period": f"{start} to {end}" + ("" if rule.period_rule in STATED_PERIODS else " " + ASSUMED),
				"status": status,
				"registered": rule.state in registered,
				"action": action_of(status, rule.state in registered),
			}
		)
	return rows


def action_of(status: str, registered: bool) -> str:
	"""What the user does next (US-ST-04)."""
	if registered:
		return "Registered"
	return {"Exceeded": "Register now", "Near": "Watch"}.get(status, "")
