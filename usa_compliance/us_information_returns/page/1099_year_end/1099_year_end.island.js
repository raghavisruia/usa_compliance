import { mountVueIsland } from "@framework/ui/island";

import Page from "./1099_year_end.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
