// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

// The relative store import keeps this module loadable in node tests, which resolve
// neither the @/ alias nor a component barrel.
import { useBrowserStore } from "../../features/browser/store.ts";

import { loadSandboxFile } from "./sandbox-file-load.ts";

/** A tool result names a changed file. The store reads it only if a tab is showing it. */
export function refreshSandboxFileTabs(sessionId: string, file: string): void {
  void useBrowserStore.getState().refreshFile(`sandbox:${sessionId}:${file}`, () => loadSandboxFile(sessionId, file));
}
