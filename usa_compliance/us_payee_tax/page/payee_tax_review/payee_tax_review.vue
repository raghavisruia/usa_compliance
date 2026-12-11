<script setup>
import { computed, ref, watch } from "vue";
import { Badge, Button, Combobox, Skeleton, TabButtons, useCall, useList } from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";

// Payee tax review (UX-03, PTP-01 to PTP-05): the payees (suppliers and shareholders with a tax
// form) by their first open step.
const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);
const frappe = window.frappe;
const __ = window.__;
const TABS = [
	{ value: "Missing form", label: __("Missing Form") },
	{ value: "Backup withholding", label: __("Backup Withholding") },
	{ value: "TIN not matched", label: __("TIN Not Matched") },
	{ value: "Ready", label: __("Ready") },
	{ value: "All", label: __("All") },
];
emit("title", __("Payee Tax Review"));
emit("actions", []);

const tab = ref(props.query.state || "Missing form");
// The company that requests the W-9 forms
const company = ref(props.query.company || null);
const companies = useList({
	doctype: "Company",
	fields: ["name"],
	filters: { country: "United States" },
	limit: 500,
});
const company_options = computed(() => (companies.data || []).map((c) => c.name));
// The default company of the user, when it is a US company
watch(company_options, (options) => {
	const preferred = frappe.defaults.get_user_default("Company");
	if (!company.value && options.includes(preferred)) company.value = preferred;
	else if (!company.value && options.length === 1) company.value = options[0];
});
const selection = ref([]);
const busy = ref(false);
const review = useCall({
	url: "/api/v2/method/usa_compliance.us_payee_tax.review.get_payee_tax_review",
	method: "GET",
	immediate: false,
	params: () => ({ state: tab.value }),
});
watch(
	tab,
	() => {
		selection.value = [];
		review.reload();
	},
	{ immediate: true }
);
const data = computed(() => review.data);
const rows = computed(() => data.value?.rows || []);
const counts = computed(() => data.value?.counts || {});
// The page opens on the first tab that holds payees, not on an empty one while others hold rows
let tab_settled = Boolean(props.query.state);
watch(data, (value) => {
	if (tab_settled || !value?.applies) return;
	tab_settled = true;
	if (counts.value[tab.value]) return;
	const first = TABS.find((t) => t.value !== "All" && counts.value[t.value]);
	tab.value = first ? first.value : "All";
});
const tab_options = computed(() =>
	TABS.map((t) => ({
		value: t.value,
		label: `${t.label} ${
			t.value === "All" ? data.value?.total || 0 : counts.value[t.value] || 0
		}`,
	}))
);
// UX-06: the colour of a status from the one lookup of the app
const pill = (state) => ((frappe.boot.usa_compliance || {}).status || {})[state] || "gray";
const selected = computed(() => rows.value.filter((r) => selection.value.includes(r.name)));
const can_request = computed(
	() =>
		data.value?.can_request &&
		company.value &&
		selected.value.length > 0 &&
		selected.value.every(
			(r) => r.party_type === selected.value[0].party_type && r.state === "Missing form"
		)
);
// Why Request W-9 is off, said next to the button
const request_reason = computed(() => {
	if (!data.value?.applies || can_request.value) return "";
	if (!data.value.can_request) return __("Your role cannot send W-9 requests.");
	if (!company.value) return __("Select the requesting company to send W-9 requests.");
	if (!selected.value.length) return __("Select suppliers in Missing Form to request a W-9.");
	return __("A W-9 request goes only to a supplier in Missing Form.");
});

function request_w9() {
	const parties = selected.value.map((r) => r.party);
	frappe.confirm(
		__(
			"Send a W-9 request of {0} by email to {1} suppliers? Each gets a link to the W-9 form. A supplier with no email gets no request.",
			[company.value, parties.length]
		),
		async () => {
			busy.value = true;
			try {
				const result = await frappe.xcall(
					"usa_compliance.us_payee_tax.doctype.w_9_request.w_9_request.request_w9s",
					{ parties, party_type: selected.value[0].party_type, company: company.value }
				);
				const sent = (result.sent || []).length;
				const missing = result.no_email || [];
				frappe.ui.toast({
					message: __("{0} W-9 requests sent.", [sent]),
					type: "success",
				});
				if (missing.length)
					frappe.msgprint(
						__("These suppliers have no email, so they got no request: {0}", [
							missing.join(", "),
						])
					);
			} finally {
				busy.value = false;
				selection.value = [];
				review.reload();
			}
		}
	);
}
</script>

<template>
	<div class="us-payee-tax h-full overflow-y-auto flex flex-col gap-4 p-4 text-ink-gray-8">
		<div class="flex flex-wrap items-end gap-3">
			<div class="w-56">
				<Combobox
					v-model="company"
					:options="company_options"
					:label="__('Requesting Company')"
					:placeholder="__('Company')"
				/>
			</div>
			<div class="ml-auto flex flex-wrap gap-2">
				<Button
					variant="solid"
					theme="gray"
					:label="__('Request W-9')"
					:loading="busy"
					:disabled="!can_request"
					:tooltip="request_reason"
					@click="request_w9"
				/>
			</div>
		</div>
		<p
			v-if="request_reason"
			data-disabled-reason="request_w9"
			class="-mt-2 text-right text-p-sm text-ink-gray-5"
		>
			{{ request_reason }}
		</p>
		<div
			v-if="review.loading && !data"
			data-state="loading"
			aria-busy="true"
			class="grid grid-cols-2 gap-4 sm:grid-cols-4"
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
			v-else-if="review.error"
			data-state="error"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{
				__(
					"The payees could not load. Reload the page; if it fails again, check the Error Log."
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
					"Payee tax is for a site with the 1099 and payee tax area turned on in USA Compliance Settings."
				)
			}}
		</div>
		<template v-else-if="data">
			<div class="grid grid-cols-2 gap-4 sm:grid-cols-4">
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
			<div
				v-if="!rows.length"
				data-empty="tab"
				class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
			>
				{{ __("No payee in this tab.") }}
			</div>
			<List
				v-else
				data-profiles
				:columns="['minmax(0,1fr)', '7rem', '8rem', '8rem', '9rem', '10rem']"
				:row-height="48"
				selectable
				v-model:selection="selection"
			>
				<ListHeader>
					<ListHeaderCell>{{ __("Payee") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Form") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Signed") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("TIN") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("TIN Match") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Step") }}</ListHeaderCell>
				</ListHeader>
				<ListRows :items="rows">
					<template #default="{ item }">
						<ListRow
							:value="item.name"
							:on-click="
								() => frappe.set_route('Form', item.party_type, item.party)
							"
						>
							<ListCell class="truncate">{{
								item.legal_name || item.party
							}}</ListCell>
							<ListCell class="text-ink-gray-7">{{ item.form || "" }}</ListCell>
							<ListCell class="text-ink-gray-7">{{
								item.signed_on ? frappe.datetime.str_to_user(item.signed_on) : ""
							}}</ListCell>
							<ListCell class="text-ink-gray-7">{{
								item.tin_masked || ""
							}}</ListCell>
							<ListCell class="text-ink-gray-7">{{
								item.tin_match_status ? __(item.tin_match_status) : ""
							}}</ListCell>
							<ListCell
								><Badge
									:label="data.states[item.state] || item.state"
									:theme="pill(item.state)"
							/></ListCell>
						</ListRow>
					</template>
				</ListRows>
			</List>
			<div v-if="data.limited" class="text-p-sm text-ink-gray-5">
				{{ __("The list shows the latest {0} payees of this tab.", [rows.length]) }}
			</div>
		</template>
	</div>
</template>
