// PTP-02: a strip on a Purchase Invoice or a Payment Entry states the W-9 or W-8 fact of the payee
// and the one action that fixes it. It never blocks a save.
(() => {
	const METHOD = "usa_compliance.us_payee_tax.payee_tax.get_payee_status";
	const REQUEST = "usa_compliance.us_payee_tax.doctype.w_9_request.w_9_request.request_w9s";

	function party_of(frm) {
		if (frm.doctype === "Purchase Invoice") return ["Supplier", frm.doc.supplier];
		return [frm.doc.party_type, frm.doc.party];
	}

	function show(frm) {
		const [party_type, party] = party_of(frm);
		// Clear only the strip of this script, never an intro of another one.
		if (frm.__payee_strip) {
			frm.set_intro("");
			frm.__payee_strip = false;
		}
		const request = (frm.__payee_request = (frm.__payee_request || 0) + 1);
		if (!frm.doc.company || party_type !== "Supplier" || !party) return;
		// Withholding runs only on a payment out; a refund received shows no strip.
		if (frm.doctype === "Payment Entry" && frm.doc.payment_type !== "Pay") return;
		frappe
			.call({
				method: METHOD,
				type: "GET",
				silent: true,
				args: {
					company: frm.doc.company,
					party_type,
					party,
					on_date: frm.doc.posting_date || frappe.datetime.get_today(),
				},
			})
			.then((r) => {
				// A reply for an earlier payee is dropped.
				if (request !== frm.__payee_request) return;
				const status = r.message || {};
				if (!status.message) return;
				frm.__payee_strip = true;
				const text = frappe.utils.escape_html(status.message);
				const action =
					status.action === "request_w9" && frappe.model.can_create("W-9 Request")
						? ` <a href="#" data-action="request-w9">${__("Request W-9")}</a>`
						: "";
				frm.set_intro(
					`<span data-payee-status="${status.status}">${text}</span>${action}`,
					"yellow"
				);
				frm.$wrapper.find("[data-action='request-w9']").on("click", (e) => {
					e.preventDefault();
					request_w9(frm, party);
				});
			});
	}

	function request_w9(frm, party) {
		frappe
			.call({ method: REQUEST, args: { parties: [party], company: frm.doc.company } })
			.then((r) => {
				const result = r.message;
				if (result.sent.length) {
					frappe.ui.toast({
						message: __("W-9 request sent to {0}.", [frappe.utils.escape_html(party)]),
						type: "info",
					});
				} else {
					frappe.msgprint({
						title: __("W-9 Request"),
						message: __(
							"{0} has no email. Add an email to the supplier or its contact, then request again.",
							[frappe.utils.escape_html(party)]
						),
					});
				}
			});
	}

	const events = { refresh: show, company: show, posting_date: show };
	frappe.ui.form.on("Purchase Invoice", { ...events, supplier: show });
	frappe.ui.form.on("Payment Entry", {
		...events,
		party: show,
		party_type: show,
		payment_type: show,
	});
})();
