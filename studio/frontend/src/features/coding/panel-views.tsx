// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import { agentPanel } from "./child-inspector";
import { changesPanel } from "./git-review-panel";
import { activityPanel } from "./panel-activity";
import { agentsPanel } from "./panel-agents";
import type { PanelView } from "./panel-controller";
import { planPanel } from "./panel-plan";
import { filePanel } from "./project-files-panel";
import type { CodingSurface } from "./panel-address";

/** One view per tab kind. A view lives in its feature's file. */
export const panelViews: { [K in CodingSurface["kind"]]: PanelView<K> } = {
  file: filePanel,
  changes: changesPanel,
  agent: agentPanel,
  agents: agentsPanel,
  plan: planPanel,
  activity: activityPanel,
};
