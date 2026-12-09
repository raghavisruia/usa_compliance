<script setup>
import { computed, ref, watch } from "vue";
import { Badge, Button, Combobox, Skeleton, useCall, useList } from "frappe-ui";
import { List, ListCell, ListRow, ListRows } from "frappe-ui/list";

// Home of the app (WS-08 for the app's own desk): what is due in the next 120 days, what needs
// attention, and each area that is on. Every row opens the screen that clears it.

const props = defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);

const frappe = window.frappe;
const __ = window.__;

emit("title", __("USA Compliance"));
emit("actions", []);

const company = ref(props.query.company || frappe.defaults.get_user_default("Company") || null);

const companies = useList({
	doctype: "Company",
	fields: ["name"],
	filters: { country: "United States" },
	limit: 500,
});
const company_options = computed(() => (companies.data || []).map((c) => c.name));
watch(company_options, (names) => {
	if (names.length && !names.includes(company.value)) company.value = names[0];
});

const home = useCall({
	url: "/api/v2/method/usa_compliance.home.get_home",
	method: "GET",
	immediate: false,
	params: () => ({ company: company.value }),
});
watch(
	company,
	() => {
		if (company.value) home.reload();
	},
	{ immediate: true }
);

const data = computed(() => home.data);
const due = computed(() => data.value?.due_dates || []);
const attention = computed(() => data.value?.attention || []);
const areas = computed(() => data.value?.areas || []);

// A row route is a desk path such as /app/ach-return?status=Review
function go(path) {
	if (!path) return;
	const [route, query] = path.replace(/^\/(app|desk)\//, "").split("?");
	if (query) frappe.route_options = Object.fromEntries(new URLSearchParams(query));
	frappe.set_route(route);
}

function open_area(area) {
	const kind = { Page: "", Report: "query-report", DocType: "List", Workspace: "Workspaces" }[
		area.link_type
	];
	if (kind) frappe.set_route(kind, area.link_to);
	else frappe.set_route(area.link_to);
}

function day(date) {
	return frappe.datetime.str_to_user(date);
}

function days_left(date) {
	const n = frappe.datetime.get_day_diff(date, frappe.datetime.get_today());
	if (n === 0) return __("Today");
	if (n === 1) return __("Tomorrow");
	return __("In {0} days", [n]);
}
</script>

<template>
	<div class="us-home h-full overflow-y-auto flex flex-col gap-6 p-4 text-ink-gray-8">
		<div class="flex flex-wrap items-end gap-3">
			<div class="w-64">
				<Combobox
					v-model="company"
					:label="__('Company')"
					:options="company_options"
					:placeholder="__('Choose a Company')"
				/>
			</div>
		</div>

		<div
			v-if="companies.data && !company_options.length"
			data-empty="companies"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-4"
		>
			{{ __("No company in the United States. Add one, then open the guided setup.") }}
		</div>

		<template v-else-if="!data">
			<div class="grid gap-4 md:grid-cols-2">
				<div
					v-for="n in 2"
					:key="n"
					class="flex flex-col gap-3 rounded-6 border border-outline-gray-1 bg-surface-base p-4"
				>
					<Skeleton class="h-5 w-40" />
					<Skeleton class="h-4 w-full" />
					<Skeleton class="h-4 w-3/4" />
				</div>
			</div>
		</template>

		<template v-else>
			<div class="grid items-start gap-4 md:grid-cols-2">
				<section
					aria-labelledby="us-home-attention"
					data-section="attention"
					class="flex flex-col rounded-6 border border-outline-gray-1 bg-surface-base"
				>
					<h2
						id="us-home-attention"
						class="px-4 pb-2 pt-4 text-base font-semibold text-ink-gray-9"
					>
						{{ __("Needs Attention") }}
					</h2>
					<div
						v-if="!attention.length"
						data-empty="attention"
						class="px-4 pb-6 pt-2 text-p-sm text-ink-gray-5"
					>
						{{ __("Nothing needs attention for {0}.", [company]) }}
					</div>
					<List
						v-else
						:columns="['minmax(0,1fr)', '5rem']"
						:row-height="56"
						class="border-t border-outline-gray-1"
					>
						<ListRows :items="attention">
							<template #default="{ item }">
								<ListRow
									data-row="attention"
									:value="item.label"
									:on-click="() => go(item.route)"
								>
									<ListCell>
										<div class="flex w-full min-w-0 flex-col gap-0.5">
											<span class="truncate">{{ item.label }}</span>
											<span
												v-if="item.detail || item.area"
												class="truncate text-sm text-ink-gray-5"
												>{{ item.detail || __(item.area) }}</span
											>
										</div>
									</ListCell>
									<ListCell class="justify-end">
										<Badge :label="String(item.count)" theme="orange" />
									</ListCell>
								</ListRow>
							</template>
						</ListRows>
					</List>
				</section>

				<section
					aria-labelledby="us-home-due"
					data-section="due"
					class="flex flex-col rounded-6 border border-outline-gray-1 bg-surface-base"
				>
					<h2
						id="us-home-due"
						class="px-4 pb-2 pt-4 text-base font-semibold text-ink-gray-9"
					>
						{{ __("Due in the Next {0} Days", [data.window_days]) }}
					</h2>
					<div
						v-if="!due.length"
						data-empty="due"
						class="px-4 pb-6 pt-2 text-p-sm text-ink-gray-5"
					>
						{{
							__(
								"Nothing the app tracks is due. Sales tax returns show here once the company has a tax registration with a filing calendar."
							)
						}}
					</div>
					<List
						v-else
						:columns="['8rem', 'minmax(0,1fr)']"
						:row-height="56"
						class="border-t border-outline-gray-1"
					>
						<ListRows :items="due">
							<template #default="{ item }">
								<ListRow
									data-row="due"
									:value="item.date + item.label"
									:on-click="() => go(item.route)"
								>
									<ListCell>
										<div class="flex flex-col gap-0.5">
											<span class="font-medium tabular-nums">{{
												day(item.date)
											}}</span>
											<span class="text-sm text-ink-gray-5">{{
												days_left(item.date)
											}}</span>
										</div>
									</ListCell>
									<ListCell
										><span class="truncate">{{ item.label }}</span></ListCell
									>
								</ListRow>
							</template>
						</ListRows>
					</List>
				</section>
			</div>

			<section
				aria-labelledby="us-home-areas"
				data-section="areas"
				class="flex flex-col gap-3"
			>
				<h2 id="us-home-areas" class="text-base font-semibold text-ink-gray-9">
					{{ __("Work by Job") }}
				</h2>
				<div class="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
					<Button
						v-for="area in areas"
						:key="area.key"
						data-row="area"
						class="!h-auto !flex-col !items-stretch !justify-start !gap-1 !whitespace-normal !p-4 text-left"
						@click="open_area(area)"
					>
						<span class="flex w-full items-center justify-between gap-2">
							<span class="text-base font-medium text-ink-gray-9">{{
								area.label
							}}</span>
							<Badge
								v-if="area.open"
								:label="__('{0} Open', [area.open])"
								theme="orange"
							/>
						</span>
						<span class="line-clamp-2 whitespace-normal text-sm text-ink-gray-5">
							{{ area.purpose }}
						</span>
					</Button>
				</div>
			</section>
		</template>
	</div>
</template>
