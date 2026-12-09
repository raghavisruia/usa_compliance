<script setup>
import { computed, ref, watch } from "vue";
import { Badge, Button, Combobox, Skeleton, TabButtons, useCall, useList } from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";

// Payment runs (ACH-02, SEC-02, SEC-03): the Payment Orders of a company by state, their approval
// (core C7), the red flags of the app, and the bank file of core C5.

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);

const frappe = window.frappe;
const __ = window.__;
// Time for the download in the new tab before the page reloads its status
const RELOAD_DELAY_MS = 2 * 1000;
const ORDER = "erpnext.accounts.doctype.payment_order.payment_order.";
const TABS = [
	{ value: "Needs approval", label: __("Needs Approval") },
	{ value: "Ready", label: __("Ready for a File") },
	{ value: "File made", label: __("File Made") },
	{ value: "Draft", label: __("Draft") },
	{ value: "All", label: __("All") },
];

emit("title", __("Payment Runs"));
emit("actions", []);

const company = ref(props.query.company || frappe.defaults.get_user_default("Company") || null);
const bank_account = ref(props.query.bank_account || null);
const tab = ref("All");
// The first row of the page that the server sends (it sends page_length rows at a time)
const start = ref(0);
const selection = ref([]);
const busy = ref(false);

const companies = useList({
	doctype: "Company",
	fields: ["name"],
	filters: { country: "United States" },
	limit: 500,
});
const company_options = computed(() => (companies.data || []).map((c) => c.name));

const runs = useCall({
	url: "/api/v2/method/usa_compliance.us_banking.controls.get_payment_runs",
	method: "GET",
	immediate: false,
	params: () => ({
		company: company.value,
		bank_account: bank_account.value || "",
		state: tab.value,
		start: start.value,
	}),
});
watch(
	[company, bank_account, tab],
	() => {
		// A new filter or tab starts at its first page
		if (start.value) start.value = 0;
		else if (company.value) runs.reload();
	},
	{ immediate: true }
);
watch(start, () => {
	if (company.value) runs.reload();
});

const data = computed(() => runs.data);
// The server sends one page of the runs of the tab, with the count of each state
const all_rows = computed(() => data.value?.rows || []);
const counts = computed(() => data.value?.counts || {});
const total = computed(() => data.value?.total || 0);
const rows = computed(() =>
	all_rows.value.filter((r) => tab.value === "All" || r.state === tab.value)
);
const matching = computed(() => data.value?.matching || 0);
const page_length = computed(() => data.value?.page_length || all_rows.value.length);
const has_pages = computed(() => matching.value > page_length.value);
const page_end = computed(() => start.value + all_rows.value.length);

function previous_page() {
	start.value = Math.max(start.value - page_length.value, 0);
}

function next_page() {
	start.value += page_length.value;
}
const tab_options = computed(() =>
	TABS.map((t) => ({
		value: t.value,
		label: `${t.label} ${t.value === "All" ? total.value : counts.value[t.value] || 0}`,
	}))
);
const selected = computed(() => all_rows.value.filter((r) => selection.value.includes(r.name)));
const can_approve = computed(
	() => selected.value.length > 0 && selected.value.every((r) => r.approval.can_approve)
);
const can_make = computed(
	() =>
		data.value?.can_make_file &&
		selected.value.length > 0 &&
		selected.value.every(
			(r) =>
				(r.state === "Ready" || (r.file_stale && !r.needs_approval)) &&
				!r.flags.some((f) => f.blocks)
		)
);
const can_download = computed(
	() => data.value?.can_download && selected.value.length === 1 && selected.value[0].bank_file
);
const make_reason = computed(() => {
	if (!data.value?.can_make_file) return __("A Bank File Manager makes the bank file.");
	if (!selected.value.length)
		return __("Select the runs that are ready to make their bank file.");
	return can_make.value
		? ""
		: __(
				"Only a submitted, approved run with no hold gets a file, or a run whose file holds old bank details."
		  );
});

const download_reason = computed(() => {
	if (!data.value || can_download.value) return "";
	if (!data.value.can_download) return __("A Bank File Manager downloads files.");
	if (selected.value.length !== 1) return __("Select one run to download its bank file.");
	return __("This run has no bank file yet. Make the bank file first.");
});
const approve_reason = computed(() => {
	if (!data.value || can_approve.value) return "";
	if (!selected.value.length) return __("Select the runs that need approval.");
	return selected.value.find((r) => !r.approval.can_approve)?.approval.reason || "";
});

watch(rows, () => {
	selection.value = selection.value.filter((name) =>
		all_rows.value.some((r) => r.name === name)
	);
});

const money = (value) => window.format_currency(value);

async function run_each(method, names, done) {
	busy.value = true;
	let ok = 0;
	try {
		for (const name of names) {
			await frappe.xcall(method, name);
			ok += 1;
		}
	} finally {
		busy.value = false;
		if (ok) frappe.ui.toast({ message: done(ok), type: "success" });
		selection.value = [];
		runs.reload();
	}
}

function approve() {
	const chosen = selected.value;
	const names = chosen.map((r) => r.name);
	const amount = chosen.reduce((sum, r) => sum + (r.amount || 0), 0);
	const payments = chosen.reduce((sum, r) => sum + (r.payments || 0), 0);
	frappe.confirm(
		__(
			"Approve {0} payment runs with {1} payments for a total of {2}? The approval stays only while what they pay does not change.",
			[names.length, payments, money(amount)]
		),
		() =>
			run_each(
				ORDER + "approve_payment_order",
				names.map((name) => ({ name })),
				(n) => __("{0} runs approved.", [n])
			)
	);
}

function make_files() {
	const chosen = selected.value;
	const flags = chosen.reduce((n, r) => n + r.flags.length, 0);
	const message = flags
		? __("Make the bank files of {0} runs? They have {1} red flags: check them first.", [
				chosen.length,
				flags,
		  ])
		: __("Make the bank files of {0} runs?", [chosen.length]);
	frappe.confirm(message, () =>
		run_each(
			ORDER + "make_bank_file",
			chosen.map((r) => ({ payment_order: r.name })),
			(n) => __("{0} bank files made. Download each and send it to the bank.", [n])
		)
	);
}

function download() {
	window.open_url_post(
		"/api/method/erpnext.accounts.doctype.bank_file.bank_file.download_bank_file",
		{ name: selected.value[0].bank_file },
		true
	);
	setTimeout(() => runs.reload(), RELOAD_DELAY_MS);
}

function open_order(item) {
	frappe.set_route("Form", "Payment Order", item.name);
}

function open_due_bills() {
	frappe.set_route("List", "Purchase Invoice", {
		company: company.value,
		docstatus: 1,
		outstanding_amount: [">", 0],
	});
}

function new_run() {
	frappe.new_doc("Payment Order", {
		company: company.value,
		payment_order_type: "Payment Entry",
	});
}
// UX-06: the colour of a status from the one lookup of the app
const pill = (state) => ((frappe.boot.usa_compliance || {}).status || {})[state] || "gray";
</script>

<template>
	<div class="us-payment-runs h-full overflow-y-auto flex flex-col gap-4 p-4 text-ink-gray-8">
		<div class="flex flex-wrap items-end gap-3">
			<div class="w-56">
				<Combobox
					v-model="company"
					:options="company_options"
					:loading="companies.loading"
					:label="__('Company')"
					:placeholder="__('Company')"
				/>
			</div>
			<div class="w-56">
				<Combobox
					v-model="bank_account"
					:options="data?.bank_accounts || []"
					:label="__('Bank Account')"
					:placeholder="__('All Bank Accounts')"
				/>
			</div>
			<div class="ml-auto flex flex-wrap gap-2">
				<Button :label="__('New Payment Run')" @click="new_run" />
				<Button
					:label="__('Download File')"
					:disabled="!can_download"
					:tooltip="download_reason"
					@click="download"
				/>
				<Button
					:label="__('Approve')"
					:disabled="!can_approve || busy"
					:tooltip="approve_reason"
					@click="approve"
				/>
				<Button
					variant="solid"
					theme="gray"
					:label="__('Make Bank File')"
					:loading="busy"
					:disabled="!can_make"
					:tooltip="make_reason"
					@click="make_files"
				/>
			</div>
		</div>

		<div
			v-if="!company"
			data-state="filters"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{ __("Select a company.") }}
		</div>

		<div
			v-else-if="runs.loading && !data"
			data-state="loading"
			aria-busy="true"
			class="us-payment-runs-cards grid grid-cols-2 gap-4 md:grid-cols-4"
		>
			<div
				v-for="t in TABS.slice(0, 4)"
				:key="t.value"
				class="rounded-6 border border-outline-gray-1 bg-surface-base p-4"
			>
				<div class="text-sm text-ink-gray-5">{{ t.label }}</div>
				<Skeleton class="mt-2 h-6 w-12" />
			</div>
		</div>

		<div
			v-else-if="runs.error"
			data-state="error"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{
				__(
					"The payment runs could not load. Reload the page; if it fails again, check the Error Log."
				)
			}}
		</div>

		<div
			v-else-if="data && !data.applies"
			data-state="scope"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{
				__(
					"Payment runs by ACH are for a company in the United States, with ACH turned on in USA Compliance Settings."
				)
			}}
		</div>

		<template v-else-if="data">
			<div class="us-payment-runs-cards grid grid-cols-2 gap-4 md:grid-cols-4">
				<Button
					v-for="t in TABS.slice(0, 4)"
					:key="t.value"
					variant="outline"
					class="!h-auto !flex-col !items-start !justify-start !gap-0 !p-4 text-left"
					:data-card="t.value"
					@click="tab = t.value"
				>
					<div class="text-sm text-ink-gray-5">{{ t.label }}</div>
					<div class="mt-1 text-2xl font-semibold tabular-nums text-ink-gray-9">
						{{ counts[t.value] || 0 }}
					</div>
				</Button>
			</div>

			<TabButtons v-model="tab" :options="tab_options" />

			<p
				v-if="total && make_reason"
				data-disabled-reason="make_bank_file"
				class="text-p-sm text-ink-gray-5"
			>
				{{ make_reason }}
			</p>

			<div v-if="data.not_sorted" data-not-sorted class="text-p-sm text-ink-gray-5">
				{{
					__(
						"Needs Approval and Ready count the latest {0} submitted runs without a file. {1} older runs are only in All: approve or cancel them, or filter by bank account.",
						[data.live_limit, data.not_sorted]
					)
				}}
			</div>

			<div
				v-if="!total"
				data-empty="runs"
				class="flex flex-col items-center gap-3 px-3 py-10 text-center"
			>
				<p class="text-p-sm text-ink-gray-5">
					{{
						__(
							"No payment run yet. Submit the payments by ACH, then add them to a new payment run."
						)
					}}
				</p>
				<Button :label="__('Open Due Bills')" @click="open_due_bills" />
			</div>
			<div
				v-else-if="!rows.length"
				data-empty="tab"
				class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
			>
				{{ __("No payment run in this tab.") }}
			</div>
			<List
				v-else
				data-runs
				:columns="['9rem', '7rem', 'minmax(0,1fr)', '8rem', '9rem', 'minmax(0,1.5fr)']"
				:row-height="56"
				selectable
				v-model:selection="selection"
			>
				<ListHeader>
					<ListHeaderCell>{{ __("Run") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Date") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Bank Account") }}</ListHeaderCell>
					<ListHeaderCell class="justify-end">{{ __("Amount") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("State") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Approval and Flags") }}</ListHeaderCell>
				</ListHeader>
				<ListRows :items="rows">
					<template #default="{ item }">
						<ListRow :value="item.name" :on-click="() => open_order(item)">
							<ListCell class="truncate">{{ item.name }}</ListCell>
							<ListCell class="text-ink-gray-7">{{
								frappe.datetime.str_to_user(item.posting_date)
							}}</ListCell>
							<ListCell class="truncate text-ink-gray-7">{{
								item.bank_account
							}}</ListCell>
							<ListCell class="justify-end tabular-nums text-ink-gray-7">
								{{ money(item.amount) }}
							</ListCell>
							<ListCell>
								<Badge :label="__(item.state)" :theme="pill(item.state)" />
							</ListCell>
							<ListCell class="flex-col items-start gap-0.5 text-sm">
								<span class="truncate text-ink-gray-5" data-approval-hint>
									{{ item.approval.reason || item.approval.text }}
								</span>
								<span
									v-if="item.file_stale"
									class="truncate text-ink-red-6"
									data-flag="file_stale"
								>
									{{
										__(
											"The bank details changed after the file was made. Make the bank file again."
										)
									}}
								</span>
								<span
									v-for="(f, i) in item.flags"
									:key="i"
									class="truncate"
									:class="f.blocks ? 'text-ink-red-6' : 'text-ink-amber-7'"
									:data-flag="f.kind"
								>
									{{ f.message }}
								</span>
							</ListCell>
						</ListRow>
					</template>
				</ListRows>
			</List>
			<div v-if="has_pages" data-pages class="flex items-center gap-2">
				<span class="text-p-sm text-ink-gray-5">
					{{ __("Runs {0} to {1} of {2}", [start + 1, page_end, matching]) }}
				</span>
				<Button
					:label="__('Previous')"
					:disabled="start === 0 || runs.loading"
					@click="previous_page"
				/>
				<Button
					:label="__('Next')"
					:disabled="page_end >= matching || runs.loading"
					@click="next_page"
				/>
			</div>
		</template>
	</div>
</template>
