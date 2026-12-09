// Guided setup of the US features (LOC-11).
const METHOD = "usa_compliance.usa_compliance.page.usa_compliance_setup.usa_compliance_setup.";

frappe.pages["usa-compliance-setup"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Guided Setup"),
		single_column: true,
	});
	new USASetup(page);
};

class USASetup {
	constructor(page) {
		this.page = page;
		this.$body = $(`<div class="usa-setup"></div>`).appendTo(page.main);
		this.step_index = null;
		this.load();
	}

	load() {
		const $loading = $(
			`<div class="usa-setup-layout" data-state="loading" aria-busy="true"></div>`
		);
		$loading.append(
			frappe.ui.skeleton({ width: "200px", height: "120px" }),
			frappe.ui.skeleton({ width: "100%", height: "240px" })
		);
		this.$body.empty().append($loading);
		frappe
			.call({ method: METHOD + "get_state", type: "GET", silent: true })
			.then((r) => this.on_state(r.message))
			.catch((xhr) => this.show_load_error(xhr));
	}

	on_state(state) {
		this.state = state;
		const known = state.companies.some((c) => c.name === this.company);
		this.company = known ? this.company : this.default_company(state.companies);
		if (this.step_index === "next") {
			const open = state.companies.find((c) => state.steps.some((s) => !c.steps[s.key]));
			if (open) this.company = open.name;
			this.step_index = open ? state.steps.findIndex((s) => !open.steps[s.key]) : "done";
		}
		if (this.step_index === null) this.step_index = this.is_done() ? "done" : 0;
		this.render();
	}

	// The company the user works in, when it is a US company; the only US company; else none, so
	// that a setup never goes to a company the user did not choose
	default_company(companies) {
		const preferred = frappe.defaults.get_user_default("Company");
		if (companies.some((c) => c.name === preferred)) return preferred;
		return companies.length === 1 ? companies[0].name : null;
	}

	show_load_error(xhr) {
		const text =
			server_message(xhr) ||
			__("Only a user who can edit the Company can run the guided setup.");
		this.$body.empty().append(
			frappe.ui
				.empty_state({
					icon: "triangle-alert",
					title: __("The guided setup could not load."),
					description: text,
				})
				.attr("data-state", "error")
		);
	}

	is_done() {
		return this.state.companies.every((c) => this.state.steps.every((s) => c.steps[s.key]));
	}

	current() {
		return this.state.companies.find((c) => c.name === this.company);
	}

	render() {
		this.page.clear_primary_action();
		this.page.clear_secondary_action();
		if (!this.state.companies.length) {
			this.$body.empty().append(
				frappe.ui
					.empty_state({
						icon: "building-2",
						title: __("No company has the country United States."),
						description: __("The US features apply only to such a company."),
						actions: [
							{
								label: __("Create a Company"),
								variant: "solid",
								onclick: () =>
									frappe.new_doc("Company", { country: "United States" }),
							},
						],
					})
					.attr("data-empty", "no-company")
			);
			return;
		}
		if (this.step_index === "done") return this.render_done();
		if (!this.company) return this.render_choose_company();
		const step = this.state.steps[this.step_index];
		this.$body.html(`<div class="usa-setup-layout">
			<div class="usa-setup-rail"></div>
			<div class="usa-setup-step"><h4 class="text-lg-semibold">${frappe.utils.escape_html(
				step.label
			)}</h4>
				<div class="usa-setup-company"></div><div class="usa-setup-fields"></div>
				<div class="usa-setup-error text-sm text-ink-red-7" data-error></div></div></div>`);
		this.$body.find(".usa-setup-rail").append(
			frappe.ui.stepper({
				orientation: "vertical",
				label: __("Guided Setup Steps"),
				current: this.step_index,
				steps: this.state.steps.map((s) => ({ label: s.label })),
				is_completed: (i) => Boolean(this.current().steps[this.state.steps[i].key]),
				on_step_click: (i) => {
					this.step_index = i;
					this.render();
				},
			})
		);
		this.render_company_picker();
		this["render_" + step.key]();
		this.page.set_primary_action(__("Continue"), () => this["save_" + step.key]());
		if (this.step_index > 0) {
			this.page.set_secondary_action(__("Back"), () => {
				this.step_index -= 1;
				this.render();
			});
		}
	}

	render_choose_company() {
		this.$body.html(`<div class="usa-setup-choose" data-state="choose-company">
			<h4 class="text-lg-semibold">${__("Choose the Company to Set Up")}</h4>
			<p class="text-p-sm text-ink-gray-5">${__(
				"Each company is one legal entity with its own EIN. The setup saves to the company you choose."
			)}</p>
			<div class="usa-setup-company"></div></div>`);
		this.render_company_picker();
	}

	render_company_picker() {
		if (this.state.companies.length < 2) return;
		this.company_control = this.make_control(this.$body.find(".usa-setup-company"), {
			fieldtype: "Select",
			label: __("Company"),
			options: [...(this.company ? [] : [""]), ...this.state.companies.map((c) => c.name)],
			default: this.company || "",
			change: () => {
				const company = this.company_control && this.company_control.get_value();
				if (company && company !== this.company) {
					this.company = company;
					this.render();
				}
			},
		});
	}

	make_control($parent, df) {
		const control = frappe.ui.form.make_control({
			parent: $("<div></div>").appendTo($parent),
			df: df,
			render_input: true,
		});
		if (df.default !== undefined) control.set_value(df.default);
		return control;
	}

	render_company() {
		const $f = this.$body.find(".usa-setup-fields");
		this.fields = {
			tax_classification: this.make_control($f, {
				fieldtype: "Select",
				label: __("Tax Classification"),
				reqd: 1,
				options: [""].concat(this.state.classifications),
				default: this.current().tax_classification || "",
				description: __("The federal income tax return follows from it."),
			}),
		};
	}

	save_company() {
		if (this.missing()) return;
		this.call("save_company_step", {
			company: this.company,
			tax_classification: this.fields.tax_classification.get_value(),
		});
	}

	render_tax_ids() {
		const $f = this.$body.find(".usa-setup-fields");
		const address = this.current().address || {};
		const data = (fieldname, label, value, reqd = 1) =>
			this.make_control($f, {
				fieldtype: "Data",
				fieldname,
				label,
				reqd,
				default: value || "",
			});
		this.fields = {
			ein: this.make_control($f, {
				fieldtype: "Data",
				label: __("EIN"),
				reqd: !this.current().ein_masked,
				placeholder: this.current().ein_masked || "XX-XXXXXXX",
				description: this.current().ein_masked
					? __("Leave empty to keep the EIN on file.")
					: __("The Employer Identification Number of the company."),
			}),
			address_line1: data("address_line1", __("Address Line 1"), address.address_line1),
			address_line2: data("address_line2", __("Address Line 2"), address.address_line2, 0),
			city: data("city", __("City"), address.city),
			state_code: this.make_control($f, {
				fieldtype: "Select",
				label: __("State"),
				reqd: 1,
				options: [{ value: "", label: "" }].concat(this.state.state_codes),
				default: address.us_state_code || "",
			}),
			pincode: data("pincode", __("ZIP Code"), address.pincode),
		};
	}

	save_tax_ids() {
		if (this.missing()) return;
		const values = {};
		for (const [key, control] of Object.entries(this.fields))
			values[key] = control.get_value() || "";
		this.call("save_tax_ids_step", { company: this.company, ...values });
	}

	render_checks() {
		const $f = this.$body.find(".usa-setup-fields");
		const state = this.current().checks || { bank_accounts: [] };
		const first = state.bank_accounts[0] || {};
		if (!state.bank_accounts.length) {
			$f.append(
				frappe.ui.empty_state({
					icon: "landmark",
					title: __("This company has no bank account yet."),
					description: __(
						"Add the bank account that you write checks from, then come back to this step."
					),
					actions: [
						{
							label: __("Add Bank Account"),
							onclick: () =>
								frappe.new_doc("Bank Account", {
									company: this.company,
									is_company_account: 1,
								}),
						},
					],
				})
			);
			this.fields = {};
			return;
		}
		this.fields = {
			bank_account: this.make_control($f, {
				fieldtype: "Select",
				label: __("Bank Account"),
				reqd: 1,
				options: state.bank_accounts.map((a) => a.name),
				default: first.name,
				// The values of the chosen bank account, so one account's numbers never go to another
				change: () => {
					const name = this.fields.bank_account.get_value();
					const account = state.bank_accounts.find((a) => a.name === name) || {};
					this.fields.check_stock.set_value(account.us_check_stock || "");
					this.fields.routing_number.set_value(account.us_routing_number || "");
					this.fields.micr_on_us.set_value(account.us_micr_on_us || "");
				},
			}),
			check_stock: this.make_control($f, {
				fieldtype: "Select",
				label: __("Check Stock"),
				reqd: 1,
				options: ["", "Pre-printed", "Blank"],
				default: first.us_check_stock || "",
				description: __(
					"Blank stock prints the MICR line too, so it needs the routing number and the MICR on-us field."
				),
			}),
			routing_number: this.make_control($f, {
				fieldtype: "Data",
				label: __("ABA Routing Number"),
				default: first.us_routing_number || "",
			}),
			micr_on_us: this.make_control($f, {
				fieldtype: "Data",
				label: __("MICR On-Us Field"),
				default: first.us_micr_on_us || "",
				description: __(
					"The account number as the bank prints it in the MICR line. Ask the bank for it."
				),
			}),
			first_check_no: this.make_control($f, {
				fieldtype: "Data",
				label: __("First Check Number"),
				description: __(
					"The number of the next blank check, or of the first check of the pre-printed book."
				),
			}),
		};
	}

	save_checks() {
		if (!this.fields.bank_account) return;
		if (this.missing()) return;
		const values = {};
		for (const [key, control] of Object.entries(this.fields))
			values[key] = control.get_value() || "";
		this.call("save_checks_step", { company: this.company, ...values });
	}

	render_payment_controls() {
		const $f = this.$body.find(".usa-setup-fields");
		const state = this.current().payment_controls || {};
		// On by default: a new US setup gets the control (SEC-01); a site that runs the step can
		// still turn it off. Once saved, the step shows the saved values (a hold of 0 days stays 0).
		const saved = Boolean(state.saved || state.control);
		this.fields = {
			approve_changes: this.make_control($f, {
				fieldtype: "Check",
				label: __("Approve Bank Detail Changes"),
				default: saved ? (state.control ? 1 : 0) : 1,
				description: __(
					"A new or changed bank account of a supplier or employee waits for a second user, who calls the party on the phone number on file first. Payments to the party wait until then."
				),
			}),
			hold_days: this.make_control($f, {
				fieldtype: "Int",
				label: __("Hold Payments for Days After a Change"),
				default: saved ? state.hold_days ?? 0 : state.default_hold_days,
				description: __("Only a System Manager saves this step."),
			}),
		};
		if (state.other_countries)
			$f.append(
				$(`<p class="text-sm text-ink-gray-5"></p>`).text(
					__(
						"This setting is for every company of the site, also those outside the United States."
					)
				)
			);
	}

	save_payment_controls() {
		const values = {};
		for (const [key, control] of Object.entries(this.fields))
			values[key] = control.get_value() || 0;
		this.call("save_payment_controls_step", { company: this.company, ...values });
	}

	render_deposits() {
		const $f = this.$body.find(".usa-setup-fields");
		const state = this.current().deposits || {};
		this.fields = {
			use_undeposited_funds: this.make_control($f, {
				fieldtype: "Check",
				label: __("Keep Checks and Cash for a Bank Deposit"),
				default: state.done ? (state.use_undeposited_funds ? 1 : 0) : 1,
				description: __(
					"Checks and cash that you receive go to the Undeposited Funds account. A bank deposit then takes them to the bank together, so one line of the bank statement matches it."
				),
			}),
		};
		if ((state.modes || []).length)
			$f.append(
				$(`<p class="text-sm text-ink-gray-5"></p>`).text(
					__("Modes of payment: {0}", [state.modes.join(", ")])
				)
			);
	}

	save_deposits() {
		this.call("save_deposits_step", {
			company: this.company,
			use_undeposited_funds: this.fields.use_undeposited_funds.get_value() ? 1 : 0,
		});
	}

	missing() {
		this.clear_errors();
		const empty = Object.values(this.fields).filter((c) => c.df.reqd && !c.get_value());
		empty.forEach((c) => this.field_error(c, __("Fill in {0}.", [c.df.label])));
		return empty.length > 0;
	}

	call(method, args) {
		this.clear_errors();
		frappe
			.call({
				method:
					{
						save_checks_step: "usa_compliance.us_banking.checks.save_checks_step",
						save_payment_controls_step:
							"usa_compliance.us_banking.ach.save_payment_controls_step",
						save_deposits_step:
							"usa_compliance.us_banking.deposits.save_deposits_step",
					}[method] || METHOD + method,
				args: args,
				freeze: true,
				silent: true,
			})
			.then(() => {
				// After the last step: the next company with steps left, else the done screen.
				const last = this.step_index + 1 >= this.state.steps.length;
				this.step_index = last ? "next" : this.step_index + 1;
				this.load();
			})
			.catch((xhr) => this.show_save_error(server_message(xhr)));
	}

	show_save_error(text) {
		// Put the reason under the input whose name the server message uses, else under the step.
		const message = text || __("The setup could not save. Check the Error Log.");
		const words = {
			ein: ["EIN", "TIN"],
			pincode: ["ZIP"],
			tax_classification: ["classification"],
		};
		const key = Object.keys(words).find(
			(k) => this.fields[k] && words[k].some((w) => message.includes(w))
		);
		if (key) this.field_error(this.fields[key], message);
		else this.$body.find("[data-error]").text(message);
	}

	field_error(control, text) {
		$(`<div class="text-sm text-ink-red-7 usa-setup-field-error"></div>`)
			.text(text)
			.appendTo(control.$wrapper);
	}

	clear_errors() {
		this.$body.find(".usa-setup-field-error").remove();
		this.$body.find("[data-error]").text("");
	}

	render_done() {
		const value = (v) => frappe.utils.escape_html(v || "-");
		const cards = this.state.companies
			.map((c) => {
				const address = c.address
					? [
							c.address.address_line1,
							c.address.city,
							c.address.us_state_code,
							c.address.pincode,
					  ]
							.filter(Boolean)
							.join(", ")
					: "";
				const open = this.state.steps.filter((s) => !c.steps[s.key]).map((s) => s.label);
				const left = open.length
					? `<p data-open-steps>${frappe.ui.badge.html({
							label: __("Steps Left: {0}", [open.join(", ")]),
							theme: "amber",
					  })}</p>`
					: "";
				return `<div class="usa-setup-card" data-company="${value(c.name)}">
				<h5 class="text-lg-semibold">${value(c.name)}</h5>${left}
				<dl>
					<dt>${__("Tax Classification")}</dt><dd>${value(c.tax_classification)}</dd>
					<dt>${__("Income Tax Return")}</dt><dd>${value(c.tax_return)}</dd>
					<dt>${__("EIN")}</dt><dd>${value(c.ein_masked)}</dd>
					<dt>${__("Address")}</dt><dd>${value(address)}</dd>
				</dl></div>`;
			})
			.join("");
		this.$body.html(`<div class="usa-setup-done">
			<h4 class="text-lg-semibold">${this.is_done() ? frappe.utils.icon("check", "md") : ""} ${__(
			"US Setup"
		)}</h4>
			<div class="usa-setup-cards">${cards}</div>
			<div class="usa-setup-actions"></div></div>`);
		const $actions = this.$body.find(".usa-setup-actions");
		$actions.append(
			frappe.ui.button({
				label: __("Edit Configuration"),
				onclick: () => {
					this.step_index = 0;
					this.render();
				},
			})
		);
		if (this.state.us_terms_users && frappe.user.has_role("System Manager")) {
			$actions.append(
				frappe.ui
					.button({
						label: __("Use US Terms for the Users of US Companies"),
						onclick: () => this.confirm_us_terms(),
					})
					.attr("data-action", "us-terms")
			);
		}
	}

	confirm_us_terms() {
		const count = this.state.us_terms_users;
		frappe.confirm(
			__(
				"Set the language English (United States) for {0} users of US companies? They then see Bill, Vendor and Check in place of Purchase Invoice, Supplier and Cheque.",
				[count]
			),
			() =>
				frappe.call({ method: METHOD + "apply_us_terms" }).then((r) => {
					frappe.ui.toast({
						message: __("{0} users now use US terms.", [r.message]),
						type: "success",
					});
					this.load();
				})
		);
	}
}

function server_message(xhr) {
	// The jqXHR of a failed call holds the messages that the server sent.
	try {
		const messages = JSON.parse(
			(xhr && xhr.responseJSON && xhr.responseJSON._server_messages) || "[]"
		);
		return messages.map((m) => frappe.utils.html2text(JSON.parse(m).message)).join(" ");
	} catch (e) {
		return "";
	}
}
