<script setup>
import { computed, ref, watch } from "vue";
import { Badge, Button, Combobox, Skeleton, TabButtons, useCall, useList } from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";

// Positive Pay (PP-01 to PP-03): the checks issued and voided since the last file of a bank
// account, the checks in the files made, and the files. A file is stored by core C5 (SHA-256) and
// only a Bank File Manager downloads it.

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);

const frappe = window.frappe;
const __ = window.__;
// Time for the download in the new tab before the page reloads its status
const RELOAD_DELAY_MS = 2 * 1000;
const TABS = [
	{ value: "next", label: __("Next File") },
	{ value: "sent", label: __("In a File") },
	{ value: "All", label: __("All") },
];

emit("title", __("Positive Pay"));
emit("actions", []);

const company = ref(props.query.company || frappe.defaults.get_user_default("Company") || null);
const bank_account = ref(props.query.bank_account || null);
const tab = ref("All");
const busy = ref(false);

const companies = useList({
	doctype: "Company",
	fields: ["name"],
	filters: { country: "United States" },
	limit: 500,
});
const company_options = computed(() => (companies.data || []).map((c) => c.name));

const state = useCall({
	url: "/api/v2/method/usa_compliance.us_banking.positive_pay.get_positive_pay",
	method: "GET",
	immediate: false,
	params: () => ({ company: company.value, bank_account: bank_account.value || "" }),
});
watch(
	[company, bank_account],
	() => {
		if (company.value) state.reload();
	},
	{ immediate: true }
);
watch(
	() => state.data,
	(data) => {
		if (data && !bank_account.value && data.bank_accounts?.length === 1)
			bank_account.value = data.bank_accounts[0];
	}
);

const data = computed(() => state.data);
const all_rows = computed(() => data.value?.rows || []);
const waiting = computed(() => all_rows.value.filter((r) => !r.file));
const counts = computed(() => ({
	issues: waiting.value.filter((r) => r.kind === "Issue").length,
	voids: waiting.value.filter((r) => r.kind === "Void").length,
	files: data.value?.files?.length || 0,
}));
const rows = computed(() =>
	all_rows.value.filter(
		(r) => tab.value === "All" || (tab.value === "next" ? !r.file : Boolean(r.file))
	)
);
const tab_options = computed(() =>
	TABS.map((t) => {
		const n =
			t.value === "All"
				? all_rows.value.length
				: t.value === "next"
				? waiting.value.length
				: all_rows.value.length - waiting.value.length;
		return { value: t.value, label: `${t.label} ${n}` };
	})
);
const make_reason = computed(() => {
	if (!data.value?.can_make) return __("An Accounts Manager makes the Positive Pay file.");
	if (!data.value?.template)
		return __("Set the Positive Pay Template of the bank account first.");
	if (!waiting.value.length) return __("No check was issued or voided since the last file.");
	return "";
});

const money = (value) => window.format_currency(value);

function make_file() {
	frappe.confirm(
		__(
			"Make the next Positive Pay file with {0} issued and {1} voided checks? A check in a file is not sent again.",
			[counts.value.issues, counts.value.voids]
		),
		() => {
			busy.value = true;
			frappe
				.xcall("usa_compliance.us_banking.positive_pay.make_positive_pay_file", {
					bank_account: bank_account.value,
				})
				.then((name) => {
					frappe.ui.toast({
						message: __(
							"Positive Pay file {0} made. Download it and send it to the bank.",
							[name]
						),
						type: "success",
					});
					tab.value = "All";
					state.reload();
				})
				.finally(() => (busy.value = false));
		}
	);
}

function download(file) {
	window.open_url_post(
		"/api/method/erpnext.accounts.doctype.bank_file.bank_file.download_bank_file",
		{ name: file.bank_file },
		true
	);
	setTimeout(() => state.reload(), RELOAD_DELAY_MS);
}

function edit_bank_account() {
	frappe.set_route("Form", "Bank Account", bank_account.value);
}
// UX-06: the colour of a status from the one lookup of the app
const pill = (state) => ((frappe.boot.usa_compliance || {}).status || {})[state] || "gray";
</script>

<template>
	<div class="us-positive-pay h-full overflow-y-auto flex flex-col gap-4 p-4 text-ink-gray-8">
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
					:placeholder="__('Bank Account')"
				/>
			</div>
			<div class="ml-auto">
				<Button
					variant="solid"
					theme="gray"
					:label="__('Create Next File')"
					:loading="busy"
					:disabled="Boolean(make_reason) || !bank_account"
					:tooltip="make_reason"
					@click="make_file"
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
			v-else-if="state.loading && !data"
			data-state="loading"
			aria-busy="true"
			class="us-positive-pay-cards grid grid-cols-3 gap-4"
		>
			<div
				v-for="i in 3"
				:key="i"
				class="rounded-6 border border-outline-gray-1 bg-surface-base p-4"
			>
				<Skeleton class="h-4 w-24" />
				<Skeleton class="mt-2 h-6 w-12" />
			</div>
		</div>

		<div
			v-else-if="state.error"
			data-state="error"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{
				__(
					"Positive Pay could not load. Reload the page; if it fails again, check the Error Log."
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
					"Positive Pay is for a company in the United States, with Checks turned on in USA Compliance Settings."
				)
			}}
		</div>

		<template v-else-if="data">
			<div
				v-if="!bank_account"
				data-empty="bank"
				class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
			>
				{{ __("Select the bank account whose checks the bank verifies.") }}
			</div>
			<template v-else>
				<div
					v-if="!data.template"
					data-note="template"
					class="flex flex-wrap items-center gap-3 rounded-6 border border-outline-gray-1 p-3 text-sm text-ink-gray-7"
				>
					<span>{{
						__(
							"This bank account has no Positive Pay Template. Pick the layout of your bank on the bank account."
						)
					}}</span>
					<Button :label="__('Open Bank Account')" @click="edit_bank_account" />
				</div>

				<div class="us-positive-pay-cards grid grid-cols-3 gap-4">
					<Button
						variant="outline"
						class="!h-auto !flex-col !items-start !justify-start !gap-0 !p-4 text-left"
						data-card="issues"
						@click="tab = 'next'"
					>
						<div class="text-sm text-ink-gray-5">{{ __("Issued, Waiting") }}</div>
						<div class="mt-1 text-2xl font-semibold tabular-nums text-ink-gray-9">
							{{ counts.issues }}
						</div>
					</Button>
					<Button
						variant="outline"
						class="!h-auto !flex-col !items-start !justify-start !gap-0 !p-4 text-left"
						data-card="voids"
						@click="tab = 'next'"
					>
						<div class="text-sm text-ink-gray-5">{{ __("Voided, Waiting") }}</div>
						<div class="mt-1 text-2xl font-semibold tabular-nums text-ink-gray-9">
							{{ counts.voids }}
						</div>
					</Button>
					<Button
						variant="outline"
						class="!h-auto !flex-col !items-start !justify-start !gap-0 !p-4 text-left"
						data-card="files"
						@click="tab = 'sent'"
					>
						<div class="text-sm text-ink-gray-5">{{ __("Files Made") }}</div>
						<div class="mt-1 text-2xl font-semibold tabular-nums text-ink-gray-9">
							{{ counts.files }}
						</div>
					</Button>
				</div>

				<TabButtons v-model="tab" :options="tab_options" />

				<p
					v-if="make_reason && data.template"
					data-disabled-reason="make_file"
					class="text-p-sm text-ink-gray-5"
				>
					{{ make_reason }}
				</p>

				<div
					v-if="!rows.length"
					data-empty="tab"
					class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
				>
					{{
						tab === "next"
							? __(
									"No check waits for a file. An issued or voided check shows here."
							  )
							: __("No check in this tab.")
					}}
				</div>
				<List
					v-else
					data-checks
					:columns="['7rem', 'minmax(0,1fr)', '8rem', '8rem', '8rem', '10rem']"
					:row-height="44"
				>
					<ListHeader>
						<ListHeaderCell>{{ __("Check no.") }}</ListHeaderCell>
						<ListHeaderCell>{{ __("Payee") }}</ListHeaderCell>
						<ListHeaderCell>{{ __("Date") }}</ListHeaderCell>
						<ListHeaderCell class="justify-end">{{ __("Amount") }}</ListHeaderCell>
						<ListHeaderCell>{{ __("Issued or Voided") }}</ListHeaderCell>
						<ListHeaderCell>{{ __("Sent in File") }}</ListHeaderCell>
					</ListHeader>
					<ListRows
						:items="rows"
						:row-key="(r) => `${r.cheque}|${r.kind}|${r.file || ''}`"
					>
						<template #default="{ item }">
							<ListRow
								:on-click="() => frappe.set_route('Form', 'Cheque', item.cheque)"
							>
								<ListCell class="tabular-nums">{{ item.cheque_no }}</ListCell>
								<ListCell class="truncate">{{ item.payee }}</ListCell>
								<ListCell class="text-ink-gray-7">{{
									frappe.datetime.str_to_user(item.cheque_date)
								}}</ListCell>
								<ListCell class="justify-end tabular-nums text-ink-gray-7">
									{{ money(item.amount) }}
								</ListCell>
								<ListCell
									><Badge :label="__(item.kind)" :theme="pill(item.kind)"
								/></ListCell>
								<ListCell class="truncate text-ink-gray-7">
									{{ item.file || __("Next File") }}
								</ListCell>
							</ListRow>
						</template>
					</ListRows>
				</List>

				<div v-if="data.files.length" class="flex flex-col gap-2" data-files>
					<h3 class="text-base font-medium text-ink-gray-8">{{ __("Files") }}</h3>
					<div
						v-for="file in data.files"
						:key="file.name"
						class="flex flex-wrap items-center gap-3 rounded-6 border border-outline-gray-1 px-3 py-2 text-sm"
					>
						<span class="font-medium">{{
							__("Made {0}", [frappe.datetime.str_to_user(file.creation)])
						}}</span>
						<span class="tabular-nums text-ink-gray-4">{{ file.name }}</span>
						<span class="text-ink-gray-5">
							{{
								__("{0} issues, {1} voids, {2}", [
									file.issue_count,
									file.void_count,
									money(file.total_amount),
								])
							}}
						</span>
						<Badge
							:label="__(file.status || 'Created')"
							:theme="pill(file.status || 'Created')"
						/>
						<Button
							class="ml-auto"
							:label="__('Download')"
							:disabled="!data.can_download"
							:tooltip="
								data.can_download ? '' : __('A Bank File Manager downloads files.')
							"
							@click="download(file)"
						/>
					</div>
				</div>
			</template>
		</template>
	</div>
</template>
