<script setup>
import { computed, ref, watch } from "vue";
import {
	Badge,
	Button,
	Combobox,
	DatePicker,
	Skeleton,
	TabButtons,
	useCall,
	useList,
} from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";

// Use tax review (ST-03, UX-03): the purchases with no vendor tax of a period, by review state.
const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);
const frappe = window.frappe;
const __ = window.__;
const METHOD = "usa_compliance.us_sales_tax.use_tax.";
const TABS = [
	{ value: "Not reviewed", label: __("Not Reviewed") },
	{ value: "Self-assessed", label: __("Self-assessed") },
	{ value: "Not taxable", label: __("Not Taxable") },
	{ value: "All", label: __("All") },
];
emit("title", __("Use Tax Review"));
emit("actions", []);

const company = ref(props.query.company || frappe.defaults.get_user_default("Company") || null);
const from_date = ref(props.query.from_date || frappe.datetime.month_start());
const to_date = ref(props.query.to_date || frappe.datetime.month_end());
const tab = ref("Not reviewed");
const selection = ref([]);
const busy = ref(false);

const companies = useList({
	doctype: "Company",
	fields: ["name"],
	filters: { country: "United States" },
	limit: 500,
});
const company_options = computed(() => (companies.data || []).map((c) => c.name));

const review = useCall({
	url: "/api/v2/method/" + METHOD + "get_use_tax_review",
	method: "GET",
	immediate: false,
	params: () => ({
		company: company.value,
		from_date: from_date.value,
		to_date: to_date.value,
		state: tab.value,
	}),
});
watch(
	[company, from_date, to_date, tab],
	() => {
		selection.value = [];
		if (company.value && from_date.value && to_date.value) review.reload();
	},
	{ immediate: true }
);
const data = computed(() => review.data);
const rows = computed(() => data.value?.rows || []);
const counts = computed(() => data.value?.counts || {});
const tab_options = computed(() =>
	TABS.map((t) => ({
		value: t.value,
		label: `${t.label} ${
			t.value === "All" ? data.value?.total || 0 : counts.value[t.value] || 0
		}`,
	}))
);
const selected = computed(() => rows.value.filter((r) => selection.value.includes(r.name)));
const can_assess = computed(
	() =>
		data.value?.can_assess &&
		selected.value.length > 0 &&
		selected.value.every((r) => r.us_use_tax_state === "Not reviewed")
);
const can_mark = computed(
	() =>
		data.value?.can_mark &&
		selected.value.length > 0 &&
		selected.value.every((r) => r.us_use_tax_state === "Not reviewed")
);
// Why Not taxable and Self-assess use tax are off, said next to the buttons
const action_reason = computed(() => {
	if (!rows.value.length || (can_assess.value && can_mark.value)) return "";
	if (!data.value?.can_assess && !data.value?.can_mark)
		return __("Your role cannot review use tax.");
	if (!selected.value.length) return __("Select the purchases to review.");
	if (!selected.value.every((r) => r.us_use_tax_state === "Not reviewed"))
		return __("Only a purchase that is not reviewed yet can be marked.");
	if (!data.value?.can_assess) return __("Your role cannot self-assess use tax.");
	return __("Your role cannot mark a purchase not taxable.");
});
const money = (value) => window.format_currency(value);
// UX-06: the colour of a status from the one lookup of the app
const pill = (state) => ((frappe.boot.usa_compliance || {}).status || {})[state] || "gray";

async function run_each(method, args_of, done) {
	busy.value = true;
	let ok = 0;
	try {
		for (const row of selected.value) {
			await frappe.xcall(METHOD + method, args_of(row));
			ok += 1;
		}
	} finally {
		busy.value = false;
		if (ok) frappe.ui.toast({ message: done(ok), type: "success" });
		selection.value = [];
		review.reload();
	}
}

function assess() {
	const chosen = selected.value;
	const total = chosen.reduce((sum, r) => sum + (r.base_net_total || 0), 0);
	frappe.prompt(
		{
			fieldname: "rate",
			fieldtype: "Percent",
			label: __("Use Tax Rate"),
			reqd: 1,
			description: __("The combined state and local use tax rate where the goods are used."),
		},
		(values) =>
			frappe.confirm(
				__(
					"Self-assess use tax on {0} purchases of {1} in total? Each gets a Journal Entry to Use Tax Payable.",
					[chosen.length, money(total)]
				),
				() =>
					run_each(
						"self_assess",
						(row) => ({ purchase_invoice: row.name, rate: values.rate }),
						(n) => __("{0} purchases assessed.", [n])
					)
			),
		__("Self-Assess Use Tax"),
		__("Next")
	);
}

function not_taxable() {
	const chosen = selected.value;
	frappe.confirm(__("Mark {0} purchases not taxable?", [chosen.length]), () =>
		run_each(
			"mark_not_taxable",
			(row) => ({ purchase_invoice: row.name }),
			(n) => __("{0} purchases marked not taxable.", [n])
		)
	);
}
</script>

<template>
	<div class="us-use-tax h-full overflow-y-auto flex flex-col gap-4 p-4 text-ink-gray-8">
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
			<div class="ml-auto flex flex-wrap gap-2">
				<Button
					:label="__('Not Taxable')"
					:disabled="!can_mark || busy"
					:tooltip="can_mark ? '' : action_reason"
					@click="not_taxable"
				/>
				<Button
					variant="solid"
					theme="gray"
					:label="__('Self-Assess Use Tax')"
					:loading="busy"
					:disabled="!can_assess"
					:tooltip="can_assess ? '' : action_reason"
					@click="assess"
				/>
			</div>
		</div>
		<p
			v-if="action_reason"
			data-disabled-reason="use_tax"
			class="-mt-2 text-right text-p-sm text-ink-gray-5"
		>
			{{ action_reason }}
		</p>
		<div
			v-if="!company"
			data-state="filters"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{ __("Select a company.") }}
		</div>
		<div
			v-else-if="review.loading && !data"
			data-state="loading"
			aria-busy="true"
			class="us-use-tax-cards grid grid-cols-3 gap-4"
		>
			<div
				v-for="t in TABS.slice(0, 3)"
				:key="t.value"
				class="rounded-6 border border-outline-gray-1 bg-surface-base p-4"
			>
				<div class="text-sm text-ink-gray-5">{{ t.label }}</div>
				<Skeleton class="mt-2 h-6 w-12" />
			</div>
		</div>
		<div
			v-else-if="review.error"
			data-state="error"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{
				__(
					"The purchases could not load. Reload the page; if it fails again, check the Error Log."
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
					"Use tax is for a company in the United States, with Sales and use tax turned on in USA Compliance Settings."
				)
			}}
		</div>
		<template v-else-if="data">
			<div class="us-use-tax-cards grid grid-cols-3 gap-4">
				<Button
					v-for="t in TABS.slice(0, 3)"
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
			<div
				v-if="!rows.length"
				data-empty="tab"
				class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
			>
				{{ __("No purchase without vendor tax in this tab for the period.") }}
			</div>
			<List
				v-else
				data-purchases
				:columns="['minmax(0,1fr)', '7rem', '10rem', '8rem', '9rem', '8rem']"
				:row-height="48"
				selectable
				v-model:selection="selection"
			>
				<ListHeader>
					<ListHeaderCell>{{ __("Supplier") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Date") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Invoice") }}</ListHeaderCell>
					<ListHeaderCell class="justify-end">{{ __("Net Amount") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Use Tax") }}</ListHeaderCell>
					<ListHeaderCell class="justify-end">{{ __("Tax") }}</ListHeaderCell>
				</ListHeader>
				<ListRows :items="rows">
					<template #default="{ item }">
						<ListRow
							:value="item.name"
							:on-click="
								() => frappe.set_route('Form', 'Purchase Invoice', item.name)
							"
						>
							<ListCell class="truncate">{{
								item.supplier_name || item.supplier
							}}</ListCell>
							<ListCell class="text-ink-gray-7">{{
								frappe.datetime.str_to_user(item.posting_date)
							}}</ListCell>
							<ListCell class="truncate tabular-nums text-ink-gray-5">{{
								item.name
							}}</ListCell>
							<ListCell class="justify-end tabular-nums text-ink-gray-7">{{
								money(item.base_net_total)
							}}</ListCell>
							<ListCell
								><Badge
									:label="__(item.us_use_tax_state)"
									:theme="pill(item.us_use_tax_state)"
							/></ListCell>
							<ListCell class="justify-end tabular-nums text-ink-gray-7">{{
								item.use_tax_net ? money(item.use_tax_net) : ""
							}}</ListCell>
						</ListRow>
					</template>
				</ListRows>
			</List>
			<div v-if="data?.limited" class="text-p-sm text-ink-gray-5">
				{{
					__(
						"The list shows the latest {0} purchases. Choose a shorter period to see the others.",
						[rows.length]
					)
				}}
			</div>
		</template>
	</div>
</template>
