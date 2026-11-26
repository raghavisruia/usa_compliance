// Copyright (c) 2026, Frappe Technologies and contributors
// For license information, please see license.txt

frappe.ui.form.on("IRIS Submission", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1 || !frappe.user.has_role(["Tax Manager", "System Manager"]))
			return;
		frm.add_custom_button(__("Record IRS result"), () => {
			frappe.prompt(
				[
					{
						fieldname: "receipt_id",
						fieldtype: "Data",
						label: __("Receipt ID"),
						reqd: 1,
						default: frm.doc.receipt_id,
						description: __("The receipt ID that IRIS shows after the upload"),
					},
					{
						fieldname: "status",
						fieldtype: "Select",
						label: __("Result"),
						reqd: 1,
						options: ["Sent", "Accepted", "Partly accepted", "Rejected"],
						default: frm.doc.status,
						description: __(
							"For Partly accepted, first set Accepted or Rejected on each record row."
						),
					},
				],
				(values) =>
					frm.call("record_irs_result", values).then(() => {
						frappe.ui.toast({ message: __("IRS result recorded."), type: "success" });
						frm.reload_doc();
					}),
				__("Record IRS result"),
				__("Save")
			);
		});
	},
});
