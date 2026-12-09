<script setup>
import JobPage from "../../../public/js/job_page/JobPage.vue";
import Page0 from "../use_tax_review/use_tax_review.vue";

// Sales tax by state (DEC-221): the screens of the job as tabs; see usa_compliance/jobs.py.
defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);
const pages = { use_tax: Page0 };
</script>

<template>
	<JobPage
		job="sales-tax-by-state"
		:pages="pages"
		:route="route"
		:query="query"
		@title="(t) => emit('title', t)"
		@actions="(a) => emit('actions', a)"
	/>
</template>
