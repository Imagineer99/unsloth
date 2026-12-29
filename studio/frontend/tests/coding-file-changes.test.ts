// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0
import assert from "node:assert/strict";
import test from "node:test";
import {
  type FileChangeFile,
  MAX_DIFF_CHARACTERS,
  MAX_DIFF_LINES,
  codingRowSize,
  reportedUnifiedDiffSections,
} from "../src/features/coding/file-changes.ts";
import {
  projectTranscript,
  latestWindow,
} from "../src/features/coding/transcript-model.ts";
import type { CodingRow } from "../src/features/coding/run-types.ts";

const changed = (overrides: Partial<FileChangeFile> = {}): FileChangeFile => ({
  path: "src/example.ts",
  status: "updated",
  additions: 1,
  deletions: 1,
  binary: false,
  partial: false,
  truncated: false,
  hunks: [
    {
      lines: [
        { old_line: 7, new_line: 7, kind: "context", content: "unchanged\n" },
        { old_line: 8, new_line: null, kind: "removed", content: "before\n" },
        { old_line: null, new_line: 8, kind: "added", content: "after\n" },
      ],
    },
  ],
  ...overrides,
});

test("unified diff uses supplied paths, hunk positions and chronological lines only", () => {
  assert.deepEqual(reportedUnifiedDiffSections(changed()), [
    "--- src/example.ts\n+++ src/example.ts\n@@ -7,2 +7,2 @@\n unchanged\n-before\n+after\n",
  ]);
});
test("opposite EOF-newline changes remain distinguishable without inventing truncated EOF facts", () => {
  const newlineChange = (before: string, after: string, truncated = false) =>
    reportedUnifiedDiffSections(
      changed({
        truncated,
        hunks: [
          {
            lines: [
              { old_line: 1, new_line: null, kind: "removed", content: before },
              { old_line: null, new_line: 1, kind: "added", content: after },
            ],
          },
        ],
      }),
    ).join("");
  const added = newlineChange("value", "value\n");
  const removed = newlineChange("value\n", "value");
  assert.ok(added.includes("-value\n\\ No newline at end of file\n+value\n"));
  assert.ok(removed.includes("-value\n+value\n\\ No newline at end of file\n"));
  assert.notEqual(added, removed);
  assert.doesNotMatch(newlineChange("clipped", "value\n", true), /No newline/);
});

test("binary and metadata-only changes never fabricate textual content", () => {
  assert.deepEqual(reportedUnifiedDiffSections(changed({ binary: true })), []);
  assert.deepEqual(
    reportedUnifiedDiffSections(
      changed({ hunks: [], additions: null, deletions: null }),
    ),
    [],
  );
});
test("partial hunks with unavailable positions do not invent complete ranges", () => {
  const file = changed({
    partial: true,
    hunks: [
      {
        lines: [
          {
            old_line: null,
            new_line: null,
            kind: "added",
            content: "supplied excerpt",
          },
        ],
      },
    ],
  });
  assert.match(reportedUnifiedDiffSections(file).join(""), /@@ -\?,\? \+\?,\? @@/);
  assert.match(reportedUnifiedDiffSections(file).join(""), /\+supplied excerpt/);
});
test("created/deleted empty sides use their reported operation, not workspace data", () => {
  const created = changed({
    status: "created",
    hunks: [
      {
        lines: [{ old_line: null, new_line: 1, kind: "added", content: "new" }],
      },
    ],
  });
  assert.match(
    reportedUnifiedDiffSections(created).join(""),
    /^--- \/dev\/null\n\+\+\+ src\/example.ts\n@@ -0,0 \+1,1 @@/,
  );
  const deleted = changed({
    status: "deleted",
    hunks: [
      {
        lines: [
          { old_line: 1, new_line: null, kind: "removed", content: "old" },
        ],
      },
    ],
  });
  assert.match(
    reportedUnifiedDiffSections(deleted).join(""),
    /^--- src\/example.ts\n\+\+\+ \/dev\/null\n@@ -1,1 \+0,0 @@/,
  );
});
function row(id: string, file: FileChangeFile, historical = false): CodingRow {
  return {
    id,
    kind: "tool",
    historical,
    tool: {
      invocation_id: `inv-${id}`,
      call_id: `call-${id}`,
      request_id: "request",
      name: "edit_file",
      title: "Edit file",
      status: "completed",
      output: "Actual output",
      clipped: false,
      quiet: false,
      row_group: { key: "native-group", label: "Edits", item: file.path },
      output_profile: { kind: "file_change", files: [file], truncated: false },
    },
  };
}
test("repeated edits remain separate even with the same native group and path", () => {
  const first = row("one", changed());
  const second = row(
    "two",
    changed({
      hunks: [
        {
          lines: [
            { old_line: 8, new_line: null, kind: "removed", content: "after" },
            { old_line: null, new_line: 8, kind: "added", content: "third" },
          ],
        },
      ],
    }),
    true,
  );
  const [group] = projectTranscript([first, second], latestWindow());
  assert.equal(group.kind, "activity");
  if (group.kind !== "activity") return;
  // One chronological activity tree, two separate invocations, rows unmodified.
  const projected = group.items.map((item) => item.row);
  assert.equal(projected.length, 2);
  assert.deepEqual(
    projected.map((item) => item.tool?.invocation_id),
    ["inv-one", "inv-two"],
  );
  assert.deepEqual(
    projected.map((item) => item.tool?.call_id),
    ["call-one", "call-two"],
  );
  assert.equal(projected[1].historical, true);
  assert.equal(projected[0], first);
  assert.deepEqual(
    projected[0].tool?.output_profile,
    first.tool?.output_profile,
  );
  // Same path edited twice is one distinct reported file.
  assert.equal(group.summary.text, "Called 2 tools");
});
test("structured effects count toward the ephemeral transcript budget and no-profile output remains real", () => {
  const withProfile = row("one", changed());
  assert.ok(withProfile.tool);
  assert.ok(codingRowSize(withProfile) > withProfile.tool.output.length);
  const noProfile = {
    ...withProfile,
    tool: { ...withProfile.tool, output_profile: null },
  };
  assert.equal(codingRowSize(noProfile), "Actual output".length);
  const [only] = projectTranscript([noProfile], latestWindow());
  assert.equal(
    only.kind === "activity" ? only.items[0].row.tool?.output : null,
    "Actual output",
  );
});

function sectionOracle(file: FileChangeFile, expected: string): string[] {
  const before = structuredClone(file);
  const sections = reportedUnifiedDiffSections(file);
  assert.equal(
    sections.join(""),
    expected,
    "Sections must preserve every supplied unified character exactly once",
  );
  for (const section of sections) {
    assert.ok(section.length > 0);
    assert.ok(section.length <= MAX_DIFF_CHARACTERS);
    assert.ok(Buffer.byteLength(section, "utf8") <= MAX_DIFF_CHARACTERS);
    assert.ok(section.split("\n").length <= MAX_DIFF_LINES);
    assert.doesNotMatch(
      section,
      /[\uD800-\uDBFF]$|^[\uDC00-\uDFFF]/,
      "Section edges must not split a Unicode scalar",
    );
  }
  assert.deepEqual(
    file,
    before,
    "Formatting must not mutate the supplied report",
  );
  return sections;
}

test("bounded diff sections preserve the complete 450-line supplied tail without inventing ranges", () => {
  const contents = Array.from(
    { length: 450 },
    (_, index) => `SYNTHETIC_LARGE_${index.toString().padStart(3, "0")}\n`,
  );
  const file = changed({
    partial: true,
    truncated: true,
    hunks: [
      {
        lines: contents.map((content, index) => ({
          old_line: null,
          new_line: index + 1,
          kind: "added",
          content,
        })),
      },
    ],
  });
  const sections = sectionOracle(
    file,
    `--- src/example.ts\n+++ src/example.ts\n@@ -?,? +1,450 @@\n${contents.map((content) => `+${content}`).join("")}`,
  );
  assert.ok(sections.length > 1);
  assert.doesNotMatch(sections[0], /SYNTHETIC_LARGE_449/);
  const tail = sections.at(-1);
  assert.ok(tail);
  assert.match(tail, /SYNTHETIC_LARGE_449/);
  assert.doesNotMatch(sections.join(""), /No newline/);
});

test("oversized single diff lines and headers remain accessible, including Unicode and EOF evidence", () => {
  const path = `reported/${"界🙂".repeat(6000)}`;
  const content = `begin-${"界🙂".repeat(10000)}-supported-tail`;
  const file = changed({
    path,
    hunks: [
      { lines: [{ old_line: null, new_line: 19, kind: "added", content }] },
    ],
  });
  const sections = sectionOracle(
    file,
    `--- ${path}\n+++ ${path}\n@@ -?,? +19,1 @@\n+${content}\n\\ No newline at end of file\n`,
  );
  assert.ok(sections.length > 5);
  const tail = sections.at(-1);
  assert.ok(tail);
  assert.match(tail, /-supported-tail\n\\ No newline at end of file\n$/);
});

test("diff sections preserve embedded newlines, CRLF, unknown partial ranges and chronological hunk boundaries", () => {
  const content = `first\r\n${"supplied embedded line\n".repeat(900)}last\n`;
  const file = changed({
    partial: true,
    hunks: [
      { lines: [{ old_line: null, new_line: null, kind: "context", content }] },
      {
        lines: [
          { old_line: 7, new_line: null, kind: "removed", content: "old" },
          { old_line: null, new_line: 9, kind: "added", content: "new\r\n" },
        ],
      },
    ],
  });
  sectionOracle(
    file,
    `--- src/example.ts\n+++ src/example.ts\n@@ -?,? +?,? @@\n ${content}@@ -7,1 +9,1 @@\n-old\n\\ No newline at end of file\n+new\r\n`,
  );
});

test("section boundaries obey both limits at exact byte and line edges without empty or lost content", () => {
  for (const length of [
    MAX_DIFF_CHARACTERS - 1,
    MAX_DIFF_CHARACTERS,
    MAX_DIFF_CHARACTERS + 1,
    MAX_DIFF_CHARACTERS * 3,
    MAX_DIFF_LINES - 1,
    MAX_DIFF_LINES,
    MAX_DIFF_LINES + 1,
  ]) {
    for (const content of ["x".repeat(length), "x\n".repeat(length)]) {
      const file = changed({
        truncated: true,
        hunks: [
          {
            lines: [{ old_line: null, new_line: null, kind: "added", content }],
          },
        ],
      });
      sectionOracle(
        file,
        `--- src/example.ts\n+++ src/example.ts\n@@ -?,? +?,? @@\n+${content.replace(/\n$/, "")}\n`,
      );
    }
  }
});
