// Copyright (c) 2026, Frappe Technologies and contributors
// For license information, please see license.txt

frappe.ui.form.on("ACH Return", {
	refresh(frm) {
		if (frm.is_new() || frm.is_dirty() || frm.doc.status !== "Draft" || !frm.doc.file) return;
		frm.add_custom_button(__("Process file"), async () => {
			const { message: counts } = await frm.call({
				doc: frm.doc,
				method: "preview_file",
				type: "GET",
			});
			frappe.confirm(
				__(
					"Process the return file? It has {0} returned entries and {1} changes. Each returned payment gets a Journal Entry that reverses it and its party bank account is stopped; each change becomes a bank detail change that waits for approval.",
					[counts.returns, counts.changes]
				),
				() =>
					frm.call({ doc: frm.doc, method: "process_file", freeze: true }).then((r) => {
						const result = r.message || {};
						frappe.ui.toast({
							message: __("{0} entries done, {1} to review.", [
								result.done || 0,
								result.review || 0,
							]),
							type: result.review ? "warning" : "success",
						});
						frm.reload_doc();
					})
			);
		}).addClass("btn-primary");
	},
});
