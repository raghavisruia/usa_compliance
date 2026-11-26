// The Payee Tax Profile list: request W-9s for the selected payees (PTP-03), and the TIN Matching
// files of the IRS (PTP-05).
frappe.listview_settings["Payee Tax Profile"] = {
	onload(listview) {
		const BASE = "usa_compliance.us_payee_tax.";
		if (frappe.model.can_create("W-9 Request")) {
			listview.page.add_action_item(__("Request W-9s"), () => {
				const names = listview.get_checked_items(true);
				frappe
					.call({
						method: BASE + "doctype.w_9_request.w_9_request.request_w9s",
						args: { parties: names },
					})
					.then((r) => {
						const { sent, no_email } = r.message;
						let message = __("{0} W-9 requests sent.", [sent.length]);
						if (no_email.length) {
							message +=
								" " +
								__(
									"No email for: {0}. Add an email to each, then request again.",
									[no_email.join(", ")]
								);
						}
						frappe.msgprint({
							title: __("Request W-9s"),
							message: frappe.utils.escape_html(message),
						});
					});
			});
		}
		if (!frappe.user.has_role("Tax Manager")) return;
		listview.page.add_menu_item(__("Download TIN Matching File"), () => {
			const names = listview.get_checked_items(true);
			frappe
				.call({
					method: BASE + "tin_matching.export_bulk_file",
					args: { profiles: names },
				})
				.then((r) => {
					const { filename, content, count } = r.message;
					const blob = new Blob([content], { type: "text/plain" });
					const link = document.createElement("a");
					link.href = URL.createObjectURL(blob);
					link.download = filename;
					link.click();
					URL.revokeObjectURL(link.href);
					frappe.show_alert({
						message: __(
							"{0} names in the file. Upload it on the IRS e-Services site.",
							[count]
						),
						indicator: "blue",
					});
				});
		});
		listview.page.add_menu_item(__("Import TIN Matching Result"), () => {
			// The browser reads the file: the full TINs in it never become a File on the server.
			const input = document.createElement("input");
			input.type = "file";
			input.accept = ".txt";
			input.addEventListener("change", () => {
				const file = input.files && input.files[0];
				if (!file) return;
				file.text().then((content) =>
					frappe
						.call({
							method: BASE + "tin_matching.import_result_file",
							args: { content },
						})
						.then((r) => {
							frappe.show_alert({
								message: __("{0} profiles updated, {1} lines skipped.", [
									r.message.updated,
									r.message.skipped,
								]),
								indicator: "green",
							});
							listview.refresh();
						})
				);
			});
			input.click();
		});
	},
};
