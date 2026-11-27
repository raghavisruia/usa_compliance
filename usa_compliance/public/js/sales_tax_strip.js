// ST-02, ST-07: a strip on a Sales Invoice states its sales tax fact: exempt with a certificate,
// taxed because the certificate expired, a marketplace sale, or taxable. It never blocks a save.
(() => {
	const METHOD = "usa_compliance.us_sales_tax.exemption.get_invoice_tax_state";

	function show(frm) {
		if (!(frappe.boot.usa_compliance || {}).sales_tax || !frm.doc.company || !frm.doc.customer)
			return;
		// A submitted invoice states what it stored when it was made, not the certificates of today
		if (frm.doc.docstatus !== 0) {
			if (frm.doc.us_marketplace_sale) render(frm, { kind: "marketplace" });
			else if (frm.doc.us_exemption_certificate)
				render(frm, { kind: "exempt", certificate: frm.doc.us_exemption_certificate });
			return;
		}
		const request = (frm.__sales_tax_request = (frm.__sales_tax_request || 0) + 1);
		frappe.call({ method: METHOD, args: { invoice: frm.doc }, silent: true }).then((r) => {
			if (request !== frm.__sales_tax_request) return;
			render(frm, r.message || {});
		});
	}

	function action(frm, label, fn) {
		frm.remove_custom_button(label, __("Sales tax"));
		frm.add_custom_button(label, fn, __("Sales tax"));
	}

	function render(frm, state) {
		frm.dashboard.clear_comment();
		for (const label of [__("Request renewal"), __("Add exemption certificate")])
			frm.remove_custom_button(label, __("Sales tax"));
		const esc = frappe.utils.escape_html;
		if (state.kind === "exempt") {
			frm.dashboard.add_comment(
				state.state
					? __("Exempt in {0} with certificate {1}.", [
							esc(state.state),
							esc(state.certificate),
					  ])
					: __("Exempt with certificate {0}.", [esc(state.certificate)]),
				"green",
				true
			);
		} else if (state.kind === "expired") {
			frm.dashboard.add_comment(
				__(
					"Taxed: certificate {0} for {1} expired on {2}. Ask the customer for a new one.",
					[
						esc(state.certificate),
						esc(state.state),
						frappe.datetime.str_to_user(state.expired_on),
					]
				),
				"yellow",
				true
			);
			if (frappe.model.can_write("Exemption Certificate"))
				action(frm, __("Request renewal"), () =>
					frappe
						.call({
							method: "usa_compliance.us_sales_tax.exemption.send_renewal_request",
							args: { certificate: state.certificate },
						})
						.then(() =>
							frappe.show_alert({
								message: __("Renewal request sent."),
								indicator: "green",
							})
						)
				);
		} else if (state.kind === "marketplace") {
			frm.dashboard.add_comment(
				__("Marketplace sale: the facilitator collects the tax."),
				"blue",
				true
			);
		} else if (state.kind === "taxable" && state.state) {
			frm.dashboard.add_comment(
				__("Taxable in {0}: no exemption certificate covers it.", [esc(state.state)]),
				"blue",
				true
			);
			if (frappe.model.can_create("Exemption Certificate"))
				action(frm, __("Add exemption certificate"), () =>
					frappe.new_doc("Exemption Certificate", {
						customer: frm.doc.customer,
						company: frm.doc.company,
					})
				);
		}
	}

	frappe.ui.form.on("Sales Invoice", {
		refresh: show,
		customer: show,
		shipping_address_name: show,
		customer_address: show,
		us_marketplace_sale: show,
		posting_date: show,
	});
})();
