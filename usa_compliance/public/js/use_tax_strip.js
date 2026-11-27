// ST-03: a strip on a submitted Purchase Invoice with no vendor tax: self-assess the use tax, or
// mark it not taxable. It never blocks a save.
(() => {
	const BASE = "usa_compliance.us_sales_tax.use_tax.";

	function show(frm) {
		if (!(frappe.boot.usa_compliance || {}).sales_tax) return;
		// A debit note takes its use tax from the invoice that it returns
		if (frm.doc.docstatus !== 1 || frm.doc.is_return) return;
		if (
			frm.doc.us_use_tax_state === "Self-assessed" &&
			frappe.model.can_cancel("Journal Entry")
		) {
			frm.add_custom_button(
				__("Undo self-assessment"),
				() =>
					frappe.confirm(
						__(
							"Cancel the use tax Journal Entry {0}? The purchase is Not reviewed again.",
							[frm.doc.us_use_tax_entry]
						),
						() =>
							frappe
								.call({
									method: BASE + "undo_self_assessment",
									args: { purchase_invoice: frm.doc.name },
								})
								.then(() => frm.reload_doc())
					),
				__("Use tax")
			);
			return;
		}
		if (frm.doc.us_use_tax_state === "Not taxable") {
			frm.add_custom_button(
				__("Mark not reviewed"),
				() =>
					frappe
						.call({
							method: BASE + "mark_not_reviewed",
							args: { purchase_invoice: frm.doc.name },
						})
						.then(() => frm.reload_doc()),
				__("Use tax")
			);
			return;
		}
		if (frm.doc.us_use_tax_state !== "Not reviewed") return;
		frm.dashboard.add_comment(
			__(
				"The vendor charged no tax. Self-assess use tax, or mark the purchase not taxable."
			),
			"yellow",
			true
		);
		frm.add_custom_button(
			__("Not taxable"),
			() =>
				frappe
					.call({
						method: BASE + "mark_not_taxable",
						args: { purchase_invoice: frm.doc.name },
					})
					.then(() => frm.reload_doc()),
			__("Use tax")
		);
		if (!frappe.model.can_create("Journal Entry")) return;
		frm.add_custom_button(
			__("Self-assess use tax"),
			() =>
				frappe.prompt(
					{
						fieldname: "rate",
						fieldtype: "Percent",
						label: __("Use tax rate"),
						reqd: 1,
						description: __(
							"The combined state and local use tax rate where the goods are used."
						),
					},
					(values) =>
						frappe
							.call({
								method: BASE + "self_assess",
								args: { purchase_invoice: frm.doc.name, rate: values.rate },
							})
							.then(() => frm.reload_doc()),
					__("Self-assess use tax"),
					__("Assess")
				),
			__("Use tax")
		);
	}

	frappe.ui.form.on("Purchase Invoice", { refresh: show });
})();
