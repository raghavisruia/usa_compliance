import { mountVueIsland } from "@framework/ui/island";

import Page from "./bank_exceptions.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
