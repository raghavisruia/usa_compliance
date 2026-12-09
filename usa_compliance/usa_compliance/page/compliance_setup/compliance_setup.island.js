import { mountVueIsland } from "@framework/ui/island";

import Page from "./compliance_setup.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
