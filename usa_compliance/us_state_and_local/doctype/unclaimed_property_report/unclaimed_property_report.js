// SL-01: fill the property, print the due-diligence letters, download the NAUPA II file
frappe.ui.form.on("Unclaimed Property Report", {
	// UX-05: the submit of a remittance report posts one entry for each item
	before_submit(frm) {
		if (frm.doc.report_type !== "Remittance") return;
		return new Promise((resolve) => {
			frappe.confirm(
				__(
					"Submit moves {0} items, {1} in all, to the unclaimed property liability: one Bank Entry for each check and one Journal Entry for each customer credit, dated {2}.",
					[
						(frm.doc.items || []).length,
						format_currency(frm.doc.total),
						frappe.datetime.str_to_user(frm.doc.as_of_date),
					]
				),
				resolve,
				() => {
					frappe.validated = false;
					resolve();
				}
			);
		});
	},
	refresh(frm) {
		if (frm.doc.docstatus === 0 && !frm.is_new()) {
			frm.add_custom_button(__("Get property"), () =>
				frm.call("get_items").then(() => frm.refresh_fields())
			);
		}
		if (!frm.is_new() && (frm.doc.items || []).length) {
			frm.add_custom_button(__("Due-diligence letters"), () => {
				// Open the window in the click, so the browser does not block it
				const w = window.open("", "_blank");
				if (!w) {
					frappe.msgprint(__("Allow pop-ups for this site to print the letters."));
					return;
				}
				frappe
					.call({
						method: "usa_compliance.us_state_and_local.doctype.unclaimed_property_report.unclaimed_property_report.get_due_diligence_letters",
						type: "GET",
						args: { report: frm.doc.name },
					})
					.then((r) => {
						w.document.write(r.message);
						w.document.close();
					})
					.catch(() => w.close());
			});
		}
		if (frm.doc.due_on && frm.doc.docstatus < 2) {
			frm.dashboard.set_headline(
				__("The report of {0} is due on {1}.", [
					frm.doc.state,
					frappe.datetime.str_to_user(frm.doc.due_on),
				])
			);
		}
	},
});
