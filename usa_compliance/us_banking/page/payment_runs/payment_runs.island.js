import { mountVueIsland } from "@framework/ui/island";

import Page from "./payment_runs.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
