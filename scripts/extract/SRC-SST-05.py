"""Economic nexus thresholds of the states -> data/economic_nexus_rules.json (ST-08).

Source SRC-SST-05: the Streamlined Sales Tax Governing Board page "Remote Seller State Guidance",
which gives for each state the remote seller compliance date and threshold (stored as fetched).
For each state the extractor holds the rule in force now and the exact words of the source that
state it; it stops when the words are no longer in the row of the state. A state with no sales tax
or no threshold in the table (Delaware, Montana, New Hampshire, Oregon, Puerto Rico) has no rule.
Period words: "previous or current calendar year", "previous calendar year", "previous 12 months",
"preceding four sales tax quarters"; "not stated" where the row gives no period.
"""

import html
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _common import header, html_text, read_text, require, write

SOURCE = "SRC-SST-05"
NAME = "remote-seller-state-guidance.html"
PREV_OR_CURRENT = "Previous or current calendar year"
PREVIOUS = "Previous calendar year"
TWELVE = "Previous 12 months"
QUARTERS = "Preceding four sales tax quarters"
NOT_STATED = "Not stated"

# (state, code, words of the source, amount, comparison, count, join, period, effective_from)
RULES = [
	(
		"Alabama",
		"AL",
		"more than $250,000 in prior calendar year; No transaction threshold",
		250000,
		">",
		0,
		"",
		PREVIOUS,
		"2018-10-01",
	),
	(
		"Alaska",
		"AK",
		"Effective January 1, 2025, statewide gross remote sales meet or exceed $100,000 in the previous or current calendar year",
		100000,
		">=",
		0,
		"",
		PREV_OR_CURRENT,
		"2025-01-01",
	),
	("Arizona", "AZ", "$100,000 in 2021 and thereafter", 100000, ">", 0, "", NOT_STATED, "2021-01-01"),
	(
		"Arkansas",
		"AR",
		"Sales exceed $100,000 or 200 transactions during the current or preceding year",
		100000,
		">",
		200,
		"or",
		PREV_OR_CURRENT,
		"2019-07-01",
	),
	(
		"California",
		"CA",
		"The total combined sales exceed $500,000 during the preceding or current calendar year",
		500000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2019-04-01",
	),
	(
		"Colorado",
		"CO",
		"ore than $100,000 in current and past calendar year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2018-12-01",
	),
	(
		"Connecticut",
		"CT",
		"7/1/2019 Threshold change: $100,000 or more in gross receipts and 200 or more retail transactions",
		100000,
		">=",
		200,
		"and",
		NOT_STATED,
		"2019-07-01",
	),
	(
		"District of Columbia",
		"DC",
		"more than $100,000 of gross receipts from retail sales or more than 200 separate retail sales",
		100000,
		">",
		200,
		"or",
		PREV_OR_CURRENT,
		"2019-01-01",
	),
	(
		"Florida",
		"FL",
		"in excess of $100,000 in the previous calendar year",
		100000,
		">",
		0,
		"",
		PREVIOUS,
		"2021-07-01",
	),
	(
		"Georgia",
		"GA",
		"Effective 1/1/2020: Gross Revenue exceeding $100,000 or 200 or more separate retail sales in the previous or current calendar year",
		100000,
		">",
		200,
		"or",
		PREV_OR_CURRENT,
		"2020-01-01",
	),
	(
		"Hawaii",
		"HI",
		"$100,000 or more in gross income or 200 or more transactions",
		100000,
		">=",
		200,
		"or",
		NOT_STATED,
		"2018-07-01",
	),
	(
		"Idaho",
		"ID",
		"Sales that exceed $100,000 in the current or previous year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2019-06-01",
	),
	(
		"Illinois",
		"IL",
		"Effective 1/1/2026 $100,000 or more in cumulative gross receipts from Illinois sales of tangible personal property",
		100000,
		">=",
		0,
		"",
		NOT_STATED,
		"2026-01-01",
	),
	(
		"Indiana",
		"IN",
		"Effective 1/1/24 Gross revenue from sales exceeding $100,000 in the previous or current calendar year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2024-01-01",
	),
	(
		"Iowa",
		"IA",
		"Gross revenue from sales of $100,000 in previous or current calendar year",
		100000,
		">=",
		0,
		"",
		PREV_OR_CURRENT,
		"2019-01-01",
	),
	(
		"Kansas",
		"KS",
		"Cumulative gross receipts in excess of $100,000 in current or preceding calendar year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2021-07-01",
	),
	(
		"Kentucky",
		"KY",
		"Gross receipts of $100,000 or more or 200 or more sales based on previous or current calendar year sales",
		100000,
		">=",
		200,
		"or",
		PREV_OR_CURRENT,
		"2018-10-01",
	),
	(
		"Louisiana",
		"LA",
		"Deliver more than $100,000 of goods or services into the state",
		100000,
		">",
		0,
		"",
		NOT_STATED,
		"2020-07-01",
	),
	(
		"Maine",
		"ME",
		"exceeded $100,000 or at least 200 separate transactions during the current or previous calendar year",
		100000,
		">",
		200,
		"or",
		PREV_OR_CURRENT,
		"2018-07-01",
	),
	(
		"Maryland",
		"MD",
		"Gross revenue exceeds $100,000 or 200 or more separate transactions during the previous or current calendar year",
		100000,
		">",
		200,
		"or",
		PREV_OR_CURRENT,
		"2018-10-01",
	),
	(
		"Massachusetts",
		"MA",
		"Massachusetts sales exceeding $100,000 during current or previous calendar year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2019-10-01",
	),
	(
		"Michigan",
		"MI",
		"Taxable and non-taxable sales exceeding $100,000 or 200 or more separate transactions in the previous calendar year",
		100000,
		">",
		200,
		"or",
		PREVIOUS,
		"2018-10-01",
	),
	(
		"Minnesota",
		"MN",
		"October 1, 2019: Retail sales of more than $100,000 or 200 or more separate retail transactions in any 12 consecutive months",
		100000,
		">",
		200,
		"or",
		TWELVE,
		"2019-10-01",
	),
	(
		"Mississippi",
		"MS",
		"Sales exceed $250,000 for the prior 12 months",
		250000,
		">",
		0,
		"",
		TWELVE,
		"2018-09-01",
	),
	(
		"Missouri",
		"MO",
		"Gross receipts from taxable sales in the previous or current calendar year exceeding $100,000",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2023-01-01",
	),
	(
		"Nebraska",
		"NE",
		"Exceeds $100,000 in Nebraska retail sales or 200 or more separate transactions for delivery into NE in the prior or current calendar year",
		100000,
		">",
		200,
		"or",
		PREV_OR_CURRENT,
		"2019-01-01",
	),
	(
		"Nevada",
		"NV",
		"Gross revenue from retail sales greater than $100,000 or 200 or more retail sales in the prior or current year",
		100000,
		">",
		200,
		"or",
		PREV_OR_CURRENT,
		"2018-10-01",
	),
	(
		"New Jersey",
		"NJ",
		"Gross revenue exceeds $100,000 or 200 or more separate transactions in prior or current calendar year",
		100000,
		">",
		200,
		"or",
		PREV_OR_CURRENT,
		"2018-11-01",
	),
	(
		"New Mexico",
		"NM",
		"Have at least $100,000 of taxable gross receipts in the previous calendar year",
		100000,
		">=",
		0,
		"",
		PREVIOUS,
		"",
	),
	(
		"New York",
		"NY",
		"Gross receipts exceed $500,000 and made more than 100 sales during preceding four sales tax quarters",
		500000,
		">",
		101,
		"and",
		QUARTERS,
		"",
	),
	(
		"North Carolina",
		"NC",
		"Effective July 1, 2024, gross sales in excess of $100,000 in the previous or current calendar year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2024-07-01",
	),
	(
		"North Dakota",
		"ND",
		"Taxable sales of $100,000 in previous or current calendar year",
		100000,
		">=",
		0,
		"",
		PREV_OR_CURRENT,
		"2019-07-01",
	),
	(
		"Ohio",
		"OH",
		"Gross receipts greater than $100,000 or 200 or more transactions in the current or preceding calendar year",
		100000,
		">",
		200,
		"or",
		PREV_OR_CURRENT,
		"2019-08-01",
	),
	(
		"Oklahoma",
		"OK",
		"Effective January 1, 2023 : $100,000 or more in taxable sales of products during the previous or current calendar year",
		100000,
		">=",
		0,
		"",
		PREV_OR_CURRENT,
		"2023-01-01",
	),
	(
		"Pennsylvania",
		"PA",
		"More than $100,000 in gross sales in the previous twelve months",
		100000,
		">",
		0,
		"",
		TWELVE,
		"2019-07-01",
	),
	(
		"Rhode Island",
		"RI",
		"Gross revenues of $100,000 or more or 200 or more separate transactions in the previous calendar year",
		100000,
		">=",
		200,
		"or",
		PREVIOUS,
		"2019-07-01",
	),
	(
		"South Carolina",
		"SC",
		"Gross Revenue from sales exceeds $100,000 in South Carolina in the previous or current calendar year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2018-11-01",
	),
	(
		"South Dakota",
		"SD",
		"Effective 7/1/2023 Gross revenue from sales exceeding $100,000 in the previous or current calendar year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2023-07-01",
	),
	(
		"Tennessee",
		"TN",
		"Effective 10/1/2020 the retail sales threshold is reduced to $100,000 during the previous 12 months",
		100000,
		">",
		0,
		"",
		TWELVE,
		"2020-10-01",
	),
	(
		"Texas",
		"TX",
		"Total Texas revenue of $500,000 or more in the preceding twelve calendar months",
		500000,
		">=",
		0,
		"",
		TWELVE,
		"2019-10-01",
	),
	(
		"Utah",
		"UT",
		"Effective 7/1/2025 Gross revenue of more than $100,000 in the previous or current calendar year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2025-07-01",
	),
	(
		"Vermont",
		"VT",
		"Sales of at least $100,000 or 200 individual transactions during any preceding 12 month period",
		100000,
		">=",
		200,
		"or",
		TWELVE,
		"2018-07-01",
	),
	(
		"Virginia",
		"VA",
		"In the previous or current calendar year, either receives greater than $100,000 in gross revenue from retail sales, or engages in 200 or more separate retail sales transactions",
		100000,
		">",
		200,
		"or",
		PREV_OR_CURRENT,
		"2019-07-01",
	),
	(
		"Washington",
		"WA",
		"Effective January 1, 2020: Gross income of the business exceeding $100,000 in preceding or current year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2020-01-01",
	),
	(
		"West Virginia",
		"WV",
		"Sales equal to or exceeding $100,000 or makes West Virginia sales in 200 or more separate transactions for an immediately preceding calendar year or a current calendar year",
		100000,
		">=",
		200,
		"or",
		PREV_OR_CURRENT,
		"2019-01-01",
	),
	(
		"Wisconsin",
		"WI",
		"Gross sales exceed $100,000 in the previous or current calendar year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2018-10-01",
	),
	(
		"Wyoming",
		"WY",
		"Effective 7/1/2024, gross revenue from sales of TPP, admissions or services of more than $100,000 in prior or current year",
		100000,
		">",
		0,
		"",
		PREV_OR_CURRENT,
		"2024-07-01",
	),
]
NO_RULE = ("Delaware", "Montana", "New Hampshire", "Oregon", "Puerto Rico")


def state_rows() -> dict:
	text = read_text(SOURCE, NAME)
	rows = {}
	for row in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", text):
		cells = [
			re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cell))).strip()
			for cell in re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", row)
		]
		if len(cells) >= 3:
			rows[cells[0]] = {"date": cells[1], "threshold": re.sub(r"\s+([.,])", r"\1", cells[2])}
	return rows


# The sales tax quarters of a state whose rule counts "sales tax quarters" (the state's own page)
QUARTER_PAGES = [
	(
		"NY",
		"ny-nexus.htm",
		"The sales tax quarters are: March 1 through May 31, June 1 through August 31, September 1 through November 30, and December 1 through February 28/29.",
		3,
	),
]


def main():
	quarters = [
		{
			"state": code,
			"first_month": month,
			"source": f"{SOURCE} {name}: {require(html_text(read_text(SOURCE, name)), words, SOURCE)}",
		}
		for code, name, words, month in QUARTER_PAGES
	]
	rows = state_rows()
	out = []
	for state, code, words, amount, comparison, count, join, period, effective in RULES:
		row = rows.get(state)
		if not row or words not in row["threshold"]:
			raise SystemExit(f"{SOURCE}: the row of {state} no longer says: {words!r}")
		out.append(
			{
				"state": code,
				"state_name": state,
				"amount_threshold": amount,
				"amount_comparison": comparison,
				"count_threshold": count,
				"join": join,
				"period_rule": period,
				"effective_from": effective,
				"remote_seller_compliance_date": row["date"],
				"source": f"{SOURCE} {NAME} row {state}: {words}",
			}
		)
	for state in NO_RULE:
		if rows.get(state, {}).get("threshold"):
			raise SystemExit(f"{SOURCE}: {state} now has a threshold: {rows[state]['threshold']!r}")
	write(
		os.path.join("data", "economic_nexus_rules.json"),
		{**header(SOURCE), "tables": {"rules": out, "sales_tax_quarters": quarters}},
	)


if __name__ == "__main__":
	main()
