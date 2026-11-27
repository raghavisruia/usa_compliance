// TAX-08: the section 448(c) gross receipts test of the year, for information.
frappe.ui.form.on("Company", {
	refresh(frm) {
		const boot = frappe.boot.usa_compliance || {};
		if (!boot.income_tax || frm.is_new() || frm.doc.country !== "United States") return;
		if (frappe.model.can_write("Account") && frm.doc.us_tax_classification) {
			frm.add_custom_button(
				__("Map accounts to tax lines"),
				() =>
					frappe
						.call({
							method: "usa_compliance.us_income_tax.chart.map_chart_tax_lines",
							args: { company: frm.doc.name },
						})
						.then((r) =>
							frappe.ui.toast({
								message: __("{0} accounts now have a tax line.", [r.message || 0]),
								type: "success",
							})
						),
				__("US Tax")
			);
		}
		// The test reads the ledger of 3 years: it runs when the user asks for it
		frm.add_custom_button(
			__("Gross receipts test (448(c))"),
			() => {
				const year = Number(frappe.datetime.get_today().slice(0, 4));
				frappe
					.call({
						method: "usa_compliance.us_income_tax.method_change.get_gross_receipts_test",
						args: { company: frm.doc.name, tax_year: year },
						type: "GET",
						freeze: true,
					})
					.then((r) => {
						const test = r.message;
						if (!test) return;
						const money = (v) => format_currency(v, frm.doc.default_currency);
						if (test.threshold === null) {
							frappe.msgprint(
								__("No amount of the gross receipts test is stored for {0}.", [
									year,
								])
							);
							return;
						}
						frappe.msgprint({
							title: __("Section 448(c), tax year {0}", [year]),
							indicator: test.meets ? "blue" : "orange",
							message:
								(test.meets
									? __(
											"Average gross receipts of {0} over {1} years do not exceed {2}.",
											[
												money(test.average),
												test.years,
												money(test.threshold),
											]
									  )
									: __(
											"Average gross receipts of {0} over {1} years exceed {2}. A C corporation or a partnership with a C corporation partner cannot use the cash method.",
											[
												money(test.average),
												test.years,
												money(test.threshold),
											]
									  )) +
								" " +
								__("Information only.") +
								(test.note ? " " + test.note : ""),
						});
					});
			},
			__("US Tax")
		);
	},
});
