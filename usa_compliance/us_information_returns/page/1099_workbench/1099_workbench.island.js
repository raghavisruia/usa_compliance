import { mountVueIsland } from "@framework/ui/island";

import Page from "./1099_workbench.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
