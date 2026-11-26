// CHK-13: a check outstanding more than six months is stale (UCC 4-404): reissue it to the same
// payment, or void it (core C3). Unclaimed property is part of P10.
frappe.ui.form.on("Cheque", {
	refresh(frm) {
		if (!(frappe.boot.usa_compliance || {}).checks) return;
		if (frm.doc.docstatus !== 1 || frm.doc.status !== "Issued") return;
		frappe
			.xcall("usa_compliance.us_banking.checks.cheque_state", { cheque: frm.doc.name })
			.then((state) => {
				if (!state.stale) return;
				frm.set_intro(
					__(
						"This check is stale: it is outstanding more than {0} months. Reissue it or void it.",
						[state.months]
					),
					"yellow"
				);
				if (!frappe.model.can_cancel("Cheque")) return;
				frm.add_custom_button(__("Reissue"), () =>
					frappe.confirm(
						__(
							"Void check {0} as stale and issue the next check to the same payment?",
							[frm.doc.cheque_no]
						),
						() =>
							frappe
								.xcall(
									"erpnext.accounts.doctype.cheque.cheque_payment.spoil_cheques",
									{
										payment_entries: [frm.doc.payment_entry],
										reason: "Stale",
									}
								)
								.then((rows) => {
									frappe.ui.toast({
										message: __("Check {0} issued in its place.", [
											rows[0].cheque_no,
										]),
										type: "success",
									});
									frm.reload_doc();
								})
					)
				);
				frm.add_custom_button(__("Void"), () =>
					frappe.set_route("Form", "Payment Entry", frm.doc.payment_entry)
				);
			});
	},
});
