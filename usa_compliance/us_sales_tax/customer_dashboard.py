"""ST-01: the Customer form shows the exemption certificates of the customer."""

from frappe import _


def get_dashboard(data):
	data.setdefault("non_standard_fieldnames", {})["Exemption Certificate"] = "customer"
	data.setdefault("transactions", []).append({"label": _("Sales Tax"), "items": ["Exemption Certificate"]})
	return data
