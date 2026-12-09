<script setup>
import JobPage from "../../../public/js/job_page/JobPage.vue";
import Page0 from "../tax_lines/tax_lines.vue";

// Tax return prep (DEC-221): the screens of the job as tabs; see usa_compliance/jobs.py.
defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);
const pages = { lines: Page0 };
</script>

<template>
	<JobPage
		job="tax-return-prep"
		:pages="pages"
		:route="route"
		:query="query"
		@title="(t) => emit('title', t)"
		@actions="(a) => emit('actions', a)"
	/>
</template>
