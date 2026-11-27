"""The sales tax provider interface (ST-09).

A provider gives rates and keeps the transactions of a company: quote, commit, void, refund,
address check and exemption. The app calls the provider of the company through this interface
only. An app registers a provider with the hook `us_sales_tax_providers` ({name: dotted path of
a class}); the company picks it in its field US Sales Tax Provider. The default is the manual
provider: a rate that the user enters, and no remote calls.

The TaxJar app (a separate app, D5) implements the interface: `TaxJarProvider` reads the data of
the TaxJar app when it is installed (nexus, exemption type and exempt regions) and leaves the
remote calls to that app. Its live tests wait for owner step X10 (a TaxJar sandbox account).
"""

import frappe
from frappe import _
from frappe.utils import flt


class SalesTaxProvider:
	"""The interface. Each method gets plain values and returns plain values."""

	name = ""

	def quote(self, company: str, lines: list[dict], ship_to: dict, rate: float | None = None) -> dict:
		"""{"rate": percent, "amount": tax, "jurisdictions": [...]} for the lines. A given rate is
		used as it is (use tax that the user assesses)."""
		raise NotImplementedError

	def commit(self, invoice: str) -> None:
		"""Record the invoice with the provider (for its returns)."""

	def void(self, invoice: str) -> None:
		"""Take back a committed invoice."""

	def refund(self, credit_note: str) -> None:
		"""Record a return or credit note."""

	def address_check(self, address: dict) -> dict:
		"""{"valid": bool, "address": a corrected address or None}."""
		return {"valid": True, "address": None}

	def exemption(self, customer: str, states: list[str], certificate: str | None) -> None:
		"""Tell the provider that the customer is exempt in the states."""

	def nexus_states(self, company: str) -> list[str]:
		"""The states where the provider says the company has nexus."""
		return []


class ManualProvider(SalesTaxProvider):
	"""No remote service: the rate is the one the user gives."""

	name = "Manual"

	def quote(self, company, lines, ship_to, rate=None):
		if rate is None:
			frappe.throw(
				_("Enter the use tax rate: no sales tax provider gives one."), title=_("Rate Needed")
			)
		amount = sum(flt(line.get("amount")) for line in lines) * flt(rate) / 100
		return {"rate": flt(rate), "amount": flt(amount, 2), "jurisdictions": []}


class TaxJarProvider(SalesTaxProvider):
	"""The TaxJar app: its data in this site; the remote calls stay in that app."""

	name = "TaxJar"

	@staticmethod
	def installed() -> bool:
		return "taxjar_integration" in frappe.get_installed_apps()

	def nexus_states(self, company):
		if not self.installed():
			return []
		return sorted(
			{
				row.region_code
				for row in frappe.get_all(
					"TaxJar Nexus",
					filters={"company": company, "country_code": "US"},
					fields=["region_code"],
				)
				if row.region_code
			}
		)

	def exemption_data(self, customer: str) -> dict:
		"""The exemption that the TaxJar app keeps on the customer: its type and exempt regions."""
		if not self.installed() or not frappe.db.has_column("Customer", "taxjar_exemption_type"):
			return {}
		exemption_type = frappe.db.get_value("Customer", customer, "taxjar_exemption_type")
		regions = frappe.get_all(
			"TaxJar Customer Exempt Region",
			filters={"parenttype": "Customer", "parent": customer, "country": "US"},
			pluck="state",
		)
		return {"exemption_type": exemption_type, "states": sorted({r for r in regions if r})}

	def quote(self, company, lines, ship_to, rate=None):
		if rate is not None:
			return ManualProvider().quote(company, lines, ship_to, rate)
		frappe.throw(
			_("Enter the use tax rate: the TaxJar app gives rates for sales, not for purchases."),
			title=_("Rate Needed"),
		)


CORE_PROVIDERS = {"Manual": ManualProvider, "TaxJar": TaxJarProvider}


def providers() -> dict:
	found = dict(CORE_PROVIDERS)
	for name, paths in (frappe.get_hooks("us_sales_tax_providers") or {}).items():
		path = paths[-1] if isinstance(paths, list | tuple) else paths
		found[name] = frappe.get_attr(path)
	return found


def provider_of(company: str | None) -> SalesTaxProvider:
	name = frappe.db.get_value("Company", company, "us_sales_tax_provider") if company else None
	if not name:
		name = "TaxJar" if TaxJarProvider.installed() else "Manual"
	return providers().get(name, ManualProvider)()


def notify_exemption(certificate) -> None:
	"""A certificate that is valid now goes to the provider of its company."""
	if certificate.status == "Expired":
		return
	provider_of(certificate.company).exemption(
		certificate.customer, [row.state for row in certificate.states], certificate.name
	)
