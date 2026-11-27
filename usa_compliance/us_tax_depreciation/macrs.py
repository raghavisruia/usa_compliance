"""MACRS tax depreciation (FA-01 to FA-06, FA-11, FA-12).

The tax depreciation of an asset is figured when a report or a worksheet asks for it, from the asset
fields and the data of the IRS sources; it never posts to the General Ledger (DEC-164):

- GDS rates from the Pub 946 Appendix A tables (data/macrs_tables.json): half-year and mid-quarter
  conventions for 3- to 20-year property (Tables A-1 to A-5), mid-month for residential rental
  (27.5 years, Table A-6) and nonresidential real property (39 years, Table A-7a), with the rate of
  each year and month as the tables print them.
- ADS: straight line over the ADS recovery period of the asset (Tables A-8 to A-13 list it), with
  the half-year or mid-quarter convention, or mid-month for real property.
- Mid-quarter convention for all personal property of a tax year when more than 40 percent of the
  depreciable bases (basis less section 179; real property and property disposed of in the same
  year left out) were placed in service in the last 3 months of the tax year (Pub 946).
- Section 179 as the assets elect it, cut to the dollar limitation of the year (US Tax Year Values
  section_179_limit, section_179_phase_out) in proportion; the part cut stays in the basis.
- Bonus (special) depreciation by the acquisition date (data/bonus_depreciation.json, Notice
  2026-11), unless the asset elects out, uses ADS, or the tax book allows no bonus (a state book).
- The business use percent, and the section 280F limits of a passenger vehicle.
- Disposal: no depreciation and no special allowance in the year placed in service; in a later year,
  half of the year (half-year), the quarter (mid-quarter), the month (mid-month), except in the last
  recovery year (its rate holds the convention already); nothing after it.

A tax year is the fiscal year of the company that starts in that calendar year.
"""

import math

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate
from frappe.utils.caching import request_cache

from usa_compliance.sources import load_data

HALF_YEAR, MID_QUARTER, MID_MONTH = "Half-year", "Mid-quarter", "Mid-month"
GDS, ADS = "GDS", "ADS"
REAL_PROPERTY = {"27.5-year residential rental": 27.5, "39-year nonresidential real": 39}
PERSONAL_PROPERTY = {f"{n}-year": n for n in (3, 5, 7, 10, 15, 20)}
CLASSES = {**PERSONAL_PROPERTY, **REAL_PROPERTY}
# The ADS recovery period of real property when the asset gives none (Pub 946, Table A-13 and
# chapter 4: residential rental property placed in service after 2017, 30 years; nonresidential
# real property, 40 years)
ADS_REAL_PROPERTY = {"27.5-year residential rental": 30, "39-year nonresidential real": 40}
ADS_RESIDENTIAL_BEFORE_2018 = 40
# The part of the full year's depreciation in the year of disposal (Pub 946, chapter 4)
DISPOSAL_QUARTER = {1: 0.125, 2: 0.375, 3: 0.625, 4: 0.875}


def class_options() -> str:
	return "\n" + "\n".join(CLASSES)


@request_cache
def tables() -> dict:
	return load_data("macrs_tables")["tables"]


@request_cache
def bonus_rules() -> dict:
	return load_data("bonus_depreciation")["tables"]["rules"][0]


def tax_year_of(company: str, date) -> tuple:
	"""(tax year, its first day, its last day) of the fiscal year of the company that holds the date."""
	from erpnext.accounts.utils import get_fiscal_year

	year = get_fiscal_year(date, company=company, raise_on_missing=False)
	if year:
		return getdate(year[1]).year, getdate(year[1]), getdate(year[2])
	date = getdate(date)
	return date.year, getdate(f"{date.year}-01-01"), getdate(f"{date.year}-12-31")


def tax_year_bounds(company: str, tax_year: int) -> tuple:
	"""(first day, last day) of the fiscal year of the company that starts in the tax year."""
	from usa_compliance.us_income_tax.tax_lines import period_of_year

	return period_of_year(company, int(tax_year))


def month_of(date, start) -> int:
	date, start = getdate(date), getdate(start)
	return (date.year - start.year) * 12 + date.month - start.month + 1


def quarter_of(date, start) -> int:
	"""The quarter of the tax year (1 to 4) that holds the date."""
	return min((month_of(date, start) - 1) // 3 + 1, 4)


def percentage_rates(recovery: int, convention: str, quarter: int | None) -> list[float]:
	for row in tables()["percentage_tables"]:
		if (
			row["recovery_period"] == recovery
			and row["convention"] == convention
			and row["quarter"] == quarter
		):
			return [flt(r) / 100 for r in row["rates"]]
	frappe.throw(
		_("No MACRS table for {0}-year property, {1}.").format(recovery, convention), title=_("MACRS")
	)


def real_property_rates(years: float, month: int) -> list[float]:
	row = next(r for r in tables()["real_property"] if flt(r["recovery_period"]) == flt(years))
	return [flt(r) / 100 for r in row["rates_by_month"][str(month)]]


def straight_line_rates(
	years: float, convention: str, quarter: int | None = None, month: int | None = None
) -> list[float]:
	"""ADS: straight line over the recovery period; the convention gives the part of the first year,
	and the last year takes the rest."""
	annual = 1 / flt(years)
	if convention == MID_MONTH:
		first = (12 - month + 0.5) / 12 * annual
	elif convention == MID_QUARTER:
		first = (4 - quarter + 0.5) / 4 * annual
	else:
		first = 0.5 * annual
	rates, left = [first], 1 - first
	while left > annual + 1e-12:
		rates.append(annual)
		left -= annual
	rates.append(left)
	return [r for r in rates if r > 1e-12]


def bonus_percent(acquired_on, placed_in_service) -> float | None:
	"""The bonus percent of the dates, or None when no stored source covers them (property acquired
	before September 28, 2017)."""
	rules = bonus_rules()
	acquired = getdate(acquired_on)
	if acquired > getdate(rules["acquired_after"]):
		return flt(rules["percent_after"])
	if acquired < getdate(rules["phase_down_acquired_from"]):
		return None
	year = getdate(placed_in_service).year
	phase = {r["placed_in_service_year"]: r["percent"] for r in rules["phase_down"]}
	if year <= min(phase):
		return flt(phase[min(phase)])
	return flt(phase.get(year, 0))


ELECT_40 = "Elect 40%"


def skip_note(asset, kind, system, placed, bonus_rate: float, value) -> str | None:
	"""The reason an asset is left out of the reports (it would give a wrong amount), else None. The
	note keeps one asset from stopping the reports of the company."""
	if system == ADS and kind in PERSONAL_PROPERTY and not flt(asset.get("us_ads_recovery_period")):
		return _("Asset {0} uses ADS with no ADS recovery period: it is left out.").format(asset.name)
	if asset.get("us_passenger_vehicle") and kind in PERSONAL_PROPERTY:
		key = f"280f_limit:{'bonus' if bonus_rate else 'no_bonus'}:1"
		if value(key, placed.year) is None:
			return _(
				"Asset {0} is a passenger vehicle placed in service in {1}, and no section 280F limit is stored for that year: it is left out. Add the US Tax Year Values of {1}."
			).format(asset.name, placed.year)
	return None


def elect_40_percent(asset, acquired, placed, percent: float) -> tuple:
	"""Notice 2026-11: for property acquired after January 19, 2025 and placed in service in the
	first tax year that ends after that date, the taxpayer may elect 40 percent in place of 100
	percent. (percent, note): the note when the election does not apply to the asset."""
	rules = bonus_rules()
	after = getdate(rules["acquired_after"])
	_year, start, end = tax_year_of(asset.company, placed)
	if acquired > after and start <= add_days(after, 1) <= end:
		return flt(rules["election_percent"]), None
	return percent, _(
		"The 40 percent election of {0} does not apply (only property acquired after January 19, 2025 and placed in service in the first tax year that ends after that date): the bonus is figured without it."
	).format(asset.name)


def year_value(key: str, tax_year: int):
	"""The US Tax Year Value of exactly that tax year, else None (no fall back to another year)."""
	value = frappe.db.get_value(
		"US Tax Year Value",
		{"key": key, "tax_year": int(tax_year), "jurisdiction": ["is", "not set"]},
		"value",
	)
	return flt(value) if value is not None else None


def business_use(asset) -> float:
	value = asset.get("us_business_use")
	return (100 if value is None else flt(value)) / 100


def asset_facts(asset, book_allows_bonus: bool = True, value=year_value) -> dict:
	"""The tax facts of an asset that do not depend on the other assets of the year. `value` gives a
	US Tax Year Value (the Engine keeps the values it read)."""
	kind = asset.get("us_macrs_class")
	system = ADS if asset.get("us_depreciation_system") == ADS else GDS
	placed = getdate(asset.available_for_use_date or asset.purchase_date)
	acquired = getdate(asset.get("us_acquisition_date") or asset.purchase_date or placed)
	use = business_use(asset)
	basis = flt(flt(asset.get("net_purchase_amount") or asset.get("gross_purchase_amount")) * use, 2)
	section_179 = 0.0 if kind in REAL_PROPERTY else min(flt(asset.get("us_section_179")), basis)
	bonus_rate, bonus_note, election_note = 0.0, None, None
	if (
		kind in PERSONAL_PROPERTY
		and system == GDS
		and book_allows_bonus
		and asset.get("us_bonus_option") != "Elect out"
	):
		percent = bonus_percent(acquired, placed)
		if percent is None:
			bonus_note = _(
				"No stored source gives the bonus of property acquired on {0}: none is figured."
			).format(acquired)
		else:
			if asset.get("us_bonus_option") == ELECT_40:
				percent, election_note = elect_40_percent(asset, acquired, placed, percent)
				bonus_note = election_note
			bonus_rate = percent / 100
	if section_179 and asset.get("us_passenger_vehicle"):
		# Section 280F: the section 179 of a passenger vehicle is part of its year-1 limit, so an
		# election above the limit gives nothing; the rest of the limit is not used by it
		cap = value(f"280f_limit:{'bonus' if bonus_rate else 'no_bonus'}:1", placed.year)
		if cap is not None:
			section_179 = min(section_179, flt(cap * use, 2))
	return {
		"bonus_election_note": bool(election_note),
		"asset": asset.name,
		"kind": kind,
		"system": system,
		"ads_years": flt(asset.get("us_ads_recovery_period")),
		"placed_in_service": placed,
		"acquired_on": acquired,
		"business_use": use,
		"basis": basis,
		"elected_179": flt(section_179, 2),
		"bonus_rate": bonus_rate,
		"bonus_note": bonus_note,
		"bonus_option": asset.get("us_bonus_option") or "Default",
		"skip_note": skip_note(asset, kind, system, placed, bonus_rate, value),
		"passenger_vehicle": bool(asset.get("us_passenger_vehicle")),
		"disposal_date": getdate(asset.disposal_date) if asset.get("disposal_date") else None,
	}


class Engine:
	"""The tax depreciation of the assets of a company in one tax book. The 40 percent test and the
	section 179 limitation of each tax year are figured once for all the assets."""

	def __init__(self, company: str, finance_book: str | None = None, assets: list | None = None):
		self.company = company
		self.finance_book = finance_book
		self.allows_bonus = book_allows_bonus(finance_book)
		self.assets = list(assets if assets is not None else company_assets(company))
		self.values = {}
		self.facts = {a.name: asset_facts(a, self.allows_bonus, self.value) for a in self.assets}
		self.years = {}

	def value(self, key: str, tax_year: int):
		"""A US Tax Year Value, read once for the engine."""
		if (key, tax_year) not in self.values:
			self.values[(key, tax_year)] = year_value(key, tax_year)
		return self.values[(key, tax_year)]

	def add(self, asset):
		"""An asset that is not in the list yet (a draft being saved): it counts in its own year."""
		if asset.name not in self.facts:
			self.assets.append(asset)
			self.facts[asset.name] = asset_facts(asset, self.allows_bonus, self.value)
			self.years = {}

	def year(self, tax_year: int) -> dict:
		if tax_year not in self.years:
			start, end = tax_year_bounds(self.company, tax_year)
			# A left-out asset (skip note) stays in the cost and the 40 percent test, because its basis
			# is known; only its own schedule and its election are left out
			placed = [f for f in self.facts.values() if start <= f["placed_in_service"] <= end]
			cost = elected = 0.0
			for f in placed:
				if f["kind"] not in PERSONAL_PROPERTY:
					continue
				cost += f["basis"]
				# Property disposed of in its first tax year gets no deduction in that year (Pub 946:
				# no MACRS; no stored source gives section 179 for it), so its election does not count
				if counts_election(f, end):
					elected += f["elected_179"]
			limit = self.value("section_179_limit", tax_year)
			phase_out = self.value("section_179_phase_out", tax_year)
			allowed = None
			if limit is not None and phase_out is not None:
				allowed = flt(max(limit - max(cost - phase_out, 0), 0), 2)
			ratio = min(allowed / elected, 1.0) if allowed is not None and elected else 1.0
			# The 40 percent test: the depreciable bases (less the section 179 deduction allowed) of
			# the personal property of the year that is not disposed of in the year
			total = late = 0.0
			for f in placed:
				if f["kind"] not in PERSONAL_PROPERTY or (f["disposal_date"] and f["disposal_date"] <= end):
					continue
				base = f["basis"] - (f["elected_179"] * ratio if counts_election(f, end) else 0.0)
				total += base
				if quarter_of(f["placed_in_service"], start) == 4:
					late += base
			share = late / total if total else 0.0
			self.years[tax_year] = {
				"start": start,
				"end": end,
				"mid_quarter": share > 0.4,
				"last_quarter_share": share,
				"cost": flt(cost, 2),
				"elected": flt(elected, 2),
				"limit": limit,
				"phase_out": phase_out,
				"allowed": allowed,
				"ratio_179": ratio,
			}
		return self.years[tax_year]

	def schedule(self, asset) -> list:
		"""The tax depreciation of the asset by tax year: [{tax_year, recovery_year, convention, rate,
		section_179, bonus, macrs, total, limited_by_280f}]."""
		self.add(asset)
		f = self.facts[asset.name]
		kind = f["kind"]
		if kind not in CLASSES or f["skip_note"]:
			return []
		first_year, start, _end = tax_year_of(self.company, f["placed_in_service"])
		year = self.year(first_year)
		disposal = f["disposal_date"]
		if disposal and tax_year_of(self.company, disposal)[0] == first_year:
			# Placed in service and disposed of in the same tax year: no depreciation (Pub 946)
			return []
		section_179 = flt(f["elected_179"] * year["ratio_179"], 2)
		bonus = flt((f["basis"] - section_179) * f["bonus_rate"], 2)
		depreciable = flt(f["basis"] - section_179 - bonus, 2)
		convention, rates = self.rates(f, kind, year, start)
		rows = []
		for n, rate in enumerate(rates):
			tax_year = first_year + n
			macrs = flt(depreciable * rate, 2)
			extra_179, extra_bonus = (section_179, bonus) if n == 0 else (0.0, 0.0)
			if disposal:
				disposal_year, d_start, _d_end = tax_year_of(self.company, disposal)
				if tax_year > disposal_year:
					break
				if tax_year == disposal_year and n < len(rates) - 1:
					macrs = flt(macrs * disposal_part(convention, disposal, d_start), 2)
			rows.append(
				{
					"tax_year": tax_year,
					"recovery_year": n + 1,
					"system": f["system"],
					"convention": convention,
					"rate": rate,
					"section_179": extra_179,
					"bonus": extra_bonus,
					"macrs": macrs,
					"total": flt(macrs + extra_179 + extra_bonus, 2),
					"limited_by_280f": False,
				}
			)
			if disposal and tax_year == tax_year_of(self.company, disposal)[0]:
				break
		if f["passenger_vehicle"]:
			apply_280f(rows, f, self.value)
		return rows

	def rates(self, f, kind, year, start) -> tuple:
		month = month_of(f["placed_in_service"], start)
		if kind in REAL_PROPERTY:
			if f["system"] == ADS:
				return MID_MONTH, straight_line_rates(ads_period(f), MID_MONTH, month=month)
			return MID_MONTH, real_property_rates(REAL_PROPERTY[kind], month)
		convention = MID_QUARTER if year["mid_quarter"] else HALF_YEAR
		quarter = quarter_of(f["placed_in_service"], start) if year["mid_quarter"] else None
		if f["system"] == ADS:
			return convention, straight_line_rates(f["ads_years"], convention, quarter=quarter)
		return convention, percentage_rates(PERSONAL_PROPERTY[kind], convention, quarter)

	def year_amounts(self, tax_year: int) -> list:
		out = []
		for asset in self.assets:
			for row in self.schedule(asset):
				if row["tax_year"] == int(tax_year):
					out.append(
						{
							**row,
							"asset": asset.name,
							"asset_name": asset.get("asset_name"),
							"kind": asset.get("us_macrs_class"),
							"passenger_vehicle": bool(asset.get("us_passenger_vehicle")),
							"ads_period": ads_period(self.facts[asset.name])
							if row["system"] == ADS
							else None,
						}
					)
		return out


def ads_period(f: dict) -> float:
	"""The ADS recovery period of an asset: the one entered, else that of its real property class."""
	if f["ads_years"]:
		return f["ads_years"]
	if f["kind"] == "27.5-year residential rental" and f["placed_in_service"].year < 2018:
		return ADS_RESIDENTIAL_BEFORE_2018
	return ADS_REAL_PROPERTY.get(f["kind"], 0)


def disposal_part(convention: str, disposal, start) -> float:
	if convention == HALF_YEAR:
		return 0.5
	if convention == MID_QUARTER:
		return DISPOSAL_QUARTER[quarter_of(disposal, start)]
	return (month_of(disposal, start) - 0.5) / 12


def apply_280f(rows: list, facts: dict, value=year_value):
	"""Section 280F: the depreciation of a passenger vehicle of each year (section 179, special
	allowance and MACRS together) is not more than the limit of its recovery year (the table with
	bonus when a special allowance applies), times the business use; the limit is used by section
	179 first, then the special allowance, then MACRS."""
	# Table 1 (bonus) when the special allowance applies to the vehicle, also when section 179
	# takes its full basis (Rev. Proc. 2026-15 section 4.01); the same test as asset_facts
	kind = "bonus" if facts["bonus_rate"] else "no_bonus"
	service_year = getdate(facts["placed_in_service"]).year
	for row in rows:
		key = {1: "1", 2: "2", 3: "3"}.get(row["recovery_year"], "later")
		# The limits are those of the calendar year the vehicle was placed in service
		limit = value(f"280f_limit:{kind}:{key}", service_year)
		if limit is None:
			row["note_280f"] = _(
				"No section 280F limit is stored for vehicles placed in service in {0}."
			).format(service_year)
			continue
		cap = flt(limit * facts["business_use"], 2)
		if row["total"] <= cap:
			continue
		row["section_179"] = flt(min(row["section_179"], cap), 2)
		row["bonus"] = flt(min(row["bonus"], cap - row["section_179"]), 2)
		row["macrs"] = flt(cap - row["section_179"] - row["bonus"], 2)
		row["total"], row["limited_by_280f"] = cap, True


def company_assets(
	company: str, finance_book: str | None = None, placed_between: tuple | None = None
) -> list:
	fields = [
		"name",
		"asset_name",
		"company",
		"purchase_date",
		"available_for_use_date",
		"net_purchase_amount",
		"disposal_date",
		"status",
		"us_macrs_class",
		"us_depreciation_system",
		"us_ads_recovery_period",
		"us_acquisition_date",
		"us_section_179",
		"us_bonus_option",
		"us_business_use",
		"us_passenger_vehicle",
	]
	filters = {"company": company, "docstatus": 1, "us_macrs_class": ["is", "set"]}
	if placed_between:
		filters["available_for_use_date"] = ["between", list(placed_between)]
	return frappe.get_all(
		"Asset",
		filters=filters,
		fields=fields,
		order_by="available_for_use_date, name",
	)


def engine_notes(engine, tax_year: int, names: set | None = None) -> list:
	"""The notes of the assets of the tax year that the engine could not figure in full: those with
	a row in the year and those left out that were placed in service in it. `names`: only these
	assets (the ones the user may read). The bonus notes are one line with a count."""
	start, end = tax_year_bounds(engine.company, int(tax_year))
	in_year = {row["asset"] for row in engine.year_amounts(int(tax_year))}
	no_bonus, notes, options = 0, [], set()
	for name, f in engine.facts.items():
		placed_in_year = start <= f["placed_in_service"] <= end
		if (
			f["bonus_rate"]
			and placed_in_year
			and f["acquired_on"] > getdate(bonus_rules()["acquired_after"])
			and not f.get("bonus_election_note")
		):
			# The choice of an asset for which the election can apply
			options.add(f["bonus_option"])
		if names is not None and name not in names:
			continue
		if f.get("skip_note") and in_recovery(f, start, end, engine.company):
			notes.append(f["skip_note"])
		elif f.get("bonus_election_note") and placed_in_year:
			notes.append(f["bonus_note"])
		elif f.get("bonus_note") and not f.get("bonus_election_note") and name in in_year:
			no_bonus += 1
	if ELECT_40 in options and len(options) > 1:
		notes.append(
			_(
				"The 40 percent election is made for all qualified property of the tax year: set the same Bonus Depreciation on each asset of the year. The 60 percent rate of longer production property is not figured."
			)
		)
	if no_bonus:
		notes.append(
			_(
				"{0} assets were acquired before September 28, 2017: no stored source gives their bonus, so none is figured."
			).format(no_bonus)
		)
	return sorted(notes)


def in_recovery(f: dict, start, end, company: str) -> bool:
	"""The tax year (start to end) is in the recovery period of the asset (its class period, or the
	ADS period, plus the last part year), counted in tax years of the company."""
	if f["placed_in_service"] > end:
		return False
	if f["disposal_date"] and f["disposal_date"] < start:
		return False
	first = tax_year_of(company, f["placed_in_service"])[0]
	years = math.ceil(max(f["ads_years"], CLASSES.get(f["kind"], 0))) + 1
	return tax_year_of(company, start)[0] < first + years


def counts_election(f: dict, end) -> bool:
	"""The section 179 election of the asset counts in its year: not disposed of in the year, and
	not a left-out vehicle (its section 179 under the 280F limit is not known)."""
	if f["disposal_date"] and f["disposal_date"] <= end:
		return False
	return not (f["skip_note"] and f["passenger_vehicle"])


def readable_names(company: str) -> set:
	"""The assets of the company that the user may read (User Permissions on Asset)."""
	return set(
		frappe.get_list(
			"Asset", filters={"company": company, "docstatus": 1}, pluck="name", limit_page_length=0
		)
	)


def readable(rows: list, company: str, names: set | None = None) -> list:
	"""The rows of the assets that the user may read."""
	names = readable_names(company) if names is None else names
	return [row for row in rows if row["asset"] in names]


def book_allows_bonus(finance_book: str | None) -> bool:
	return not (finance_book and frappe.get_cached_value("Finance Book", finance_book, "us_no_bonus"))


def schedule(company: str, asset, finance_book: str | None = None, assets: list | None = None) -> list:
	return Engine(company, finance_book, assets).schedule(asset)


def year_amounts(
	company: str, tax_year: int, finance_book: str | None = None, assets: list | None = None
) -> list:
	"""The tax depreciation of each asset of the company in the tax year (for the reports)."""
	return Engine(company, finance_book, assets).year_amounts(int(tax_year))


def mid_quarter_applies(company: str, tax_year: int, assets: list) -> tuple:
	"""(applies, share of the last quarter): the 40 percent test of the tax year."""
	year = Engine(company, None, assets).year(int(tax_year))
	return year["mid_quarter"], year["last_quarter_share"]


def section_179_check(company: str, tax_year: int, assets: list | None = None) -> dict:
	"""FA-05: the section 179 elected for the property of the tax year against the dollar limitation."""
	year = Engine(company, None, assets).year(int(tax_year))
	return {
		"tax_year": int(tax_year),
		"cost": year["cost"],
		"elected": year["elected"],
		"limit": year["limit"],
		"phase_out": year["phase_out"],
		"allowed": year["allowed"],
		"over": year["allowed"] is not None and year["elected"] > year["allowed"],
	}


@frappe.whitelist(methods=["GET"])
def get_asset_tax_summary(asset: str) -> dict:
	"""The tax depreciation of an asset as figured now. The Asset form shows it. Nothing is stored,
	so it follows the other assets of its tax year (mid-quarter test, section 179 limit)."""
	from usa_compliance.scope import applies

	doc = frappe.get_doc("Asset", asset)
	doc.check_permission("read")
	if not doc.get("us_macrs_class") or not applies(doc.company, "tax_depreciation"):
		return {}
	facts = asset_facts(doc)
	if facts["skip_note"]:
		return {"note": facts["skip_note"]}
	# The convention and the section 179 share come from the assets of the first tax year only
	_year, start, end = tax_year_of(doc.company, doc.available_for_use_date or doc.purchase_date)
	rows = Engine(doc.company, assets=company_assets(doc.company, placed_between=(start, end))).schedule(doc)
	if not rows:
		return {}
	return {
		"convention": rows[0]["convention"],
		"system": rows[0]["system"],
		"first_year": rows[0]["tax_year"],
		"first_year_total": rows[0]["total"],
		"years": len(rows),
	}


def book_depreciation(company: str, from_date, to_date, exclude: set | None = None) -> float:
	"""The book depreciation of the period of the assets with a MACRS class: the posted rows of the
	submitted schedules of the company's default book (or no book)."""
	from frappe.query_builder.functions import Sum

	ads, ds, asset = (
		frappe.qb.DocType("Asset Depreciation Schedule"),
		frappe.qb.DocType("Depreciation Schedule"),
		frappe.qb.DocType("Asset"),
	)
	book = frappe.get_cached_value("Company", company, "default_finance_book")
	query = (
		frappe.qb.from_(ds)
		.join(ads)
		.on(ads.name == ds.parent)
		.join(asset)
		.on(asset.name == ads.asset)
		.select(Sum(ds.depreciation_amount))
		.where(asset.company == company)
		.where(asset.us_macrs_class.isnotnull() & (asset.us_macrs_class != ""))
		.where(ads.docstatus == 1)
		.where(ds.journal_entry.isnotnull())
		.where(ds.schedule_date.between(from_date, to_date))
	)
	if book:
		query = query.where((ads.finance_book == book) | ads.finance_book.isnull() | (ads.finance_book == ""))
	else:
		query = query.where(ads.finance_book.isnull() | (ads.finance_book == ""))
	if exclude:
		query = query.where(asset.name.notin(list(exclude)))
	rows = query.run()
	return flt(rows[0][0]) if rows else 0.0


def depreciation_difference(company: str, tax_year: int, from_date, to_date) -> float:
	"""FA-10: book depreciation less tax depreciation of the year (positive: Schedule M-1 line 5a;
	negative: line 8a), for the assets with a MACRS class."""
	return depreciation_difference_and_notes(company, tax_year, from_date, to_date)[0]


def depreciation_difference_and_notes(company: str, tax_year: int, from_date, to_date) -> tuple:
	"""(difference, notes). An asset left out of the tax figures (skip note) in a year of its
	recovery period is left out of the book side too, and a note names it (only an asset the user
	may read; the others are counted)."""
	engine = Engine(company)
	tax = sum(row["total"] for row in engine.year_amounts(int(tax_year)))
	start, end = tax_year_bounds(company, int(tax_year))
	skipped = {
		name: f for name, f in engine.facts.items() if f["skip_note"] and in_recovery(f, start, end, company)
	}
	names = readable_names(company)
	notes = sorted(f["skip_note"] for name, f in skipped.items() if name in names)
	hidden = len(skipped) - len(notes)
	if hidden:
		notes.append(_("{0} more assets that you cannot read are left out.").format(hidden))
	difference = flt(book_depreciation(company, from_date, to_date, set(skipped)) - tax, 2)
	return difference, notes
