import { mountVueIsland } from "@framework/ui/island";

import Page from "./tax_return_prep.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
