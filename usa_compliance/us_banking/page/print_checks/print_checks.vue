<script setup>
import { computed, ref, watch } from "vue";
import {
	Badge,
	Button,
	Checkbox,
	Combobox,
	FormControl,
	Skeleton,
	useCall,
	useList,
} from "frappe-ui";
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from "frappe-ui/list";

// CHK-06: the print queue of checks. Numbers come at print time (core C3); jammed checks are marked
// spoiled and their payments print again with the next numbers.

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);

const frappe = window.frappe;
const __ = window.__;
const CORE = "erpnext.accounts.doctype.";
// Time for the PDF request in the new tab before the queue reloads
const RELOAD_DELAY_MS = 2.5 * 1000;
const MAX_POLLS = 8;

emit("title", __("Print Checks"));
emit("actions", []);

const company = ref(props.query.company || frappe.defaults.get_user_default("Company") || null);
const bank_account = ref(props.query.bank_account || null);
const template = ref(null);
const printer = ref("");
const selection = ref([]);
// The checks printed in the last days that are still issued (from the server)
const printed = computed(() => queue.data?.printed || []);
const spoiled = ref([]);
const busy = ref(false);

const companies = useList({
	doctype: "Company",
	fields: ["name"],
	filters: { country: "United States" },
	limit: 500,
});
const company_options = computed(() => (companies.data || []).map((c) => c.name));

const queue = useCall({
	url: "/api/v2/method/usa_compliance.us_banking.page.print_checks.print_checks.get_print_queue",
	method: "GET",
	immediate: false,
	params: () => ({ company: company.value, bank_account: bank_account.value }),
});
watch(
	[company, bank_account],
	() => {
		if (company.value) queue.reload();
	},
	{ immediate: true }
);
watch(
	() => queue.data,
	(data) => {
		if (!data) return;
		if (!template.value && data.templates?.length === 1) template.value = data.templates[0];
		if (!bank_account.value && data.bank_accounts?.length === 1)
			bank_account.value = data.bank_accounts[0];
		selection.value = selection.value.filter((name) => data.rows.some((r) => r.name === name));
	}
);

const data = computed(() => queue.data);
const rows = computed(() => data.value?.rows || []);
const money = (value, currency) => window.format_currency(value, currency);
const ready_to_print = computed(() => selection.value.length > 0 && Boolean(template.value));
// Why Print checks is off, said next to the button
const print_reason = computed(() => {
	if (!rows.value.length || ready_to_print.value) return "";
	if (!template.value) return __("Select the check layout to print.");
	return __("Select the payments to print checks for.");
});

// One request gives the numbers and the PDF (core print_cheques): a failed print keeps every
// number free. The printed checks come back from the server, so a reload keeps them.
function print(payments) {
	window.open_url_post(
		"/api/method/" + CORE + "cheque_print_template.cheque_layout.print_cheques",
		{
			payment_entries: JSON.stringify(payments),
			template: template.value,
			printer: printer.value || "",
		},
		true
	);
	selection.value = [];
	spoiled.value = [];
	// The PDF request runs in the new tab: stay busy until the server shows the printed checks
	busy.value = true;
	const before = printed.value.length;
	let tries = 0;
	const poll = () =>
		queue.reload().then(() => {
			tries += 1;
			if (printed.value.length !== before) busy.value = false;
			else if (tries >= MAX_POLLS) {
				busy.value = false;
				frappe.ui.toast({
					message: __(
						"The print is not confirmed yet. Look at the print tab: if it shows a message, fix it and print again; a check that printed is not printed twice."
					),
					type: "warning",
				});
			} else setTimeout(poll, RELOAD_DELAY_MS);
		});
	setTimeout(poll, RELOAD_DELAY_MS);
}

function print_selected() {
	print([...selection.value]);
}

async function reprint_spoiled() {
	busy.value = true;
	try {
		const payments = printed.value
			.filter((row) => spoiled.value.includes(row.name))
			.map((row) => row.payment_entry);
		const reissued = await frappe.xcall(CORE + "cheque.cheque_payment.spoil_cheques", {
			payment_entries: payments,
			reason: "Spoiled",
		});
		frappe.ui.toast({
			message: __(
				"{0} checks marked spoiled. Their payments are selected with the next numbers: print them.",
				[reissued.length]
			),
			type: "info",
		});
		spoiled.value = [];
		await queue.reload();
		selection.value = reissued.map((row) => row.payment_entry);
	} finally {
		busy.value = false;
	}
}

function toggle_spoiled(name, value) {
	spoiled.value = value ? [...spoiled.value, name] : spoiled.value.filter((n) => n !== name);
}
// UX-06: the colour of a status from the one lookup of the app
const pill = (state) => ((frappe.boot.usa_compliance || {}).status || {})[state] || "gray";
</script>

<template>
	<div class="h-full overflow-y-auto flex flex-col gap-4 p-4 text-ink-gray-8">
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
			<div class="w-56">
				<Combobox
					v-model="template"
					:options="data?.templates || []"
					:label="__('Check Layout')"
					:placeholder="__('Check Layout')"
				/>
			</div>
			<div class="w-40">
				<FormControl v-model="printer" type="text" :label="__('Printer')" />
			</div>
			<div class="ml-auto">
				<Button
					variant="solid"
					theme="gray"
					:label="__('Print Checks')"
					:loading="busy"
					:disabled="!ready_to_print"
					:tooltip="print_reason"
					@click="print_selected"
				/>
			</div>
		</div>
		<p
			v-if="print_reason"
			data-disabled-reason="print_checks"
			class="-mt-2 text-right text-p-sm text-ink-gray-5"
		>
			{{ print_reason }}
		</p>

		<div
			v-if="!company"
			data-state="filters"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{ __("Select a company.") }}
		</div>

		<div
			v-else-if="queue.loading && !data"
			data-state="loading"
			aria-busy="true"
			class="flex flex-col gap-2"
		>
			<Skeleton v-for="i in 4" :key="i" class="h-10 w-full" />
		</div>

		<div
			v-else-if="queue.error"
			data-state="error"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{
				__(
					"The print queue could not load. Reload the page; if it fails again, check the Error Log."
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
					"Checks are for a company in the United States, with Checks turned on in USA Compliance Settings."
				)
			}}
		</div>

		<template v-else-if="data">
			<div
				v-if="printed.length"
				class="flex flex-col gap-2 rounded-6 border border-outline-gray-1 p-4"
				data-printed
			>
				<p class="text-base text-ink-gray-8">
					{{
						__(
							"Printed {0} checks. Mark each check that jammed or printed badly, then print those payments again.",
							[printed.length]
						)
					}}
				</p>
				<div class="flex flex-wrap gap-3">
					<Checkbox
						v-for="row in printed"
						:key="row.name"
						:label="`${row.cheque_no} · ${row.party_name}`"
						:model-value="spoiled.includes(row.name)"
						:disabled="!data.can_spoil"
						@update:model-value="(value) => toggle_spoiled(row.name, value)"
					/>
				</div>
				<div class="flex items-center gap-3">
					<Button
						:label="__('Mark Spoiled')"
						:disabled="!spoiled.length || !data.can_spoil"
						:loading="busy"
						@click="reprint_spoiled"
					/>
					<span v-if="!data.can_spoil" class="text-sm text-ink-gray-5">
						{{ __("An Accounts Manager marks checks spoiled.") }}
					</span>
				</div>
			</div>

			<div
				v-if="!bank_account"
				data-empty="bank"
				class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
			>
				{{ __("Select the bank account whose checks to print.") }}
			</div>
			<div
				v-else-if="!rows.length"
				data-empty="queue"
				class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
			>
				{{
					__(
						"No payment waits for a check. A payment by check with Print Later shows here after it is submitted."
					)
				}}
			</div>
			<List
				v-else
				data-queue
				:columns="['minmax(0,1fr)', '8rem', '9rem', '10rem']"
				:row-height="44"
				selectable
				v-model:selection="selection"
			>
				<ListHeader>
					<ListHeaderCell>{{ __("Payee") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Date") }}</ListHeaderCell>
					<ListHeaderCell class="justify-end">{{ __("Amount") }}</ListHeaderCell>
					<ListHeaderCell>{{ __("Payment") }}</ListHeaderCell>
				</ListHeader>
				<ListRows :items="rows">
					<template #default="{ item }">
						<ListRow :value="item.name">
							<ListCell class="truncate">{{ item.party_name }}</ListCell>
							<ListCell class="text-ink-gray-7">{{
								frappe.datetime.str_to_user(item.posting_date)
							}}</ListCell>
							<ListCell class="justify-end tabular-nums text-ink-gray-7">{{
								money(item.paid_amount, item.currency)
							}}</ListCell>
							<ListCell>
								<Badge
									:label="
										item.cheque_no
											? __('Ready, No. {0}', [item.cheque_no])
											: item.name
									"
									:theme="pill(item.cheque_no ? 'Ready' : 'Open')"
								/>
							</ListCell>
						</ListRow>
					</template>
				</ListRows>
			</List>
		</template>
	</div>
</template>
