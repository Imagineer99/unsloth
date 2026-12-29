// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0
import assert from "node:assert/strict";
import test from "node:test";
import * as listHeight from "../src/features/chat/utils/chat-search-list-height.ts";
import * as tabs from "../src/features/chat/utils/chat-search-tabs.ts";
import * as match from "../src/lib/search-match.ts";
import { jsxRuntime, open, react, zustandCreate } from "./helpers/component-view.ts";
import { loadWithStubs } from "./helpers/module-stubs.ts";

test("Code searches every scoped row without mounting Studio catalogs or offering Studio actions", async (t) => {
  const store = zustandCreate((set) => ({ isOpen: true, close: () => set({ isOpen: false }) }));
  const { ChatSearchDialog } = loadWithStubs<{ ChatSearchDialog: Parameters<typeof open>[0] }>(
    new URL("../src/features/chat/components/chat-search-dialog.tsx", import.meta.url),
    {
      react: { ...react, memo: (c: unknown) => c, useDeferredValue: (q: string) => q },
      "react/jsx-runtime": jsxRuntime,
      "react-dom": {},
      cmdk: { Command: { Input: "input", Item: "item" } },
      "lucide-react": {},
      "@hugeicons/core-free-icons": {},
      "@hugeicons/react": {},
      "@tanstack/react-router": { useNavigate: () => assert.fail },
      "@/components/ui/command": {
        Command: "command",
        CommandDialog: "dialog",
        CommandGroup: "group",
        CommandList: "list",
      },
      "@/components/ui/dropdown-menu": {},
      "@/components/command-palette-helpers": {},
      "@/components/segmented-control": {},
      "@/lib/copy-to-clipboard": {},
      "@/lib/copy-icon": {},
      "@/lib/toast": {},
      "@/lib/hugeicons-derived": {},
      "@/lib/build-later": { useBuilt: () => "built" },
      "@/lib/utils": { cn: (...args: string[]) => args.join(" ") },
      "@/lib/project-icon": {},
      "@/lib/search-match": match,
      "@/i18n": { useT: () => (key: string) => key },
      "@/features/settings/hooks/use-shortcut": {
        useShortcut: () => {},
        useShortcutAvailable: () => true,
      },
      "@/features/hub/lib/hidden-models": {},
      "@/features/hub/inventory/use-hub-inventory": { useHubInventory: assert.fail },
      "@/features/library/file-kind": {},
      "../hooks/use-chat-projects": { useChatProjects: assert.fail },
      "../hooks/use-chat-sidebar-items": { useChatSidebarItems: assert.fail },
      "../hooks/use-chat-search-index": {
        useChatSearchIndex: assert.fail,
        chatSearchIndexHasRows: assert.fail,
      },
      "../hooks/use-chat-search-sources": { useChatSearchSources: assert.fail },
      "../hooks/use-unloaded-chat-matches": {
        useUnloadedChatMatches: (_query: string, ids: string[]) => {
          assert.deepEqual(ids, []);
          return { loading: false };
        },
      },
      "../stores/chat-search-store": { useChatSearchStore: store },
      "../stores/chat-row-actions-store": { useChatRowActionsStore: () => null },
      "../stores/pinned-projects-store": { usePinnedProjectsStore: () => null },
      "../utils/chat-search-list-height": listHeight,
      "../utils/chat-search-tabs": tabs,
    },
  );
  const opened: number[] = [];
  const rows = Array.from({ length: 8 }, (_, i) => ({
    key: `code:${i}`,
    kind: "chats",
    title: `Title ${i}`,
    time: i,
    haystack: `title ${i} /project-${i}`,
    icon: [],
    open: () => opened.push(i),
  }));
  const view = open(ChatSearchDialog, () => ({
    scope: { rows, placeholder: "Find Code", loading: false },
  }));
  t.after(view.close);
  await view.settle();
  assert.equal(view.find("div", { role: "tablist" }).length, 0);
  assert.equal(view.find("item").length, rows.length);
  view.find("input", { placeholder: "Find Code" })[0].props.onValueChange("Project-7");
  await view.settle();
  assert.equal(view.find("item").length, 1);
  view.find("item", { value: "code:7" })[0].props.onSelect();
  assert.deepEqual(opened, [7]);
  assert.equal(store.getState().isOpen, false);
});
