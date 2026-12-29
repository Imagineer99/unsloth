// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import assert from "node:assert/strict";
import { register } from "node:module";
import test from "node:test";
import { codingSurface } from "../src/features/coding/panel-address.ts";
import { panelTabId } from "../src/features/coding/workspace-model.ts";

register("./helpers/browser-store-resolver.mjs", import.meta.url);
const { chatTabs, currentEntry, useBrowserStore } = await import(
  "../src/features/browser/store.ts"
);
const { serializeTabSession, parseTabSession } = await import(
  "../src/features/browser/tab-session.ts"
);
const state = useBrowserStore.getState;

test("Coding shares browser tabs, selection, ordering, reopening and session restore, scoped by conversation", () => {
  const chat = "coding:one";
  state().showChat(chat);
  state().newTab();
  const first = state().activeTabId!;
  const file = { kind: "file", path: "src/α:β.ts", line: null } as const;
  const agent = {
    kind: "agent",
    child: { handle: "worker:α", attempt: 2 },
  } as const;
  const open = (key: string, tab?: string) =>
    state().openSurface({ surface: "workspace", key }, tab);
  open(panelTabId(file), first);
  assert.equal(state().activeTabId, first);
  open(panelTabId(agent));
  const child = state().activeTabId!;
  open(panelTabId(agent));
  assert.equal(chatTabs(state()).length, 2);
  state().moveTab(child, 0);
  state().closeTab(child);
  assert.equal(state().activeTabId, first);
  state().reopenTab();
  const reopened = state().activeTabId;
  assert.equal(chatTabs(state())[0].id, reopened);
  const popup = state().openTabIn(chat, "https://example.org/", {
    background: true,
  });
  assert.equal(state().activeTabId, reopened);
  assert.equal(chatTabs(state())[2].id, popup);
  state().showChat("single:one");
  assert.ok(
    chatTabs(state()).every((tab) => currentEntry(tab).kind === "newtab"),
  );
  state().showChat(chat);
  assert.equal(state().activeTabId, reopened);
  const session = parseTabSession(serializeTabSession(state()));
  assert.deepEqual(
    session.tabs
      .filter((tab) => tab.chat === chat)
      .map((tab) => {
        const entry = currentEntry(tab);
        return entry.kind === "surface" && entry.surface === "workspace"
          ? codingSurface(entry.key)
          : entry.kind;
      }),
    [agent, file, "web"],
  );
  assert.equal(session.chats[chat].activeTabId, reopened);
});

test("unknown or malformed Coding surfaces never select an agent", () => {
  for (const key of [
    "agent:",
    "agent:null",
    'agent:["",-1]',
    'agent:["id","1"]',
    "future",
  ])
    assert.equal(codingSurface(key), null);
});
