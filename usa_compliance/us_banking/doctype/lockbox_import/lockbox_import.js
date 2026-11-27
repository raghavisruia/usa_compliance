// Copyright (c) 2026, Frappe Technologies and contributors
// For license information, please see license.txt

frappe.ui.form.on("Lockbox Import", {
	refresh(frm) {
		if (frm.is_new() || frm.is_dirty() || frm.doc.status === "Posted" || !frm.doc.file) return;
		frm.add_custom_button(
			frm.doc.lines?.length ? __("Match again") : __("Read and match"),
			() =>
				frm.call({ doc: frm.doc, method: "match_lines", freeze: true }).then((r) => {
					const result = r.message || {};
					frappe.ui.toast({
						message: __("{0} lines matched, {1} to review.", [
							result.matched || 0,
							result.review || 0,
						]),
						type: result.review ? "warning" : "success",
					});
					frm.reload_doc();
				})
		);
		if (frm.doc.lines_matched) {
			frm.add_custom_button(__("Post matched lines"), () =>
				frappe.confirm(
					__(
						"Post {0} matched lines? Each one becomes a Payment Entry into the bank ledger.",
						[frm.doc.lines_matched]
					),
					() =>
						frm
							.call({ doc: frm.doc, method: "post_matched", freeze: true })
							.then((r) => {
								frappe.ui.toast({
									message: __("{0} payments posted.", [r.message?.posted || 0]),
									type: "success",
								});
								frm.reload_doc();
							})
				)
			).addClass("btn-primary");
		}
	},
});
