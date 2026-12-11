app_name = "usa_compliance"
app_title = "USA Compliance"
app_publisher = "Frappe Technologies"
app_description = "US compliance for ERPNext: 1099, checks, ACH, sales and use tax, tax depreciation"
app_email = "developers@frappe.io"
app_license = "gpl-3.0"
required_apps = ["erpnext"]

# Send non-GET requests for this app's endpoints as native `application/json`
# bodies instead of form-encoded, per-key JSON-stringified values.
use_json_request_body = True

# Apps
# ------------------

# required_apps = []

# DEC-218: the app has its own icon on the apps screen, for a user of a US desk. It opens the
# home workspace; the rail is dock/usa_compliance/usa_compliance.json.
add_to_apps_screen = [
	{
		"name": "usa_compliance",
		"logo": "/assets/usa_compliance/images/usa-flag.svg",
		"title": "USA Compliance",
		"route": "/desk/usa-compliance-home",
		"has_permission": "usa_compliance.workspace.has_app_permission",
		"sequence_id": 2,
	}
]

# The dock, the rail down the left of the desk, is a document rather than a hook. Author it in
# Manage Dock on a developer-mode site and press Export to App, and it is written to
# `usa_compliance/dock/usa_compliance/usa_compliance.json` for git to carry. An app that ships none has no
# rail: its sidebar gets a switcher in the header instead.
#
# A companion app, one that extends a host app rather than standing on its own, says so with
# `mount_on` on that same record, and its entries are appended to the host's rail. Mounting keeps
# the companion off the apps screen, so it takes precedence over any add_to_apps_screen above.

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/usa_compliance/css/usa_compliance.css"
# UX-06: the list indicator of the app DocTypes with a status, from the one lookup
app_include_js = "status_list.bundle.js"

# include js, css files in header of web template
# web_include_css = "/assets/usa_compliance/css/usa_compliance.css"
# web_include_js = "/assets/usa_compliance/js/usa_compliance.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "usa_compliance/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_kanban_js = {"doctype" : "public/js/doctype_kanban.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "usa_compliance/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Setup Wizard
# ------------

# open a fresh site's setup in this app's own UI instead of the desk wizard.
# must be a non-desk route (not under /desk or /app); to customize setup within
# desk, use setup_wizard_stages / setup_wizard_complete instead.
# setup_wizard_url = "/usa_compliance/setup"

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
jinja = {
	"methods": [
		"usa_compliance.us_information_returns.copy_b.copy_b_context",
		"usa_compliance.us_information_returns.copy_b.form_1096_context",
	]
}

# jinja = {
# 	"methods": "usa_compliance.utils.jinja_methods",
# 	"filters": "usa_compliance.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "usa_compliance.install.before_install"
# after_install = "usa_compliance.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "usa_compliance.uninstall.before_uninstall"
# after_uninstall = "usa_compliance.uninstall.after_uninstall"

# Disable / Enable
# ----------------
# Called when this app is logically disabled or re-enabled on a site,
# without uninstalling it. Use this to hide/restore fields this app adds
# to other apps' doctypes.

# before_disable = "usa_compliance.uninstall.before_disable"
# after_disable = "usa_compliance.uninstall.after_disable"
# before_enable = "usa_compliance.install.before_enable"
# after_enable = "usa_compliance.install.after_enable"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "usa_compliance.utils.before_app_install"
# after_app_install = "usa_compliance.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "usa_compliance.utils.before_app_uninstall"
# after_app_uninstall = "usa_compliance.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "usa_compliance.build.after_build"

# To hook into the build process of other apps
# The list of apps being built is passed as an argument

# after_app_build = "usa_compliance.build.after_app_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "usa_compliance.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# route: ["List", "ToDo"], "/desk/docs/some/page", or "https://example.com"
# awesomebar_search = ["usa_compliance.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"usa_compliance.tasks.all"
# 	],
# 	"daily": [
# 		"usa_compliance.tasks.daily"
# 	],
# 	"hourly": [
# 		"usa_compliance.tasks.hourly"
# 	],
# 	"weekly": [
# 		"usa_compliance.tasks.weekly"
# 	],
# 	"monthly": [
# 		"usa_compliance.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "usa_compliance.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "usa_compliance.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "usa_compliance.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "usa_compliance.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["usa_compliance.utils.before_request"]
# after_request = ["usa_compliance.utils.after_request"]

# Job Events
# ----------
# before_job = ["usa_compliance.utils.before_job"]
# after_job = ["usa_compliance.utils.after_job"]

# after_file_upload = ["usa_compliance.utils.after_file_upload"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"usa_compliance.auth.validate"
# ]

# on_social_login = "usa_compliance.auth.on_social_login"

# Automatically update python controller files with type annotations for this app.
export_python_type_annotations = True

# Require all whitelisted methods to have type annotations
require_type_annotated_api_methods = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []


# Install, migrate and uninstall (install.py, uninstall.py)
# ---------------------------------------------------------

before_install = "usa_compliance.install.before_install"
after_install = "usa_compliance.install.after_install"
after_migrate = "usa_compliance.install.after_migrate"
before_uninstall = "usa_compliance.uninstall.before_uninstall"

# US locale on standard forms (us_locale.py); each handler starts with the scope check.
PAYEE = "usa_compliance.us_payee_tax"

doc_events = {
	"Address": {
		"validate": [
			"usa_compliance.us_locale.validate_address",
			"usa_compliance.us_locale_usps.clear_stale_check",
		]
	},
	"Company": {
		"validate": [
			"usa_compliance.us_locale.validate_company",
			"usa_compliance.us_income_tax.method_change.validate_company",
			"usa_compliance.us_income_tax.tax_lines.validate_company",
		],
		"on_update": [
			f"{PAYEE}.payee_tax.setup_new_company",
			"usa_compliance.us_tax_depreciation.assets.company_tax_book",
		],
		"on_trash": f"{PAYEE}.sanctions.clear_scope_cache",
	},
	"Payment Entry": {
		"before_validate": f"{PAYEE}.withholding.before_validate_payment_entry",
		"before_submit": [
			f"{PAYEE}.withholding.check_withholding_account",
			f"{PAYEE}.sanctions.check_payment_hold",
		],
		# OTH-01: cash of more than the Form 8300 threshold from one payer
		"on_submit": "usa_compliance.us_information_returns.form_8300.on_submit_payment",
		"on_cancel": "usa_compliance.us_information_returns.form_8300.on_cancel_payment",
	},
	# OTH-03: no delete of a record before its retention period ends
	"*": {"on_trash": "usa_compliance.retention.check_delete"},
	"Journal Entry": {
		"before_submit": [
			f"{PAYEE}.sanctions.check_payment_hold",
			f"{PAYEE}.withholding.refuse_payment_without_backup_withholding",
		]
	},
	"Bank Account": {
		"before_validate": "usa_compliance.us_banking.ach.before_validate_bank_account",
		"validate": [
			"usa_compliance.us_banking.checks.validate_bank_account",
			"usa_compliance.us_banking.ach.validate_bank_account",
		],
	},
	"Asset": {
		"validate": "usa_compliance.us_tax_depreciation.assets.validate_asset",
		"before_submit": "usa_compliance.us_tax_depreciation.assets.before_submit_asset",
	},
	"Account": {"validate": "usa_compliance.us_income_tax.tax_lines.validate_account"},
	"Purchase Invoice": {
		"before_submit": [
			f"{PAYEE}.sanctions.check_payment_hold",
			f"{PAYEE}.withholding.refuse_payment_without_backup_withholding",
		],
		"validate": "usa_compliance.us_sales_tax.use_tax.validate_purchase_invoice",
		"before_cancel": "usa_compliance.us_sales_tax.use_tax.before_cancel_purchase_invoice",
		"on_submit": "usa_compliance.us_sales_tax.use_tax.on_submit_purchase_invoice",
		"on_cancel": "usa_compliance.us_sales_tax.use_tax.on_cancel_purchase_invoice",
	},
	# The POS Invoice mode of the till is not exempted (DEC-161): a warning for an exempt customer
	"POS Invoice": {"validate": "usa_compliance.us_sales_tax.exemption.warn_pos_invoice"},
	"Sales Invoice": {
		"before_validate": "usa_compliance.us_sales_tax.exemption.before_validate_sales_invoice",
		"validate": "usa_compliance.us_sales_tax.exemption.validate_sales_invoice",
		"before_cancel": "usa_compliance.us_sales_tax.exemption.before_cancel_sales_invoice",
		"on_submit": "usa_compliance.us_sales_tax.exemption.on_submit_sales_invoice",
		"on_cancel": "usa_compliance.us_sales_tax.exemption.on_cancel_sales_invoice",
	},
	"Supplier": {
		"validate": f"{PAYEE}.payee_validation.validate_payee",
		"on_update": f"{PAYEE}.sanctions.screen_on_save",
	},
	"Shareholder": {"validate": f"{PAYEE}.payee_validation.validate_payee"},
	# A check that a Positive Pay file reported can still be voided: it goes in the next file (PP-03)
	"Cheque": {
		"before_cancel": "usa_compliance.us_banking.positive_pay.allow_void_of_reported_cheque",
		"validate": f"{PAYEE}.sanctions.check_cheque_hold",
		"before_update_after_submit": f"{PAYEE}.sanctions.check_cheque_hold",
	},
	"Bank File": {"after_insert": "usa_compliance.us_banking.ach.keep_marks_of_nacha_file"},
	"Customer": {"on_update": f"{PAYEE}.sanctions.screen_on_save"},
}

extend_bootinfo = "usa_compliance.boot.extend_bootinfo"

# The MICR line and the stale text of a US check (core cheque layout, C4)
cheque_print_context = ["usa_compliance.us_banking.checks.cheque_print_context"]

# The NACHA file of a payment run (core C5, ACH-02)
bank_file_generators = {"NACHA": "usa_compliance.us_banking.nacha.make_nacha_file"}
# Core C9: the meaning of the BAI2 type codes (SRC-BNK-06)
bai2_type_codes = ["usa_compliance.us_banking.statements.bai2_type_codes"]
# Core C6 holds a change of these Bank Account fields for approval, as it holds its own (DEC-099)
bank_detail_change_fields = ["us_account_type"]
# Core C7: a change of these company bank account fields after an approval needs a new approval,
# as the NACHA file reads them (DEC-113)
# The ACH state of party accounts changes when the NACHA file leaves, not when it is made (ACH-05)
bank_file_downloaded = ["usa_compliance.us_banking.ach.apply_marks_of_nacha_file"]
# Core C5: the ACH marks of a Bank File never change after the file is made; a prenote file and a
# Positive Pay file are checked again before each download, as core checks an order's file
bank_file_fixed_fields = ["us_ach_marks"]
bank_file_download_checks = ["usa_compliance.us_banking.ach.check_bank_file_before_download"]
payment_approval_hash_fields = {
	"Bank Account": [
		"us_routing_number",
		"us_account_type",
		"us_ach_company_id",
		"us_ach_company_name",
		"us_ach_immediate_destination",
		"us_ach_immediate_origin",
		"us_ach_destination_name",
		"us_ach_origin_name",
		"us_ach_balanced",
	]
}

scheduler_events = {
	"daily": [
		f"{PAYEE}.sanctions.refresh_list",
		f"{PAYEE}.doctype.w_9_request.w_9_request.expire_requests",
		f"{PAYEE}.payee_tax.alert_w8_expiry",
		"usa_compliance.us_banking.checks.remind_stop_payments",
		"usa_compliance.us_banking.positive_pay.make_scheduled_files",
		"usa_compliance.us_sales_tax.exemption.update_statuses",
		# MNT-12: anonymous health counters of a canary site (with consent only)
		"usa_compliance.maintenance.canary.send_counters",
	],
	"weekly_long": [f"{PAYEE}.sanctions.screen_all"],
}
doctype_js = {
	"Address": "public/js/address.js",
	"Company": ["public/js/company.js", "public/js/company_income_tax.js"],
	"Account": "public/js/account_tax_line.js",
	"Asset": "public/js/asset_tax.js",
	"Purchase Invoice": ["public/js/payee_strip.js", "public/js/use_tax_strip.js"],
	"Payment Entry": ["public/js/payee_strip.js", "public/js/form_8300_strip.js"],
	"Cheque": "public/js/cheque.js",
	"Bank Account": "public/js/bank_account.js",
	"Sales Invoice": "public/js/sales_tax_strip.js",
	"Supplier": "public/js/payee_form.js",
	"Shareholder": "public/js/payee_form.js",
}
doctype_list_js = {
	"Supplier": "public/js/payee_list.js",
	"Shareholder": "public/js/payee_list.js",
}

# The app's Home page (home.py): the due dates and the items that need attention (ST-05). The names
# are the app's own, so the ERPNext Accounting home does not show them.
usa_compliance_home_due_dates = [
	"usa_compliance.us_sales_tax.registration.home_due_dates",
	"usa_compliance.us_information_returns.form_8300.home_due_dates",
	"usa_compliance.federal_calendar.home_due_dates",
]
usa_compliance_home_attention = [
	"usa_compliance.us_sales_tax.registration.home_attention",
	"usa_compliance.us_information_returns.form_8300.home_attention",
]

# ST-01: the certificates of a customer on its form
override_doctype_dashboards = {"Customer": "usa_compliance.us_sales_tax.customer_dashboard.get_dashboard"}
