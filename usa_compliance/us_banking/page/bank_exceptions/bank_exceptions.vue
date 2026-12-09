<script setup>
import JobPage from "../../../public/js/job_page/JobPage.vue";
import Page0 from "../positive_pay/positive_pay.vue";

// Bank exceptions (DEC-221): the screens of the job as tabs; see usa_compliance/jobs.py.
defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);
const pages = { positive_pay: Page0 };
</script>

<template>
	<JobPage
		job="bank-exceptions"
		:pages="pages"
		:route="route"
		:query="query"
		@title="(t) => emit('title', t)"
		@actions="(a) => emit('actions', a)"
	/>
</template>
