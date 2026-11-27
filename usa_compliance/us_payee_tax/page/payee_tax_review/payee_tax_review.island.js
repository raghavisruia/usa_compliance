import { mountVueIsland } from "@framework/ui/island";

import Page from "./payee_tax_review.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
