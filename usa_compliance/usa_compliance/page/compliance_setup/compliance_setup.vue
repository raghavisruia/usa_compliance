<script setup>
import { computed, ref, watch } from "vue";
import { Badge, Button, Combobox, Skeleton, useCall, useList } from "frappe-ui";
import { List, ListCell, ListRow, ListRows } from "frappe-ui/list";

// Setup (DEC-222): a checklist for the chosen company, each row with its state and one action, and
// the rates of the year with the publication each comes from.

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);

const frappe = window.frappe;
const __ = window.__;
const METHOD = "/api/v2/method/usa_compliance.setup_checklist.";

emit("title", __("Setup"));
emit("actions", []);

const companies = useList({
	doctype: "Company",
	fields: ["name"],
	filters: { country: "United States" },
	limit: 500,
});
const company_options = computed(() => (companies.data || []).map((c) => c.name));
// The company is an explicit pick: the URL, else the user's default when it is a US company, else
// the only US company. With several and no default, nothing is picked.
const company = ref(props.query.company || null);
watch(company_options, (names) => {
	if (company.value && names.includes(company.value)) return;
	const fallback = frappe.defaults.get_user_default("Company");
	company.value = names.includes(fallback) ? fallback : names.length === 1 ? names[0] : null;
});

const checklist = useCall({
	url: METHOD + "get_checklist",
	method: "GET",
	immediate: false,
	params: () => ({ company: company.value }),
});
watch(company, () => company.value && checklist.reload(), { immediate: true });

const data = computed(() => checklist.data);
const rows = computed(() => data.value?.rows || []);
const rates = computed(() => data.value?.rates || []);
// The first row that needs input gets the solid button
const first_open = computed(() => rows.value.find((r) => r.state === "Needs Input")?.key);

const STATE_THEME = { Done: "green", "Needs Input": "orange", Weak: "orange", "Not Used": "gray" };

function checked_at() {
	return data.value ? frappe.datetime.prettyDate(data.value.checked_at) : "";
}

const busy = ref("");
async function act(r) {
	if (r.state === "Not Used") {
		busy.value = r.key;
		try {
			await frappe.xcall("usa_compliance.setup_checklist.turn_on", { area: r.area });
			frappe.show_alert({ message: __("{0} is on", [r.name]), indicator: "green" });
			checklist.reload();
		} finally {
			busy.value = "";
		}
		return;
	}
	const [route, query] = r.route.replace(/^\/(app|desk)\//, "").split("?");
	frappe.route_options = { company: company.value, ...Object.fromEntries(new URLSearchParams(query || "")) };
	frappe.set_route(route);
}

function action_disabled(r) {
	return r.state === "Not Used" && !data.value?.can_turn_on;
}
</script>

<template>
	<div class="us-setup flex h-full flex-col gap-6 overflow-y-auto p-4 text-ink-gray-8">
		<div class="w-72">
			<Combobox
				v-model="company"
				:label="__('Company')"
				:options="company_options"
				:placeholder="__('Choose the Company to Set Up')"
			/>
		</div>

		<div
			v-if="!company"
			data-empty="company"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-5"
		>
			{{ __("Choose the company to set up. Each US company is set up on its own.") }}
		</div>

		<template v-else-if="!data">
			<Skeleton class="h-6 w-80" />
			<Skeleton class="h-64 w-full" />
		</template>

		<template v-else>
			<section aria-labelledby="us-setup-checklist" data-section="checklist" class="flex flex-col gap-3">
				<div class="flex flex-wrap items-baseline justify-between gap-2">
					<h2 id="us-setup-checklist" class="text-lg font-semibold text-ink-gray-9">
						{{ __("{0} Is {1} of {2} Ready", [company, data.ready, rows.length]) }}
					</h2>
					<span class="text-p-sm text-ink-gray-5">{{ __("Checked {0}", [checked_at()]) }}</span>
				</div>
				<List
					:columns="['minmax(0,1fr)', '8rem', '9rem']"
					:row-height="64"
					class="rounded-6 border border-outline-gray-1"
					style="--list-row-padding-x: 1rem"
				>
					<ListRows :items="rows">
						<template #default="{ item }">
							<ListRow :value="item.key" data-row="setup">
								<ListCell>
									<div class="flex min-w-0 flex-col gap-0.5">
										<span class="truncate text-base font-medium text-ink-gray-9">{{ item.name }}</span>
										<span class="truncate text-p-sm text-ink-gray-5">{{ item.detail }}</span>
									</div>
								</ListCell>
								<ListCell>
									<Badge :label="__(item.state)" :theme="STATE_THEME[item.state]" />
								</ListCell>
								<ListCell class="justify-end">
									<Button
										:variant="item.key === first_open ? 'solid' : 'subtle'"
										:label="item.action"
										:loading="busy === item.key"
										:disabled="action_disabled(item)"
										:tooltip="
											action_disabled(item) ? __('Only a System Manager can turn an area on.') : ''
										"
										@click="act(item)"
									/>
								</ListCell>
							</ListRow>
						</template>
					</ListRows>
				</List>
			</section>

			<section aria-labelledby="us-setup-rates" data-section="rates" class="flex flex-col gap-3">
				<div class="flex flex-col gap-1">
					<h2 id="us-setup-rates" class="text-lg font-semibold text-ink-gray-9">
						{{ __("Rates for {0}", [data.rates_year]) }}
					</h2>
					<p class="text-p-sm text-ink-gray-5">
						{{
							__(
								"The app ships these with each release. Each value links to the publication it comes from."
							)
						}}
					</p>
				</div>
				<div
					v-if="!rates.length"
					data-empty="rates"
					class="px-3 py-6 text-center text-p-sm text-ink-gray-5"
				>
					{{ __("No rate for {0} is loaded yet.", [data.rates_year]) }}
				</div>
				<List
					v-else
					:columns="['minmax(0,1fr)', '10rem']"
					:row-height="56"
					class="rounded-6 border border-outline-gray-1"
					style="--list-row-padding-x: 1rem"
				>
					<ListRows :items="rates">
						<template #default="{ item }">
							<ListRow :value="item.record" data-row="rate">
								<ListCell>
									<div class="flex min-w-0 flex-col gap-0.5">
										<span class="truncate text-base text-ink-gray-9">{{ item.name }}</span>
										<a
											v-if="item.url"
											:href="item.url"
											target="_blank"
											rel="noopener"
											class="truncate text-p-sm text-ink-gray-5 underline"
											>{{ item.source }}</a
										>
										<span v-else class="truncate text-p-sm text-ink-gray-5">{{ item.source }}</span>
									</div>
								</ListCell>
								<ListCell class="justify-end">
									<span class="font-medium tabular-nums text-ink-gray-9">{{ item.value }}</span>
								</ListCell>
							</ListRow>
						</template>
					</ListRows>
				</List>
			</section>
		</template>
	</div>
</template>
