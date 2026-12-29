// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import assert from "node:assert/strict";
import { register } from "node:module";
import test from "node:test";

import { readSrc, registerBundlerResolver } from "./helpers/kit.ts";

registerBundlerResolver();
register("./helpers/browser-store-resolver.mjs", import.meta.url);
const { useBrowserStore } = await import("../src/features/browser/store.ts");
const { taskListMarkdown } = await import("../src/features/chat/lib/task-list.ts");
const { useSelectionQuotes } = await import("../src/features/chat/quotes/selection-quotes-store.ts");
const { askInSideChat, sendToMainChat, setMainChat, takeSideChatQuotes } = await import(
  "../src/features/chat/side-chat-return.ts"
);

test("a side chat reply joins its own chat's next message as a quote, never another chat's", () => {
  let shown = "chat-a";
  setMainChat({ chat: () => shown, composerKey: () => "item-a" });
  try {
    assert.equal(sendToMainChat("chat-a", "  The answer is 42.  "), true);
    assert.deepEqual(
      useSelectionQuotes.getState().byThread["item-a"]?.map((quote) => quote.text),
      ["The answer is 42."],
    );
    shown = "chat-b";
    assert.equal(sendToMainChat("chat-a", "Late reply"), false);
    assert.equal(sendToMainChat("chat-b", "   "), false);
    assert.equal(useSelectionQuotes.getState().byThread["item-a"]?.length, 1);
  } finally {
    setMainChat(null);
    useSelectionQuotes.getState().clear("item-a");
  }
  assert.equal(sendToMainChat("chat-a", "No main chat"), false);
});

test("the plan copies and saves as Markdown task items", () => {
  assert.equal(
    taskListMarkdown(
      [
        { step: "Load the data", status: "completed" },
        { step: "Fit the\nmodel", status: "in_progress" },
        { step: "Report", status: "pending" },
      ],
      "Plan",
    ),
    "# Plan\n\n- [x] Load the data\n- [ ] Fit the model\n- [ ] Report\n",
  );
});

test("deep research opens in the panel on start only while the new tab's switch is on", () => {
  const store = readSrc("features/chat/stores/research-run-store.ts");
  assert.match(
    store,
    /if \(usePanelPrefs\.getState\(\)\.openResearchOnStart\) \{\s*useResearchRunStore\.getState\(\)\.openPanel\(run\.id\);/,
  );
});

test("Ask in side chat hands a selection to that chat's side chat once", () => {
  const store = useBrowserStore.getState();
  store.showChat("chat-a");
  askInSideChat("  grew 12%  ");
  const a = useBrowserStore.getState().activeTabId;
  store.showChat("chat-b");
  askInSideChat("other chat");
  const b = useBrowserStore.getState().activeTabId;
  assert.ok(a && b && a !== b);
  assert.deepEqual(takeSideChatQuotes(a), ["grew 12%"]);
  assert.deepEqual(takeSideChatQuotes(a), []);
  assert.deepEqual(takeSideChatQuotes(b), ["other chat"]);
});
