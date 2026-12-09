<script setup>
import { computed, ref, watch } from "vue";
import {
	Badge,
	Button,
	Combobox,
	DatePicker,
	Dialog,
	TabButtons,
	useCall,
	useList,
} from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";

// Tax lines (TAX-03 to TAX-05): the trial balance by the lines of the company's federal return, on
// the accrual or the cash basis, the accounts with no line, and the cash basis exceptions.
const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);
const frappe = window.frappe;
const __ = window.__;
const METHOD = "usa_compliance.us_income_tax.tax_lines.";
emit("title", __("Tax Lines"));
emit("actions", []);

// The current fiscal year of the site, else the calendar year
const fiscal =
	(window.erpnext &&
		erpnext.utils &&
		erpnext.utils.get_fiscal_year(frappe.datetime.get_today(), true)) ||
	[];
const year = new Date().getFullYear();
const company = ref(props.query.company || frappe.defaults.get_user_default("Company") || null);
const from_date = ref(props.query.from_date || fiscal[1] || `${year}-01-01`);
const to_date = ref(props.query.to_date || fiscal[2] || `${year}-12-31`);
const basis = ref(props.query.basis || "Accrual");
const tab = ref("lines");
const open_line = ref(null);
const saving = ref("");

const companies = useList({
	doctype: "Company",
	fields: ["name"],
	filters: { country: "United States" },
	limit: 500,
});
const company_options = computed(() => (companies.data || []).map((c) => c.name));

const balance = useCall({
	url: "/api/v2/method/" + METHOD + "get_tax_line_trial_balance",
	method: "GET",
	immediate: false,
	params: () => ({
		company: company.value,
		from_date: from_date.value,
		to_date: to_date.value,
		basis: basis.value,
	}),
});
// The Exceptions tab is a tab of the cash basis only
watch(basis, (value) => {
	if (value !== "Cash" && tab.value === "exceptions") tab.value = "lines";
});
watch(
	[company, from_date, to_date, basis],
	() => {
		if (company.value && from_date.value && to_date.value) balance.reload();
	},
	{ immediate: true }
);
const data = computed(() => balance.data || {});
const lines = computed(() => data.value.lines || []);
const unmapped = computed(() => data.value.unmapped || []);
const exceptions = computed(() => data.value.exceptions || []);
const tab_options = computed(() => [
	{ value: "lines", label: `${__("By Tax Line")} ${lines.value.length}` },
	{ value: "unmapped", label: `${__("Unmapped Accounts")} ${unmapped.value.length}` },
	...(basis.value === "Cash"
		? [{ value: "exceptions", label: `${__("Exceptions")} ${exceptions.value.length}` }]
		: []),
]);
// The page opens where the work is: the unmapped accounts when no line has a balance yet
let tab_settled = false;
watch(
	() => balance.data,
	(value) => {
		if (tab_settled || !value) return;
		tab_settled = true;
		if (!lines.value.length && unmapped.value.length) tab.value = "unmapped";
	}
);
watch(company, () => {
	tab_settled = false;
});
function set_classification() {
	frappe.set_route("Form", "Company", company.value);
}
const basis_options = [
	{ value: "Accrual", label: __("Accrual") },
	{ value: "Cash", label: __("Cash") },
];
const money = (value) => window.format_currency(value);

function export_csv() {
	const args = new URLSearchParams({
		company: company.value,
		from_date: from_date.value,
		to_date: to_date.value,
		basis: basis.value,
	});
	window.open(`/api/method/${METHOD}export_tax_line_trial_balance?${args}`);
}

async function map(account, tax_line) {
	if (!tax_line) return;
	saving.value = account;
	try {
		await frappe.xcall(METHOD + "set_account_tax_line", { account, tax_line });
		frappe.ui.toast({ message: __("{0} maps to {1}.", [account, tax_line]), type: "success" });
		balance.reload();
	} finally {
		saving.value = "";
	}
}
</script>

<template>
	<div class="us-tax-lines h-full overflow-y-auto flex flex-col gap-4 p-4 text-ink-gray-8">
		<div class="flex flex-wrap items-end gap-3">
			<div class="w-56">
				<Combobox
					v-model="company"
					:options="company_options"
					:label="__('Company')"
					:placeholder="__('Company')"
				/>
			</div>
			<div class="w-40"><DatePicker v-model="from_date" :label="__('From')" /></div>
			<div class="w-40"><DatePicker v-model="to_date" :label="__('To')" /></div>
			<TabButtons v-model="basis" :options="basis_options" />
			<div class="ml-auto">
				<Button
					:label="__('Export CSV')"
					:disabled="!company"
					:tooltip="company ? '' : __('Select a company to export its tax lines.')"
					@click="export_csv"
				/>
			</div>
		</div>
		<div
			v-if="data.basis && !data.classification"
			data-note="classification"
			class="flex flex-wrap items-center gap-3 rounded-6 border border-outline-gray-1 p-3 text-p-sm text-ink-gray-7"
		>
			<span>{{
				__("Set the Tax Classification of the company to see the lines of its return.")
			}}</span>
			<Button :label="__('Set Tax Classification')" @click="set_classification" />
		</div>
		<div v-else-if="data.classification" class="text-p-sm text-ink-gray-5">
			{{
				__("{0}: the lines of its federal return, {1} basis.", [
					data.classification,
					__(data.basis),
				])
			}}
		</div>
		<TabButtons v-model="tab" :options="tab_options" />

		<div
			v-if="balance.loading"
			data-loading
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{ __("Loading the trial balance...") }}
		</div>
		<div
			v-else-if="balance.error"
			data-error
			class="px-3 py-10 text-center text-p-sm text-ink-red-4"
		>
			{{
				__("The trial balance could not load: {0}", [
					balance.error.message || balance.error,
				])
			}}
		</div>
		<template v-else-if="tab === 'lines'">
			<div
				v-if="!lines.length"
				data-empty="lines"
				class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
			>
				{{ __("No account with a tax line has a balance in this period.") }}
			</div>
			<List
				v-else
				data-lines
				:columns="['9rem', 'minmax(0,1fr)', '10rem', '9rem']"
				:row-height="44"
			>
				<ListHeader>
					<ListHeaderCell>{{ __("Line") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Caption") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Section") }}</ListHeaderCell>
					<ListHeaderCell class="justify-end">{{ __("Amount") }}</ListHeaderCell>
				</ListHeader>
				<ListRows :items="lines">
					<template #default="{ item }">
						<ListRow :value="item.tax_line" :on-click="() => (open_line = item)">
							<ListCell class="truncate">{{ item.tax_line }}</ListCell>
							<ListCell class="truncate text-ink-gray-7">{{
								item.caption
							}}</ListCell>
							<ListCell
								><Badge data-kind="label" :label="__(item.section)" theme="gray"
							/></ListCell>
							<ListCell class="justify-end tabular-nums">{{
								money(item.amount)
							}}</ListCell>
						</ListRow>
					</template>
				</ListRows>
			</List>
		</template>

		<template v-else-if="tab === 'unmapped'">
			<p
				v-if="unmapped.length && !data.can_map"
				data-disabled-reason="map"
				class="text-p-sm text-ink-gray-5"
			>
				{{ __("Your role cannot change the tax line of an account.") }}
			</p>
			<div
				v-if="!unmapped.length"
				data-empty="unmapped"
				class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
			>
				{{ __("Each account with a balance in this period has a tax line.") }}
			</div>
			<List
				v-else
				data-unmapped
				:columns="['minmax(0,1fr)', '8rem', '9rem', '20rem']"
				:row-height="52"
			>
				<ListHeader>
					<ListHeaderCell>{{ __("Account") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Type") }}</ListHeaderCell>
					<ListHeaderCell class="justify-end">{{ __("Balance") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Tax Line") }}</ListHeaderCell>
				</ListHeader>
				<ListRows :items="unmapped">
					<template #default="{ item }">
						<ListRow :value="item.account">
							<ListCell class="truncate">{{ item.account }}</ListCell>
							<ListCell class="text-ink-gray-7">{{ __(item.root_type) }}</ListCell>
							<ListCell class="justify-end tabular-nums">{{
								money(item.amount)
							}}</ListCell>
							<ListCell>
								<div class="w-full" @click.stop>
									<Combobox
										:options="data.line_options || []"
										:placeholder="__('Choose a Line')"
										:disabled="!data.can_map || saving === item.account"
										@update:modelValue="(value) => map(item.account, value)"
									/>
								</div>
							</ListCell>
						</ListRow>
					</template>
				</ListRows>
			</List>
		</template>

		<template v-else>
			<div
				v-if="!exceptions.length"
				data-empty="exceptions"
				class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
			>
				{{ __("The cash basis has no exceptions in this period.") }}
			</div>
			<List
				v-else
				data-exceptions
				:columns="['14rem', '8rem', '9rem', 'minmax(0,1fr)']"
				:row-height="44"
			>
				<ListHeader>
					<ListHeaderCell>{{ __("Voucher") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Date") }}</ListHeaderCell>
					<ListHeaderCell class="justify-end">{{ __("Amount") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Reason") }}</ListHeaderCell>
				</ListHeader>
				<ListRows :items="exceptions.map((e, n) => ({ ...e, key: n }))">
					<template #default="{ item }">
						<ListRow
							:value="item.key"
							:on-click="
								() =>
									item.voucher_type &&
									frappe.set_route('Form', item.voucher_type, item.voucher_no)
							"
						>
							<ListCell class="truncate">{{ item.voucher_no || "" }}</ListCell>
							<ListCell class="text-ink-gray-7">{{
								item.posting_date
									? frappe.datetime.str_to_user(item.posting_date)
									: ""
							}}</ListCell>
							<ListCell class="justify-end tabular-nums">{{
								item.amount !== undefined ? money(item.amount) : ""
							}}</ListCell>
							<ListCell class="truncate text-ink-gray-7">{{
								item.reason_label || __(item.reason || "")
							}}</ListCell>
						</ListRow>
					</template>
				</ListRows>
			</List>
		</template>

		<Dialog
			:model-value="!!open_line"
			:options="{ title: open_line ? `${open_line.tax_line} ${open_line.caption}` : '' }"
			@update:model-value="(v) => !v && (open_line = null)"
		>
			<template #body-content>
				<div v-if="open_line" class="flex flex-col gap-2">
					<div class="text-p-sm text-ink-gray-5">
						{{
							basis === "Cash"
								? __(
										"The General Ledger shows the accrual entries; the amounts here add the cash adjustments of the core."
								  )
								: __("The General Ledger shows the entries of each account.")
						}}
					</div>
					<div
						v-for="row in open_line.accounts"
						:key="row.account"
						class="flex items-center justify-between gap-3 text-p-sm"
					>
						<span v-if="row.is_account === false" class="truncate text-ink-gray-7">{{
							row.account
						}}</span>
						<a
							v-else
							class="truncate text-ink-gray-8 underline"
							:href="`/app/query-report/General Ledger?company=${encodeURIComponent(
								company
							)}&account=${encodeURIComponent(
								row.account
							)}&from_date=${from_date}&to_date=${to_date}`"
							>{{ row.account }}</a
						>
						<span class="tabular-nums">{{ money(row.amount) }}</span>
					</div>
				</div>
			</template>
		</Dialog>
	</div>
</template>
