// Copyright (c) 2026, Frappe Technologies and contributors
// For license information, please see license.txt

// INF-09 and INF-10: furnish Copy B, and correct a filed form (a new version).
const BASE = "usa_compliance.us_information_returns.";

frappe.ui.form.on("US 1099 Form Record", {
	refresh(frm) {
		frm.disable_save();
		if (frm.is_new() || !frappe.user.has_role(["Tax Manager", "System Manager"])) return;
		if (!["Corrected", "Withdrawn"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Furnish Copy B"), () => furnish(frm));
		}
		if (["Sent", "Accepted"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Correct"), () => correct(frm));
		}
		if (frm.doc.original && ["Ready", "Sent", "Rejected"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Record portal filing"), () => record_filing(frm));
		}
	},
});

function furnish(frm) {
	frappe.confirm(
		__(
			"Furnish Copy B of {0} to {1}? With e-delivery consent it goes by email; otherwise it is marked for mail.",
			[frm.doc.form, frm.doc.legal_name]
		),
		() =>
			frappe.xcall(BASE + "copy_b.furnish", { record: frm.doc.name }).then((r) => {
				frappe.ui.toast({
					message:
						r.furnished_by === "Email"
							? __("Copy B sent by email.")
							: __("Copy B marked for mail. Print it and mail it to the payee."),
					type: "success",
				});
				frm.reload_doc();
			})
	);
}

function correct(frm) {
	const boxes = JSON.parse(frm.doc.boxes || "{}");
	const box_fields = Object.keys(boxes).map((box) => ({
		fieldname: "box_" + box,
		fieldtype: "Currency",
		label: __("Box {0}", [box]),
		default: boxes[box],
		depends_on: "eval:doc.kind=='Amount'",
	}));
	frappe.prompt(
		[
			{
				fieldname: "kind",
				fieldtype: "Select",
				label: __("Kind of correction"),
				options: ["Amount", "TIN or name", "Zero"],
				reqd: 1,
				default: "Amount",
				description: __(
					"TIN or name takes the current TIN and name from the US Tax tab of the supplier. Zero files the form with all amounts at zero."
				),
			},
			...box_fields,
		],
		(values) => {
			const amounts = {};
			Object.keys(boxes).forEach((box) => (amounts[box] = values["box_" + box] || 0));
			frappe
				.xcall(BASE + "filing.correct_record", {
					record: frm.doc.name,
					kind: values.kind,
					boxes_json: JSON.stringify(amounts),
				})
				.then((name) => {
					frappe.ui.toast({
						message: __("Correction {0} made. File it in the IRIS Taxpayer Portal.", [
							name,
						]),
						type: "success",
					});
					frappe.set_route("Form", "US 1099 Form Record", name);
				});
		},
		__("Correct {0}", [frm.doc.form]),
		__("Make correction")
	);
}

function record_filing(frm) {
	frappe.prompt(
		[
			{
				fieldname: "receipt_id",
				fieldtype: "Data",
				label: __("Receipt ID"),
				reqd: 1,
				default: frm.doc.receipt_id,
				description: __("The receipt ID that the IRIS portal shows for this correction"),
			},
			{
				fieldname: "status",
				fieldtype: "Select",
				label: __("Result"),
				reqd: 1,
				options: ["Sent", "Accepted", "Rejected"],
				default: "Sent",
			},
		],
		(values) =>
			frappe
				.xcall(BASE + "filing.record_portal_filing", { record: frm.doc.name, ...values })
				.then(() => {
					frappe.ui.toast({ message: __("Portal filing recorded."), type: "success" });
					frm.reload_doc();
				}),
		__("Record portal filing"),
		__("Save")
	);
}
