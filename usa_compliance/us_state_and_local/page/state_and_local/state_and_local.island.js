import { mountVueIsland } from "@framework/ui/island";

import Page from "./state_and_local.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
