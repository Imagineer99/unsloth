// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

// Harness for tests/studio/playwright_coding_transcript.mjs: production Coding
// transcript blocks, projection and reader, fed a scripted native stream.

import "./src/index.css";

import { TooltipProvider } from "@/components/ui/tooltip";
/* eslint-disable no-restricted-imports -- a harness renders the transcript's own modules. */
import type { CodingRow } from "@/features/coding/run-types";
import { DisclosureMemory } from "@/features/coding/tool-report";
import { TranscriptBlocks } from "@/features/coding/transcript";
import {
  createTranscriptProjection,
  latestWindow,
} from "@/features/coding/transcript-model";
import { createTranscriptReader } from "@/features/coding/transcript-reader";
/* eslint-enable no-restricted-imports */
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

const REQUEST = "req-1";

const REASONING = `The user wants a small 3D scene. Plan:

- Sleigh flyby: enters from the far edge at altitude ~60, sweeps over the village, then circles overhead (radius ~40 around the village center, altitude ~30) for 20+ seconds. The circling can continue indefinitely (loop),
- Present drop: present falls from the sleigh with gravity, lands with a small snow puff (particle burst), plus a vertical light beam/marker so it's visible.
- Pickup: proximity < 1.5 → present attaches in front of the child's hands, hint updates.
- Ring: golden torus lying flat? "Golden ring in a clearing" — a glowing gold ring standing or lying flat on the ground.
- Car: glossy red convertible — built from primitives: body (rounded box), hood, windshield, seats, wheels (cylinders), chrome trim.

**Files:**

- index.html (canvas, HUD, play overlay)
- src/main.js — bootstrap, loop
- Maybe split into modules: world.js (village, trees, snowmen, lights), actors.js, input.js

Keep it manageable: a few modules.

**Verification with Playwright:**

- Start the vite dev server.
- Use a headless browser to press keys and read the HUD state.
`;

const INTERMEDIATE =
  "Natural flyby→drop→chase flow confirmed. Now the walking sequence with real key presses:";
const FINAL = `All three flows pass.

- Flyby and drop land within four units of spawn.
- Walking with W/A/S/D reaches the ring.
- The car drives off after pickup.

\`npm run verify\` exits cleanly.`;
// Long enough that its expanded output scrolls inside itself.
const LOG = Array.from({ length: 60 }, (_, line) => `step ${line}: ok`).join("\n");

const user = (id: string, text: string, request = REQUEST): CodingRow => ({
  id,
  kind: "user",
  text,
  request_id: request,
});
const reasoning = (index: number, text: string): CodingRow => ({
  id: `reasoning:run:1:1:${index}`,
  kind: "reasoning",
  text,
  request_id: REQUEST,
});
const prose = (index: number, text: string, request = REQUEST): CodingRow => ({
  id: `text:run:1:1:${index}`,
  kind: "assistant",
  text,
  request_id: request,
});
const tool = (index: number, command: string, done: boolean): CodingRow => ({
  id: `tool:${index}`,
  kind: "tool",
  request_id: REQUEST,
  tool: {
    invocation_id: `inv-${index}`,
    call_id: `call-${index}`,
    request_id: REQUEST,
    name: "shell",
    title: "Run",
    argument: command,
    status: done ? "completed" : "running",
    output: done ? (index === 6 ? LOG : `ok ${index}\n`) : "",
    clipped: false,
    quiet: false,
    row_group: null,
    display_kind: "shell",
  },
});

type Phase = "reasoning" | "tools" | "intermediate" | "more" | "final" | "done";
type Frame = { rows: CodingRow[]; active: string | null; phase: Phase };
/** `burst` replaces every tool step's pause (ms) for back-to-back calls;
 * `calls` sets how many run before the intermediate reply (a taller group). */
type Options = { chunk: number; gap: number; final: boolean; until: Phase | null; burst: number | null; calls: number };
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

async function* script({ chunk, gap, final, burst, calls }: Options): AsyncGenerator<Frame> {
  const pause = (ms: number) => sleep(burst ?? ms);
  const base: CodingRow[] = [
    user("u-0", "Earlier request", "req-0"),
    prose(0, "Earlier reply.", "req-0"),
    user("u-1", "Build the scene and verify it."),
  ];
  for (let end = chunk; end < REASONING.length + chunk; end += chunk) {
    yield { rows: [...base, reasoning(1, REASONING.slice(0, end))], active: REQUEST, phase: "reasoning" };
    await sleep(gap);
  }
  const thought = [...base, reasoning(1, REASONING)];
  const tools: CodingRow[] = [];
  for (let step = 0; step < calls; step++) {
    // Calls past the fourth keep clear of the later calls' ids (inv-4..6).
    const index = step < 4 ? step : 100 + step;
    tools.push(tool(index, `node verify.mjs --step ${step}`, false));
    yield { rows: [...thought, ...tools], active: REQUEST, phase: "tools" };
    await pause(140);
    tools[step] = tool(index, `node verify.mjs --step ${step}`, true);
    yield { rows: [...thought, ...tools], active: REQUEST, phase: "tools" };
    await pause(90);
  }
  const worked = [...thought, ...tools];
  for (let end = chunk; end < INTERMEDIATE.length + chunk; end += chunk) {
    yield { rows: [...worked, prose(2, INTERMEDIATE.slice(0, end))], active: REQUEST, phase: "intermediate" };
    await sleep(gap);
  }
  const said = [...worked, prose(2, INTERMEDIATE)];
  const more: CodingRow[] = [reasoning(3, "Check the walking path next.")];
  for (let index = 4; index < 7; index++) {
    more.push(tool(index, `node walk.mjs --key ${"WASD"[index - 4]}`, true));
    yield { rows: [...said, ...more], active: REQUEST, phase: "more" };
    await pause(160);
  }
  const ended = [...said, ...more];
  if (final) {
    for (let end = chunk; end < FINAL.length + chunk; end += chunk) {
      yield { rows: [...ended, prose(8, FINAL.slice(0, end))], active: REQUEST, phase: "final" };
      await sleep(gap);
    }
    yield { rows: [...ended, prose(8, FINAL)], active: null, phase: "done" };
  } else {
    // Stopped after tool work: the turn ends with no final reply.
    yield { rows: ended, active: null, phase: "done" };
  }
}

declare global {
  interface Window {
    __coding: {
      /** Delivers frames, pausing after the first frame of `until`; a later call resumes. */
      play: (options?: Partial<Options>) => Promise<void>;
      append: (text: string) => void;
      remount: (fresh: boolean) => Promise<void>;
      ready: boolean;
    };
  }
}

function Harness() {
  const viewport = useRef<HTMLElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const projection = useMemo(() => createTranscriptProjection(), []);
  const [frame, setFrame] = useState<Frame>({ rows: [], active: null, phase: "done" });
  const [memory, setMemory] = useState(() => new Map<string, boolean>());
  const [generation, setGeneration] = useState(0);
  const blocks = projection.project(frame.rows, latestWindow(frame.active));
  useLayoutEffect(() => {
    if (!viewport.current || !content.current) return;
    const reader = createTranscriptReader(
      viewport.current,
      content.current,
      () => {},
    );
    return () => reader.dispose();
  }, [generation]);
  useLayoutEffect(() => {
    let stream: AsyncGenerator<Frame> | null = null;
    window.__coding = {
      ready: true,
      async play(options) {
        const settings = { chunk: 9, gap: 24, final: true, until: null, burst: null, calls: 4, ...options };
        stream ??= script(settings);
        for (let next = await stream.next(); !next.done; next = await stream.next()) {
          setFrame(next.value);
          if (next.value.phase === settings.until) return;
        }
        stream = null;
      },
      append(text) {
        setFrame((prior) => ({
          ...prior,
          rows: [...prior.rows, prose(prior.rows.length + 100, text)],
        }));
      },
      async remount(fresh) {
        if (fresh) setMemory(new Map());
        setGeneration((value) => value + 1);
        await sleep(50);
      },
    };
  }, []);
  return (
    <TooltipProvider>
      <section
        key={generation}
        ref={viewport}
        className="mx-auto h-[640px] w-[860px] overflow-y-auto"
        style={{ overflowAnchor: "none" }}
        data-testid="coding-transcript"
        aria-label="Coding transcript"
        // biome-ignore lint/a11y/noNoninteractiveTabindex: mirrors the coding surface viewport.
        tabIndex={0}
      >
        <div
          ref={content}
          className="mx-auto flex min-h-full w-full min-w-0 max-w-3xl flex-col gap-3 py-6"
        >
          <DisclosureMemory value={memory}>
            <TranscriptBlocks blocks={blocks} childView={null} />
          </DisclosureMemory>
        </div>
      </section>
    </TooltipProvider>
  );
}

createRoot(document.getElementById("root") as HTMLElement).render(<Harness />);
