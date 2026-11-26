import { mountVueIsland } from "@framework/ui/island";

import Page from "./positive_pay.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
