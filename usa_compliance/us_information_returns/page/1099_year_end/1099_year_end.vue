<script setup>
import JobPage from "../../../public/js/job_page/JobPage.vue";
import Page0 from "../../../us_payee_tax/page/payee_tax_review/payee_tax_review.vue";
import Page1 from "../1099_workbench/1099_workbench.vue";

// 1099 year-end (DEC-221): the screens of the job as tabs; see usa_compliance/jobs.py.
defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);
const pages = { payees: Page0, amounts: Page1 };
</script>

<template>
	<JobPage
		job="1099-year-end"
		:pages="pages"
		:route="route"
		:query="query"
		@title="(t) => emit('title', t)"
		@actions="(a) => emit('actions', a)"
	/>
</template>
