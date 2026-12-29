// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import assert from "node:assert/strict";
import test from "node:test";
import { create } from "zustand";
import type * as Access from "../src/features/auth/coding-access.ts";
import type * as Entry from "../src/features/coding/coding-entry.tsx";
import {
  createRuntimeMaintenance,
  type CodingRuntimeStatus,
} from "../src/features/coding/runtime-maintenance.ts";
import { loadWithStubs, stubJsxRuntime } from "./helpers/module-stubs.ts";

const settled = () => new Promise<void>((resolve) => setImmediate(resolve));

test("the shell checks only the account and discards stale grants at session boundaries", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const previous = globalThis.window;
  const browser = new EventTarget();
  globalThis.window = browser as unknown as Window & typeof globalThis;
  let session: string | null = "owner";
  const urls: string[] = [];
  const replies: ((value: Response) => void)[] = [];
  const { useCodingAccess, watchCodingAccess, revokeCodingAccess } = loadWithStubs<typeof Access>(
    new URL("../src/features/auth/coding-access.ts", import.meta.url),
    {
      zustand: { create },
      "./api": {
        authFetch(url: string) {
          urls.push(url);
          return new Promise<Response>((resolve) => replies.push(resolve));
        },
      },
      "./session": {
        AUTH_SESSION_MARK_KEY: "mark",
        AUTH_TOKEN_KEY: "token",
        AUTH_SESSION_STORED_EVENT: "stored",
        AUTH_SESSION_CLEARED_EVENT: "cleared",
        getAuthSessionMark: () => session,
        hasSettledAuthSession: () => session !== null,
      },
      "./login-client": {
        subscribeLoginMode(listener: () => void) {
          browser.addEventListener("policy", listener);
          return () => browser.removeEventListener("policy", listener);
        },
      },
    },
  );
  const { getState } = useCodingAccess;
  const stop = watchCodingAccess();
  try {
    await settled();
    assert.deepEqual(urls, ["/api/auth/account"]);
    assert.equal(getState().enabled, null);
    session = "other";
    browser.dispatchEvent(Object.assign(new Event("storage"), { key: "mark", newValue: session }));
    await settled();
    replies[1](Response.json({}));
    replies[0](Response.json({ coding_enabled: true }));
    await settled();
    assert.deepEqual(getState(), { enabled: false, ready: false, unavailable: false });

    session = "owner";
    browser.dispatchEvent(new Event("stored"));
    await settled();
    replies[2](Response.json({ coding_enabled: true }));
    await settled();
    assert.deepEqual(getState(), { enabled: true, ready: false, unavailable: false });
    useCodingAccess.setState({ ready: true });
    browser.dispatchEvent(new Event("policy"));
    await settled();
    assert.equal(getState().ready, true);
    replies[3](Response.json({ coding_enabled: true }));
    await settled();
    assert.equal(getState().ready, true);
    browser.dispatchEvent(new Event("policy"));
    await settled();
    replies[4](new Response(null, { status: 503 }));
    await settled();
    assert.deepEqual(getState(), { enabled: true, ready: true, unavailable: false });
    revokeCodingAccess();
    assert.equal(getState().ready, false);
    await settled();
    replies[5](Response.json({ coding_enabled: false }));
    await settled();
    assert.equal(getState().enabled, false);

    browser.dispatchEvent(new Event("policy"));
    await settled();
    session = null;
    browser.dispatchEvent(new Event("cleared"));
    replies[6](Response.json({ coding_enabled: true }));
    await settled();
    assert.deepEqual(getState(), { enabled: false, ready: false, unavailable: false });
    assert.deepEqual(urls, Array(7).fill("/api/auth/account"));

    session = "returning";
    browser.dispatchEvent(new Event("stored"));
    await settled();
    replies[7](new Response(null, { status: 503 }));
    await settled();
    assert.equal(getState().enabled, null, "a transient failure must not redirect a saved link");
    t.mock.timers.tick(500);
    await settled();
    replies[8](new Response(null, { status: 502 }));
    await settled();
    assert.deepEqual(getState(), { enabled: null, ready: false, unavailable: true });
    browser.dispatchEvent(new Event("online"));
    await settled();
    replies[9](Response.json({ coding_enabled: true }));
    await settled();
    assert.deepEqual(getState(), { enabled: true, ready: false, unavailable: false });

    browser.dispatchEvent(new Event("stored"));
    await settled();
    replies[10](new Response(null, { status: 503 }));
    await settled();
    session = null;
    browser.dispatchEvent(new Event("cleared"));
    t.mock.timers.tick(500);
    await settled();
    assert.equal(replies.length, 11, "logout abandons the pending retry");
    assert.equal(getState().enabled, false);
  } finally {
    stop();
    globalThis.window = previous;
  }
});

test("warm setup is rechecked promptly and a cold start backs off until unmounted", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let checks = 0;
  const maintenance = createRuntimeMaintenance({
    readStatus: async () => {
      checks++;
      return { state: "not_started", generation: 1, cleanup: null, setup: { state: "checking" } };
    },
    restart: async () => { throw new Error("inspection must never restart Code"); },
  });
  const stop = maintenance.poll({ ready: false });
  t.mock.timers.tick(250);
  await settled();
  assert.equal(checks, 1);
  t.mock.timers.tick(400);
  await settled();
  assert.equal(checks, 2);
  t.mock.timers.tick(500);
  await settled();
  assert.equal(checks, 2, "slow installers do not need rapid polling");
  stop();
  const mounted = maintenance.poll({ ready: true });
  t.mock.timers.tick(2999);
  await settled();
  assert.equal(checks, 2);
  t.mock.timers.tick(1);
  await settled();
  assert.equal(checks, 3);
  mounted();
  t.mock.timers.tick(6000);
  await settled();
  assert.equal(checks, 3);
});

test("only explicit setup readiness admits the workspace and leaving closes it", async () => {
  let setup: CodingRuntimeStatus["setup"];
  let phase: CodingRuntimeStatus["state"] = "not_started";
  const maintenance = createRuntimeMaintenance({
    readStatus: async () => ({ state: phase, generation: 1, cleanup: null, setup }),
    restart: async () => { throw new Error("setup must never restart Code"); },
  });
  const access = create(() => ({ enabled: true, ready: false }));
  let unmount = () => {};
  const { CodingEntry } = loadWithStubs<typeof Entry>(
    new URL("../src/features/coding/coding-entry.tsx", import.meta.url),
    {
      "react/jsx-runtime": stubJsxRuntime(),
      react: {
        useEffect() {},
        useLayoutEffect(effect: () => () => void) { unmount = effect(); },
        useSyncExternalStore: maintenance.getSnapshot,
      },
      "@tanstack/react-router": { lazyRouteComponent: () => "page" },
      "@/components/app-readiness": { useAppShellReadySignal: () => () => {} },
      "@/features/auth/coding-access": {
        useCodingAccess: Object.assign(() => access.getState().ready, access),
      },
      "./shared-session": { codingMaintenance: maintenance },
    },
  );
  CodingEntry();
  await settled();
  assert.equal(access.getState().ready, false);
  for (const state of ["checking", "missing", "incompatible", "ready"] as const) {
    setup = { state };
    await maintenance.refresh();
    assert.equal(access.getState().ready, state === "ready");
  }
  phase = "restarting";
  setup = undefined;
  await maintenance.refresh();
  assert.equal(access.getState().ready, true, "restart keeps the draft mounted");
  phase = "running";
  setup = { state: "checking" };
  await maintenance.refresh();
  assert.equal(access.getState().ready, true);
  setup = { state: "incompatible" };
  await maintenance.refresh();
  assert.equal(access.getState().ready, false);
  setup = { state: "ready" };
  await maintenance.refresh();
  maintenance.invalidate();
  assert.equal(access.getState().ready, true, "an open chat can refresh in place");
  unmount();
  await maintenance.refresh();
  assert.equal(access.getState().ready, false);
});

test("Git needs a fresh plugin check for the current runtime generation", async () => {
  let status: CodingRuntimeStatus = {
    state: "running", generation: 4, cleanup: null, setup: { state: "ready" },
  };
  const runtime = createRuntimeMaintenance({
    readStatus: async () => status,
    restart: async () => {
      status = { state: "restarting", generation: 5, cleanup: null };
      return status;
    },
  });
  await runtime.refresh();
  assert.equal(runtime.getGitGeneration(), null);
  status = { ...status, git_workspace: true };
  await runtime.refresh();
  assert.equal(runtime.getGitGeneration(), 4);
  const restarting = runtime.restart();
  assert.equal(runtime.getGitGeneration(), null);
  await restarting;
  assert.equal(runtime.getGitGeneration(), null);
  status = { ...status, state: "running", setup: { state: "ready" }, git_workspace: false };
  await runtime.refresh();
  assert.equal(runtime.getGitGeneration(), null);
  status = { ...status, git_workspace: true };
  await runtime.refresh();
  assert.equal(runtime.getGitGeneration(), 5);
  runtime.invalidate();
  assert.equal(runtime.getGitGeneration(), null);
});
