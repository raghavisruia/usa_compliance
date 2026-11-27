// ST-10: a filed return records its payment to the agency, or undoes a wrong payment.
frappe.ui.form.on("Sales Tax Return", {
	refresh(frm) {
		if (frm.doc.docstatus !== 1 || !frappe.model.can_submit("Sales Tax Return")) return;
		if (!frm.doc.payment_journal_entry && frm.doc.tax_due > 0) {
			frm.add_custom_button(__("Record payment"), () =>
				frappe.prompt(
					[
						{
							fieldname: "bank_account",
							fieldtype: "Link",
							options: "Bank Account",
							label: __("Pay from"),
							reqd: 1,
							get_query: () => ({
								filters: { company: frm.doc.company, is_company_account: 1 },
							}),
						},
						{
							fieldname: "posting_date",
							fieldtype: "Date",
							label: __("Payment date"),
							default: frm.doc.filed_on,
							reqd: 1,
						},
					],
					(values) => frm.call("record_payment", values).then(() => frm.reload_doc()),
					__("Record payment"),
					__("Record")
				)
			).addClass("btn-primary");
		}
		if (frm.doc.payment_journal_entry) {
			frm.add_custom_button(__("Undo payment"), () =>
				frappe.confirm(
					__("Cancel the payment {0}? The return is Filed again.", [
						frm.doc.payment_journal_entry,
					]),
					() => frm.call("undo_payment").then(() => frm.reload_doc())
				)
			);
		}
	},
});
