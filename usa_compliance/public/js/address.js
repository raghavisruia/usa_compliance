// LOC-02: the USPS state code of a US address also sets the State field.
frappe.ui.form.on("Address", {
	us_state_code(frm) {
		if (frm.doc.country === "United States" && frm.doc.us_state_code) {
			frm.set_value("state", frm.doc.us_state_code);
		}
	},
});

// LOC-09: Verify for mailing with the USPS Addresses API. Only on request, never on save.
frappe.ui.form.on("Address", {
	refresh(frm) {
		const boot = frappe.boot.usa_compliance || {};
		if (
			frm.is_new() ||
			frm.doc.country !== "United States" ||
			!(boot.us_companies || []).length
		)
			return;
		if (!frm.perm[0] || !frm.perm[0].write) return;
		frm.add_custom_button(__("Verify for mailing"), () => {
			if (frm.is_dirty()) {
				frappe.msgprint(__("Save the address first: USPS checks the saved address."));
				return;
			}
			frappe
				.call({
					method: "usa_compliance.us_locale_usps.verify_for_mailing",
					args: { address: frm.doc.name },
				})
				.then((r) => {
					const usps = r.message || {};
					const lines = [
						usps.address_line1,
						usps.address_line2,
						`${usps.city || ""} ${usps.us_state_code || ""} ${usps.pincode || ""}`,
					]
						.filter((l) => l && l.trim())
						.map((l) => frappe.utils.escape_html(l))
						.join("<br>");
					frappe.confirm(
						__("USPS gives this form of the address:") +
							`<br><br>${lines}<br><br>` +
							__("Use it for this address?"),
						() =>
							frappe
								.call({
									method: "usa_compliance.us_locale_usps.use_usps_form",
									args: { address: frm.doc.name },
								})
								.then(() => frm.reload_doc())
					);
				});
		});
	},
});
