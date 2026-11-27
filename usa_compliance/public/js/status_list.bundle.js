// UX-06: the list view of each app DocType with a status shows the pill of the one lookup of the app
// (usa_compliance/status.py, given by the boot). The status comes before the docstatus, so a
// submitted IRIS Submission shows "Accepted" or "Rejected", not "Submitted".
frappe.provide("usa_compliance");

window.usa_compliance.status_indicator = function (doc) {
	const lookup = (frappe.boot.usa_compliance || {}).status || {};
	// A cancelled document is Cancelled, whatever its status field says
	if (doc.docstatus === 2) return [__("Cancelled"), lookup.Cancelled || "gray", "docstatus,=,2"];
	const word = doc.status || { 0: "Draft", 1: "Submitted", 2: "Cancelled" }[doc.docstatus || 0];
	if (!word) return null;
	const filter = doc.status ? `status,=,${doc.status}` : `docstatus,=,${doc.docstatus || 0}`;
	return [__(word), lookup[word] || "gray", filter];
};

for (const doctype of (frappe.boot.usa_compliance || {}).status_doctypes || []) {
	// A DocType with its own list settings (Exemption Certificate) keeps them; it uses the same lookup
	const settings = (frappe.listview_settings[doctype] = frappe.listview_settings[doctype] || {});
	settings.add_fields = [...new Set([...(settings.add_fields || []), "status", "docstatus"])];
	settings.get_indicator = settings.get_indicator || window.usa_compliance.status_indicator;
	settings.has_indicator_for_draft = true;
	settings.has_indicator_for_cancelled = true;
}
