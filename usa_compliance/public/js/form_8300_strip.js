// OTH-01, UX-02: a strip on a cash receipt when the cash of the payer within 12 months is more
// than the Form 8300 threshold. It never blocks the save.
frappe.ui.form.on("Payment Entry", {
	refresh: (frm) => usa_8300_strip(frm),
	paid_amount: (frm) => usa_8300_strip(frm),
	posting_date: (frm) => usa_8300_strip(frm),
	party: (frm) => usa_8300_strip(frm),
	mode_of_payment: (frm) => usa_8300_strip(frm),
	us_form_of_cash: (frm) => usa_8300_strip(frm),
});

function usa_8300_strip(frm) {
	const boot = frappe.boot.usa_compliance || {};
	const doc = frm.doc;
	if (!boot.payee_tax || doc.docstatus !== 0 || doc.payment_type !== "Receive" || !doc.party)
		return;
	frappe
		.call({
			method: "usa_compliance.us_information_returns.form_8300.get_alert",
			type: "GET",
			silent: true,
			args: {
				company: doc.company,
				party_type: doc.party_type,
				party: doc.party,
				posting_date: doc.posting_date,
				amount: doc.base_received_amount || doc.received_amount || doc.paid_amount,
				mode_of_payment: doc.mode_of_payment,
				form_of_cash_value: doc.us_form_of_cash,
				name: frm.is_new() ? null : doc.name,
			},
		})
		.then((r) => {
			// The payee strip uses the intro of the form, so this strip is a dashboard comment
			frm.dashboard.clear_comment();
			const message = (r.message || {}).message;
			if (message) frm.dashboard.add_comment(message, "orange", true);
		});
}
