<script setup>
import { computed, ref, watch } from "vue";
import {
	Badge,
	Button,
	Combobox,
	FormControl,
	Skeleton,
	TabButtons,
	useCall,
	useList,
} from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";

// The 1099 workbench (INF-07): the forms of one company and tax year by status, the phase of
// the year, and the actions lock and export.

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);

const frappe = window.frappe;
const __ = window.__;
const BASE = "usa_compliance.us_information_returns.";

const TABS = [
	{ value: "Exception", label: __("Exceptions") },
	{ value: "Ready", label: __("Ready") },
	{ value: "Below threshold", label: __("Below Threshold") },
	{ value: "Excluded", label: __("Excluded") },
	{ value: "All", label: __("All") },
];
// UX-06: the colour of a status from the one lookup of the app
const pill = (state) => ((frappe.boot.usa_compliance || {}).status || {})[state] || "gray";

const company = ref(props.query.company || frappe.defaults.get_user_default("Company") || null);
const tax_year = ref(Number(props.query.tax_year) || new Date().getFullYear() - 1);
// Opens on All, so a user who looks for one payee finds it (frappe-app-ux).
const tab = ref("All");

// The 1099 forms are for US companies only (DEC-052).
const companies = useList({
	doctype: "Company",
	fields: ["name"],
	filters: { country: "United States" },
	limit: 500,
});
const company_options = computed(() => (companies.data || []).map((c) => c.name));

// A tax year has four digits: the page waits while the user types it.
const ready = computed(() =>
	Boolean(company.value && /^\d{4}$/.test(String(tax_year.value || "")))
);
const workbench = useCall({
	url: "/api/v2/method/" + BASE + "page.1099_workbench.1099_workbench.get_workbench",
	method: "GET",
	immediate: false,
	params: () => ({ company: company.value, tax_year: tax_year.value }),
});
watch(
	[company, tax_year],
	() => {
		if (ready.value) workbench.reload();
	},
	{ immediate: true }
);

const data = computed(() => workbench.data);
const rows = computed(() =>
	(data.value?.rows || []).filter((r) => tab.value === "All" || r.status === tab.value)
);
// A Filed year still takes a late form; the lock adds only the forms not locked yet.
const new_ready = computed(
	() => (data.value?.rows || []).filter((r) => r.status === "Ready" && !r.record).length
);
// A lock also refreshes the unused or rejected forms that the books changed, and withdraws the
// forms that the books no longer support
const pending = computed(() => data.value?.pending || 0);
const can_lock = computed(
	() => data.value?.can_file && (new_ready.value > 0 || pending.value > 0)
);
const tab_options = computed(() =>
	TABS.map((t) => ({
		value: t.value,
		label: `${t.label} ${
			t.value === "All" ? data.value?.rows.length || 0 : data.value?.counts[t.value] || 0
		}`,
	}))
);
const can_export = computed(() => data.value?.can_file && data.value.phase !== "Preparing");
// Where the year stands, in words: a Filing Year is Preparing, Locked or Filed
const phase_text = computed(() => {
	const phase = data.value?.phase;
	if (phase === "Locked") return __("The forms of {0} are locked for filing.", [tax_year.value]);
	if (phase === "Filed") return __("The forms of {0} are filed.", [tax_year.value]);
	return __("The forms of {0} are not locked yet: lock them to file.", [tax_year.value]);
});

emit("title", __("1099 Workbench"));
emit("actions", []);

const money = (value) => window.format_currency(value);

function lock() {
	const c = data.value.counts;
	frappe.confirm(
		__(
			"Lock {0} new forms and update {1} forms that the books changed? {2} exceptions stay out until you fix them; a form that is filed or furnished does not change.",
			[new_ready.value, pending.value, c.Exception]
		),
		() =>
			frappe
				.xcall(BASE + "filing.lock_year", {
					company: company.value,
					tax_year: tax_year.value,
				})
				.then((r) => {
					frappe.ui.toast({
						message: __("{0} forms locked or updated, {1} withdrawn or removed.", [
							r.added,
							r.removed,
						]),
						type: "success",
					});
					workbench.reload();
				})
	);
}

function export_1042s() {
	frappe
		.xcall(BASE + "form_1042s.export_csv", {
			company: company.value,
			tax_year: tax_year.value,
		})
		.then(() => {
			frappe.ui.toast({
				message: __("The 1042-S CSV file is attached to the 1099 filing year {0}.", [
					tax_year.value,
				]),
				type: "success",
			});
			workbench.reload();
		});
}

// A locked form opens its record; an exception opens the payee record where the fix is made.
function open_record(item) {
	if (item.record) frappe.set_route("Form", "US 1099 Form Record", item.record);
	else if (item.profile) frappe.set_route("Form", "Payee Tax Profile", item.profile);
	else frappe.set_route("Form", "Supplier", item.party);
}

function export_csv() {
	frappe.prompt(
		{
			fieldname: "form",
			fieldtype: "Select",
			label: __("Form"),
			options: ["1099-NEC", "1099-MISC", "1099-INT"],
			reqd: 1,
			default: "1099-NEC",
		},
		({ form }) =>
			frappe
				.xcall(BASE + "filing.export_iris_csv", {
					company: company.value,
					tax_year: tax_year.value,
					form,
				})
				.then((made) => {
					frappe.ui.toast({
						message: __(
							"{0} IRIS submissions made. Open each to download its CSV file.",
							[made.length]
						),
						type: "info",
					});
					frappe.set_route("List", "IRIS Submission", { tax_year: tax_year.value });
				}),
		__("Export IRIS CSV"),
		__("Export")
	);
}
</script>

<template>
	<div class="us-1099 h-full overflow-y-auto flex flex-col gap-4 p-4 text-ink-gray-8">
		<div class="flex flex-wrap items-end gap-3">
			<div class="w-64">
				<Combobox
					v-model="company"
					:options="company_options"
					:loading="companies.loading"
					:placeholder="__('Company')"
					:label="__('Company')"
				/>
			</div>
			<div class="w-32">
				<FormControl v-model="tax_year" type="number" :label="__('Tax Year')" />
			</div>
			<div class="ml-auto flex gap-2">
				<Button
					v-if="data?.can_file && data.has_1042s"
					:label="__('Export 1042-S CSV')"
					@click="export_1042s"
				/>
				<Button v-if="can_export" :label="__('Export IRIS CSV')" @click="export_csv" />
				<Button
					v-if="can_lock"
					variant="solid"
					theme="gray"
					:label="__('Lock Forms')"
					@click="lock"
				/>
			</div>
		</div>

		<div
			v-if="!ready"
			data-state="filters"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{ __("Select a company and a tax year.") }}
		</div>

		<div
			v-else-if="workbench.loading && !data"
			class="us-1099-cards grid grid-cols-2 gap-4 md:grid-cols-4"
			data-state="loading"
			aria-busy="true"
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
			v-else-if="workbench.error"
			data-state="error"
			class="flex flex-col items-center gap-3 py-16 text-center"
		>
			<div class="rounded-full bg-surface-gray-2 p-3 text-ink-gray-5">
				<span class="lucide-triangle-alert size-6" aria-hidden="true" />
			</div>
			<p class="text-base text-ink-gray-7">{{ __("The workbench could not load.") }}</p>
			<p class="text-sm text-ink-gray-5">
				{{ __("Reload the page; if it fails again, check the Error Log.") }}
			</p>
		</div>

		<div
			v-else-if="data && !data.applies"
			data-state="scope"
			class="flex flex-col items-center gap-3 py-16 text-center"
		>
			<div class="rounded-full bg-surface-gray-2 p-3 text-ink-gray-5">
				<span class="lucide-building-2 size-6" aria-hidden="true" />
			</div>
			<p class="text-base text-ink-gray-7">
				{{ __("The 1099 forms are for a company in the United States.") }}
			</p>
			<p class="text-sm text-ink-gray-5">
				{{
					__("Turn on the payee tax area in USA Compliance Settings for such a company.")
				}}
			</p>
		</div>

		<template v-else-if="data">
			<p v-if="!data.can_file" class="text-sm text-ink-gray-5" data-note="tax-manager">
				{{ __("A Tax Manager locks the forms and exports the IRS files.") }}
			</p>
			<p class="text-sm text-ink-gray-5" :data-phase="data.phase">
				{{ phase_text }}
				{{
					__(
						"To file through IRIS the company needs its own IRIS TCC. Publication 1099 says the IRS processes a typical application within {0} business days, so apply early.",
						[data.tcc_business_days]
					)
				}}
			</p>

			<div class="us-1099-cards grid grid-cols-2 gap-4 md:grid-cols-4">
				<div
					v-for="t in TABS.slice(0, 4)"
					:key="t.value"
					class="rounded-6 border border-outline-gray-1 bg-surface-base p-4"
				>
					<div class="text-sm text-ink-gray-5">{{ t.label }}</div>
					<div class="mt-1 text-2xl font-semibold tabular-nums text-ink-gray-9">
						{{ data.counts[t.value] }}
					</div>
				</div>
			</div>

			<TabButtons v-model="tab" :options="tab_options" />

			<div
				v-if="!rows.length"
				data-empty="tab"
				class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
			>
				{{ __("No payee in this tab.") }}
			</div>
			<List
				v-else
				:columns="[
					'minmax(0,1fr)',
					'7rem',
					'8rem',
					'8rem',
					'8rem',
					'9rem',
					'minmax(0,1fr)',
				]"
				:row-height="44"
			>
				<ListHeader>
					<ListHeaderCell>{{ __("Payee") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Form") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("TIN") }}</ListHeaderCell>
					<ListHeaderCell class="justify-end">{{ __("Amount") }}</ListHeaderCell>
					<ListHeaderCell class="justify-end">{{ __("Withheld") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Status") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Reason") }}</ListHeaderCell>
				</ListHeader>
				<ListRows :items="rows" :row-key="(r) => `${r.party}|${r.form}`">
					<template #default="{ item }">
						<ListRow :on-click="() => open_record(item)">
							<ListCell class="truncate">{{ item.legal_name }}</ListCell>
							<ListCell class="text-ink-gray-7">{{ item.form }}</ListCell>
							<ListCell class="tabular-nums text-ink-gray-7">{{
								item.tin_masked
							}}</ListCell>
							<ListCell class="justify-end tabular-nums text-ink-gray-7">
								{{ money(item.total) }}
							</ListCell>
							<ListCell class="justify-end tabular-nums text-ink-gray-7">
								{{ money(item.withheld) }}
							</ListCell>
							<ListCell>
								<Badge
									:label="__(item.record_status || item.status)"
									:theme="pill(item.record_status || item.status)"
								/>
							</ListCell>
							<ListCell class="truncate text-sm text-ink-gray-5">{{
								item.reason
							}}</ListCell>
						</ListRow>
					</template>
				</ListRows>
			</List>
		</template>
	</div>
</template>
