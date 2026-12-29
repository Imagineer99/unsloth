// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0
import assert from "node:assert/strict";
import test from "node:test";
import {
  activityCalls,
  changedPaths,
  panelActivity,
  sourceUrls,
} from "../src/features/coding/activity-model.ts";
import type { CodingRow } from "../src/features/coding/run-types.ts";
import { childAttempt, runState } from "./helpers/coding-fixtures.ts";

function call(
  id: string,
  status: string,
  extra: Partial<NonNullable<CodingRow["tool"]>> = {},
): CodingRow {
  return {
    id,
    kind: "tool",
    tool: {
      invocation_id: id,
      call_id: id,
      request_id: null,
      name: "shell",
      title: `Run ${id}`,
      status,
      output: "",
      clipped: false,
      quiet: false,
      row_group: null,
      ...extra,
    },
  };
}

test("Activity lists running calls first in order, then finished ones newest first", () => {
  const rows = [
    call("a", "completed"),
    call("b", "running"),
    call("c", "failed"),
    call("d", "completed", { outcome: { kind: "denied", reason: null } }),
    call("e", "running"),
    call("quiet", "running", { quiet: true }),
    { id: "text", kind: "assistant", text: "hi" } as CodingRow,
  ];
  const { running, finished } = activityCalls(rows);
  assert.deepEqual(running.map((item) => item.key), ["invocation:b", "invocation:e"]);
  assert.deepEqual(finished.map((item) => [item.key, item.state]), [
    ["invocation:d", "failed"],
    ["invocation:c", "failed"],
    ["invocation:a", "done"],
  ]);
});

test("Activity shows one verb and one subject even when the native title contains both", () => {
  const { finished } = activityCalls([
    call("read", "completed", { title: "Read: 2 files", argument: "2 files" }),
    call("edit", "completed", { title: "Edit: demo.py", target_path: "src/demo.py" }),
    call("child", "completed", { title: "Explore: Check tests", argument: "Check tests" }),
    call("shell", "completed", { title: "Run command", display_kind: "shell", argument: "git status" }),
    call("denied", "failed", { title: "Blocked", target_path: "src/demo.py" }),
  ]);
  assert.deepEqual(finished.map(({ title, detail }) => [title, detail]), [
    ["Blocked", "src/demo.py"],
    ["Run", "git status"],
    ["Explore", "Check tests"],
    ["Edit", "src/demo.py"],
    ["Read", "2 files"],
  ]);
});

test("Summary outputs are the files the chat changed, newest first, each once", () => {
  const file = (path: string) => ({
    path,
    status: "modified",
    additions: 1,
    deletions: 0,
    hunks: [],
    binary: false,
    partial: false,
    truncated: false,
  });
  const rows = [
    call("a", "completed", { output_profile: { kind: "file_change", files: [file("src/a.ts")], truncated: false } }),
    call("b", "completed", { output_profile: { kind: "file_change", files: [file("src/b.ts"), file("src/a.ts")], truncated: false } }),
    call("c", "running", { target_path: "src/c.ts" }),
  ];
  assert.deepEqual(changedPaths(rows), ["src/c.ts", "src/b.ts", "src/a.ts"]);
});

test("Summary sources are URLs the chat's calls named, never file edits", () => {
  const rows = [
    call("a", "completed", { argument: "curl -s https://example.com/api?x=1" }),
    call("b", "completed", { title: "Fetch https://docs.unsloth.ai/basics" }),
    call("c", "completed", { argument: "https://example.com/api?x=1" }),
    call("d", "completed", { display_kind: "file_change", title: "Edit https://not.a.source" }),
  ];
  assert.deepEqual(sourceUrls(rows), ["https://example.com/api?x=1", "https://docs.unsloth.ai/basics"]);
});

test("the launcher and Summary offer a plan before it has a task list", () => {
  const state = runState({}, {
    plan: {
      id: "p", name: "Read the project", path: "plan.md", markdown: "# Plan",
      status: "review_pending", revision: "a",
    },
  });
  assert.deepEqual(panelActivity(state), { hasPlan: true, agents: [], hasActivity: true });
});

test("only calls and subagents shown in Activity make it available", () => {
  const state = runState({ rows: [call("quiet", "running", { quiet: true })] });
  const children = [
    childAttempt("historical", { historical: true }),
    childAttempt("done", { status: "completed" }),
  ];
  assert.equal(panelActivity(state, children).hasActivity, false);
  const live = panelActivity(state, [...children, childAttempt("working")]);
  assert.equal(live.hasActivity, true);
  assert.deepEqual(live.agents.map((agent) => agent.identity.handle), ["working"]);
  assert.equal(panelActivity(runState({ rows: [call("visible", "completed")] })).hasActivity, true);
});
