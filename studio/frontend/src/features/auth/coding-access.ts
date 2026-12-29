// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import { create } from "zustand";
import { authFetch } from "./api";
import { subscribeLoginMode } from "./login-client";
import {
  AUTH_SESSION_CLEARED_EVENT,
  AUTH_SESSION_MARK_KEY,
  AUTH_SESSION_STORED_EVENT,
  AUTH_TOKEN_KEY,
  getAuthSessionMark,
  hasSettledAuthSession,
} from "./session";

// The shell learns eligibility without importing Code or inspecting its runtime.
// Only the open Code route can mark the workspace ready after checking setup.
export const useCodingAccess = create<{
  enabled: boolean | null;
  ready: boolean;
  unavailable: boolean;
}>(() => ({ enabled: null, ready: false, unavailable: false }));

let revision = 0;
function reset(enabled: boolean | null) {
  ++revision;
  useCodingAccess.setState({ enabled, ready: false, unavailable: false });
}

async function checkAccount() {
  if (!hasSettledAuthSession()) {
    reset(false);
    return;
  }
  const current = ++revision;
  const session = getAuthSessionMark();
  // Coalesce a remount or simultaneous login and policy notifications.
  await Promise.resolve();
  const active = () =>
    current === revision && session === getAuthSessionMark() && hasSettledAuthSession();
  for (let attempt = 0; active(); attempt++) {
    try {
      const response = await authFetch("/api/auth/account", { cache: "no-store" });
      if (response.ok) {
        const enabled = (await response.json())?.coding_enabled === true;
        if (active()) {
          if (enabled) useCodingAccess.setState({ enabled, unavailable: false });
          else reset(false);
        }
        return;
      }
      if (response.status === 429) break;
      if (response.status < 500) {
        if (active()) reset(false);
        return;
      }
    } catch {
      // Keep existing access and drafts unchanged on transport failure.
    }
    if (attempt || !active() || useCodingAccess.getState().enabled !== null) break;
    await new Promise((resolve) => setTimeout(resolve, 350));
  }
  if (active() && useCodingAccess.getState().enabled === null)
    useCodingAccess.setState({ unavailable: true });
}

export function retryCodingAccess() {
  if (!useCodingAccess.getState().unavailable) return;
  useCodingAccess.setState({ unavailable: false });
  void checkAccount();
}

export function revokeCodingAccess() {
  if (useCodingAccess.getState().enabled !== true) return;
  reset(false);
  void checkAccount();
}

/** One subscription at the authenticated shell. Token refresh preserves the mark. */
export function watchCodingAccess() {
  const clear = () => reset(false);
  const start = () => {
    reset(null);
    void checkAccount();
  };
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || (event.key === AUTH_TOKEN_KEY && !event.newValue)) clear();
    else if (event.key === AUTH_SESSION_MARK_KEY) {
      if (event.newValue) start();
      else clear();
    }
  };
  window.addEventListener("storage", onStorage);
  window.addEventListener("online", retryCodingAccess);
  window.addEventListener(AUTH_SESSION_CLEARED_EVENT, clear);
  window.addEventListener(AUTH_SESSION_STORED_EVENT, start);
  // A change in the installation's membership need not revoke the owner.
  const unsubscribe = subscribeLoginMode(checkAccount);
  start();
  return () => {
    unsubscribe();
    window.removeEventListener("storage", onStorage);
    window.removeEventListener("online", retryCodingAccess);
    window.removeEventListener(AUTH_SESSION_CLEARED_EVENT, clear);
    window.removeEventListener(AUTH_SESSION_STORED_EVENT, start);
    reset(null);
  };
}
