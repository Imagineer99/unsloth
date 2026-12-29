// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0
import assert from "node:assert/strict";
import test from "node:test";
import * as activity from "../src/features/coding/activity-model.ts";
import * as plan from "../src/features/coding/plan-model.ts";
import * as todos from "../src/features/coding/todos.ts";
import * as transcript from "../src/features/coding/transcript-model.ts";
import * as workspace from "../src/features/coding/workspace-model.ts";
import { runState, todoList } from "./helpers/coding-fixtures.ts";
import { jsxRuntime, open, react } from "./helpers/component-view.ts";
import { loadWithStubs } from "./helpers/module-stubs.ts";

type View = { Body: Parameters<typeof open>[0] };
const stubs = {
  react,
  "react/jsx-runtime": jsxRuntime,
  "lucide-react": new Proxy({}, { get: () => "svg" }),
  "@/lib/utils": {
    cn: (...classes: string[]) => classes.filter(Boolean).join(" "),
  },
  "./workspace-model": workspace,
  "./todos": todos,
  "./panel-empty": { PanelEmpty: "Empty" },
};
const { activityPanel } = loadWithStubs<{ activityPanel: View }>(
  new URL("../src/features/coding/panel-activity.tsx", import.meta.url),
  {
    ...stubs,
    "./activity-model": activity,
    "./transcript-model": transcript,
    "@/features/browser/store": { useBrowserStore: { getState: () => ({ fullView: false }) } },
    "./subagent-card": {
      useChildState: () => null,
    },
  },
);
const { planPanel } = loadWithStubs<{ planPanel: View }>(
  new URL("../src/features/coding/panel-plan.tsx", import.meta.url),
  {
    ...stubs,
    "./plan-card": { InlineCode: "InlineCode" },
    "./plan-model": plan,
    "./goal": {},
    "./ui": {},
    "@/components/markdown/markdown-preview": {},
  },
);

test("a completed task list opens from Activity and shows its steps without a Markdown plan", async () => {
  const state = runState(
    {},
    {
      todos: todoList([
        ["completed", "Read"],
        ["completed", "Edit"],
      ]),
    },
  );
  const targets: unknown[] = [];
  const host = {
    run: { getSnapshot: () => state },
    panel: { open: (target: unknown) => targets.push(target) },
  };
  const list = open(activityPanel.Body, () => ({ host }));
  await list.settle();
  assert.equal(list.find("h3", { children: "Plan" }).length, 0);
  assert.equal(list.find("span", { children: "Plan" }).length, 1);
  list.find("button")[0].props.onClick();
  assert.deepEqual(targets, [{ kind: "plan" }]);
  list.close();
  const steps = open(planPanel.Body, () => ({ host }));
  await steps.settle();
  assert.deepEqual(
    steps.find("InlineCode").map((item) => item.props.text),
    ["Read", "Edit"],
  );
  assert.equal(steps.find("div", { "data-step-status": "done" }).length, 2);
  steps.close();
});

test("an Activity call jumps to its folded group, then to the exact row when expanded", async () => {
  const state = runState({ rows: [
    { id: "thought", kind: "reasoning", text: "Read both files" },
    ...["first", "second"].map((id) => ({
      id,
      kind: "tool" as const,
      tool: {
        invocation_id: id, call_id: id, request_id: null, name: "shell", title: id,
        status: "running", output: "", clipped: false, quiet: false, row_group: null,
      },
    })),
  ] });
  const host = { run: { getSnapshot: () => state } };
  const list = open(activityPanel.Body, () => ({ host }));
  const events: string[] = [];
  let expanded = false;
  const viewport = {
    querySelector(selector: string) {
      const key = expanded ? "invocation:second" : "activity:row:thought";
      if (selector !== `[data-reading-key="${key}"]`) return null;
      return {
        scrollIntoView: () => events.push(key),
        querySelector: () => ({ focus: () => events.push("focus") }),
      };
    },
  };
  const prior = { document: globalThis.document, CSS: globalThis.CSS };
  Object.assign(globalThis, {
    document: { querySelector: (selector: string) =>
      selector === "[data-coding-transcript]" ? viewport : null },
    CSS: { escape: (text: string) => text },
  });
  try {
    await list.settle();
    const call = list.find("button", { title: "second" })[0];
    call.props.onClick();
    expanded = true;
    call.props.onClick();
    assert.deepEqual(events, ["activity:row:thought", "focus", "invocation:second", "focus"]);
  } finally {
    list.close();
    Object.assign(globalThis, prior);
  }
});
