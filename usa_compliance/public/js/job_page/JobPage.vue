<script setup>
import { computed, ref, watch } from "vue";
import { Button, Combobox, Select, Skeleton, TabButtons, useCall, useList } from "frappe-ui";

// A job page of the app (DEC-221): the screens of one job as tabs, in the order of the work. A tab
// with a Vue page embeds it; another tab says what its screen is for, what is open in it, and
// opens it with the company of the page.

const props = defineProps({
	job: { type: String, required: true },
	// The Vue pages that a tab embeds: { tab key: component }
	pages: { type: Object, default: () => ({}) },
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);

const frappe = window.frappe;
const __ = window.__;
const METHOD = "/api/v2/method/usa_compliance.jobs.";

emit("actions", []);

const company = ref(props.query.company || frappe.defaults.get_user_default("Company") || null);
const tab = ref(props.query.tab || null);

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

const job = useCall({
	url: METHOD + "get_job",
	method: "GET",
	immediate: false,
	params: () => ({ job: props.job, company: company.value || "" }),
});
watch(company, () => job.reload(), { immediate: true });

const data = computed(() => job.data);
watch(data, (d) => {
	if (!d) return;
	emit("title", d.title);
	if (!d.tabs.some((t) => t.key === tab.value)) {
		// Open on the first tab that has something open, else the first tab
		tab.value = (d.tabs.find((t) => t.count) || d.tabs[0] || {}).key || null;
	}
});

const tabs = computed(() => data.value?.tabs || []);
const tab_options = computed(() =>
	tabs.value.map((t) => ({
		value: t.key,
		label: t.count ? `${t.label} ${t.count}` : t.label,
	}))
);
const current = computed(() => tabs.value.find((t) => t.key === tab.value) || null);
const embedded = computed(() => (current.value ? props.pages[current.value.key] : null));

// Keep the tab in the URL, so a link and a reload open the same tab
watch(tab, (value) => {
	if (!value) return;
	const url = new URL(window.location.href);
	url.searchParams.set("tab", value);
	window.history.replaceState(window.history.state, "", url);
});

function open_screen(t) {
	const filters = company.value && t.link_type !== "Page" ? { company: company.value } : {};
	if (t.link_type === "Report") {
		frappe.route_options = filters;
		frappe.set_route("query-report", t.link_to);
	} else if (t.link_type === "DocType") {
		frappe.route_options = filters;
		frappe.set_route("List", t.link_to);
	} else if (t.link_type === "Workspace") {
		frappe.set_route("Workspaces", t.link_to);
	} else {
		frappe.route_options = company.value ? { company: company.value } : {};
		frappe.set_route(t.link_to);
	}
}

// Tax return prep: the tax classification decides the return
const classification = ref(null);
watch(data, (d) => {
	classification.value = d?.classification?.value || null;
});
const saving = ref(false);
async function save_classification() {
	saving.value = true;
	try {
		await frappe.xcall("usa_compliance.jobs.set_classification", {
			company: company.value,
			classification: classification.value,
		});
		frappe.show_alert({ message: __("Saved"), indicator: "green" });
		job.reload();
	} finally {
		saving.value = false;
	}
}
</script>

<template>
	<div class="us-job h-full overflow-y-auto flex flex-col gap-4 p-4 text-ink-gray-8">
		<div class="flex flex-wrap items-end justify-between gap-3">
			<p class="max-w-2xl text-p-base text-ink-gray-6">{{ data?.purpose }}</p>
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
			v-if="data?.classification && !data.classification.value"
			data-classification
			class="flex flex-wrap items-end justify-between gap-3 rounded-6 border border-outline-gray-3 bg-surface-base p-4"
		>
			<div class="flex flex-col gap-1">
				<span class="text-base font-semibold text-ink-gray-9">{{
					__("Choose How the Company Files Its Income Tax")
				}}</span>
				<span class="text-p-sm text-ink-gray-6">{{
					__(
						"Tax lines and Schedules M-1 and M-2 follow from it. Depreciation and Forms 4562 and 4797 do not need it."
					)
				}}</span>
			</div>
			<div v-if="data.classification.can_set" class="flex items-end gap-2">
				<div class="w-64">
					<Select
						v-model="classification"
						:label="__('Files As')"
						:options="data.classification.options"
						:placeholder="__('Choose')"
					/>
				</div>
				<Button
					variant="solid"
					:label="__('Save')"
					:loading="saving"
					:disabled="!classification"
					:tooltip="classification ? '' : __('Choose a classification first')"
					@click="save_classification"
				/>
			</div>
			<span v-else class="text-p-sm text-ink-gray-5">{{
				__("Ask a user who can edit the company to set it.")
			}}</span>
		</div>
		<div
			v-else-if="data?.classification?.value"
			class="text-p-sm text-ink-gray-6"
			data-classification-set
		>
			{{
				__("Files as {0}, on {1}.", [
					data.classification.value,
					data.classification.return || __("its return"),
				])
			}}
		</div>

		<template v-if="!data">
			<Skeleton class="h-8 w-full" />
			<Skeleton class="h-40 w-full" />
		</template>

		<div
			v-else-if="!tabs.length"
			data-empty="tabs"
			class="px-3 py-10 text-center text-p-sm text-ink-gray-5"
		>
			{{ __("This area is off. Turn it on in USA Compliance Settings to use this page.") }}
		</div>

		<template v-else>
			<div class="overflow-x-auto">
				<TabButtons v-model="tab" :options="tab_options" />
			</div>

			<component
				:is="embedded"
				v-if="embedded"
				:key="`${current.key}-${company}`"
				:route="route"
				:query="{ company }"
				class="-mx-4 !h-auto !overflow-visible"
			/>

			<div
				v-else-if="current"
				data-tab-card
				class="flex flex-col gap-3 rounded-6 border border-outline-gray-1 bg-surface-base p-5"
			>
				<div class="flex flex-col gap-1">
					<span class="text-lg font-semibold text-ink-gray-9">{{ current.label }}</span>
					<span class="text-p-base text-ink-gray-6">{{ current.purpose }}</span>
				</div>
				<span v-if="current.count" class="text-p-base text-ink-gray-8">{{
					__("{0} open for {1}.", [current.count, company])
				}}</span>
				<span v-else-if="current.count === 0" class="text-p-base text-ink-gray-5">{{
					__("Nothing open for {0}.", [company])
				}}</span>
				<div>
					<Button
						variant="solid"
						:label="__('Open {0}', [current.label])"
						@click="open_screen(current)"
					/>
				</div>
			</div>
		</template>
	</div>
</template>
