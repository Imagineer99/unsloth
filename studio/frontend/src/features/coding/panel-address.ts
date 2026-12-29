// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import type { PanelTab } from "./workspace-model";

/** Restore a Coding surface from the shared panel's session history. */
export type CodingSurface = Exclude<PanelTab, { kind: "new" | "browser" }>;

export function codingSurface(key: string): CodingSurface | null {
  switch (key) {
    case "plan":
    case "agents":
    case "activity":
    case "changes":
      return { kind: key };
  }
  if (key.startsWith("file:"))
    return { kind: "file", path: key.slice(5) || null, line: null };
  if (key.startsWith("agent:")) {
    try {
      const pair: unknown = JSON.parse(key.slice(6));
      if (
        Array.isArray(pair) &&
        pair.length === 2 &&
        typeof pair[0] === "string" &&
        pair[0].length &&
        Number.isSafeInteger(pair[1]) &&
        pair[1] >= 0
      )
        return { kind: "agent", child: { handle: pair[0], attempt: pair[1] } };
    } catch {
      /* An unknown entry can still be closed. */
    }
  }
  return null;
}
