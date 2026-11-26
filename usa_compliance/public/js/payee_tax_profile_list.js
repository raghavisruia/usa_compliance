// The Payee Tax Profile list: request W-9s for the selected payees (PTP-03), and the TIN Matching
// files of the IRS (PTP-05).
frappe.listview_settings["Payee Tax Profile"] = {
	onload(listview) {
		const BASE = "usa_compliance.us_payee_tax.";
		if (frappe.model.can_create("W-9 Request")) {
			listview.page.add_action_item(__("Request W-9s"), () => {
				const names = listview.get_checked_items(true);
				with_requester((company) =>
					frappe
						.call({
							method: BASE + "doctype.w_9_request.w_9_request.request_w9s",
							args: { parties: names, company },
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
						})
				);
			});
		}
		if (!frappe.user.has_role("Tax Manager")) return;
		listview.page.add_menu_item(__("Download TIN Matching file"), () => {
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
					frappe.ui.toast({
						message: __(
							"{0} names in the file. Upload it on the IRS e-Services site.",
							[count]
						),
						type: "info",
					});
				});
		});
		listview.page.add_menu_item(__("Import TIN Matching result"), () => {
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
							frappe.ui.toast({
								message: __("{0} profiles updated, {1} lines skipped.", [
									r.message.updated,
									r.message.skipped,
								]),
								type: "success",
							});
							listview.refresh();
						})
				);
			});
			input.click();
		});
	},
};

// The company that requests the W-9: the one US company, else the user selects it.
function with_requester(callback) {
	frappe.db
		.get_list("Company", { filters: { country: "United States" }, fields: ["name"], limit: 2 })
		.then((rows) => {
			if (rows.length === 1) return callback(rows[0].name);
			frappe.prompt(
				{
					fieldname: "company",
					fieldtype: "Link",
					options: "Company",
					label: __("Requested by"),
					reqd: 1,
					get_query: () => ({ filters: { country: "United States" } }),
				},
				(values) => callback(values.company),
				__("Request W-9s"),
				__("Send")
			);
		});
}
