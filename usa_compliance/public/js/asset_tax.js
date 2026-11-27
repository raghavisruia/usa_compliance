// FA-03, FA-04: the tax depreciation of the asset as figured now (it follows the other assets of
// its year, so it is not stored).
frappe.ui.form.on("Asset", {
	refresh(frm) {
		const boot = frappe.boot.usa_compliance || {};
		if (!boot.tax_depreciation || frm.is_new() || !frm.doc.us_macrs_class) return;
		const asset = frm.doc.name;
		frappe
			.call({
				method: "usa_compliance.us_tax_depreciation.macrs.get_asset_tax_summary",
				args: { asset: frm.doc.name },
				type: "GET",
				silent: true,
			})
			.then((r) => {
				const s = r.message || {};
				// The user may have opened another asset before the reply came
				if (frm.doc.name !== asset) return;
				if (s.note) {
					frm.dashboard.add_comment(s.note, "orange", true);
					return;
				}
				if (!s.convention) return;
				frm.dashboard.add_comment(
					__(
						"Tax depreciation: {0}, {1} convention; {2} in tax year {3}, over {4} years.",
						[
							s.system,
							__(s.convention).toLowerCase(),
							format_currency(s.first_year_total),
							s.first_year,
							s.years,
						]
					),
					"blue",
					true
				);
			});
	},
});
