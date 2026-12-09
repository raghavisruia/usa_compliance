import { mountVueIsland } from "@framework/ui/island";

import Page from "./sales_tax_by_state.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
