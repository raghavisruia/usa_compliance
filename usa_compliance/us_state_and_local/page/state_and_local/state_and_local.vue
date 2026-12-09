<script setup>
import JobPage from "../../../public/js/job_page/JobPage.vue";

// State and local (DEC-221): the screens of the job as tabs; see usa_compliance/jobs.py.
defineProps({
	route: { type: Array, default: () => [] },
	query: { type: Object, default: () => ({}) },
});
const emit = defineEmits(["title", "actions"]);
const pages = {};
</script>

<template>
	<JobPage
		job="state-and-local"
		:pages="pages"
		:route="route"
		:query="query"
		@title="(t) => emit('title', t)"
		@actions="(a) => emit('actions', a)"
	/>
</template>
