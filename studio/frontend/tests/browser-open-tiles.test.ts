// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import assert from "node:assert/strict";
import { register } from "node:module";
import { readFileSync } from "node:fs";
import { test } from "node:test";

register("./helpers/browser-store-resolver.mjs", import.meta.url);
const CHAT_KEY = "unsloth_panel_open_tiles";
const saved = new Map([
  [CHAT_KEY, JSON.stringify({ state: { order: ["activity", "runSettings"], hidden: ["files"] }, version: 1 })],
]);
const localStorage = {
  getItem: (key: string) => saved.get(key) ?? null,
  setItem: (key: string, value: string) => saved.set(key, value),
  removeItem: (key: string) => saved.delete(key),
};
Object.assign(globalThis, { localStorage, window: { localStorage } });
const { DEFAULT_TILE_ORDER, arrangeTiles, createOpenTilesStore, useOpenTilesStore } = await import("../src/features/browser/open-tiles-store.ts");

test("Code can reorder and hide shared launchers without overwriting existing Chat pins", () => {
  const chat = useOpenTilesStore.getState();
  assert.deepEqual(chat.order, ["activity", "runSettings"]);
  assert.deepEqual(chat.hidden, ["files"]);
  const before = saved.get(CHAT_KEY);
  const code = createOpenTilesStore("test_code_tiles", ["activity", "files", "agents"] as const);
  code.getState().move("agents", "activity");
  code.getState().setShown("activity", false);
  assert.deepEqual(code.getState().order, ["agents", "activity", "files"]);
  assert.deepEqual(code.getState().hidden, ["activity"]);
  const reopened = createOpenTilesStore("test_code_tiles", ["activity", "files", "agents"] as const);
  assert.deepEqual(reopened.getState().order, code.getState().order);
  assert.deepEqual(reopened.getState().hidden, ["activity"]);
  reopened.getState().reset();
  assert.equal(saved.get(CHAT_KEY), before);
  assert.equal(useOpenTilesStore.getState(), chat);
  chat.reset();
});

test("tiles keep the default order until the reader moves one; new tiles join at the end", () => {
  assert.deepEqual(arrangeTiles(["runSettings", "plan", "side"], null), ["runSettings", "plan", "side"]);
  assert.deepEqual(arrangeTiles(["runSettings", "plan", "side", "files"], ["side", "runSettings"]), ["side", "runSettings", "plan", "files"]);
  // A placed tile this chat cannot show is skipped, not left as a gap.
  assert.deepEqual(arrangeTiles(["plan"], ["side", "plan"]), ["plan"]);
});

test("pinning, moving and resetting", () => {
  const store = useOpenTilesStore.getState();
  store.reset();
  store.setShown("plan", false);
  store.setShown("plan", false);
  assert.deepEqual(useOpenTilesStore.getState().hidden, ["plan"]);
  store.move("side", "runSettings");
  assert.deepEqual(useOpenTilesStore.getState().order?.slice(0, 2), ["side", "runSettings"]);
  store.move("runSettings", null);
  assert.equal(useOpenTilesStore.getState().order?.at(-1), "runSettings");
  assert.equal(useOpenTilesStore.getState().order?.length, DEFAULT_TILE_ORDER.length);
  store.setShown("plan", true);
  store.reset();
  assert.deepEqual(useOpenTilesStore.getState(), { ...useOpenTilesStore.getState(), order: null, hidden: [] });
});

test("the Open menu leads with Customize, then lists every tile with a pin", () => {
  const src = readFileSync(new URL("../src/features/browser/surface-tab.tsx", import.meta.url), "utf8");
  assert.match(src, /<TileMenuRow tile=\{tile\} shown=\{isShown\(tile\.id\)\} store=\{store\} \/>/);
  assert.match(src, /<DropdownMenuItem onSelect=\{\(\) => setEditing\(true\)\}>/);
  assert.doesNotMatch(src, /resetTiles/);
  // Hooks of each view run in their own component, so the registry filling later never reorders hooks.
  assert.match(src, /function ViewTarget<Id extends string>\([\s\S]*?const target = view\.useTarget\(\);/);
});
