import { mountVueIsland } from "@framework/ui/island";

import Page from "./usa_compliance_home.vue";

export const mount = (el, context) => mountVueIsland(el, { ...context, component: Page });
