// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

// Harness for tests/studio/playwright_coding_scroll.mjs: production Coding
// transcript blocks, reader and history scroll wired as coding-surface.tsx
// wires them, fed one long, still-streaming thought.

import "./src/index.css";

import { TooltipProvider } from "@/components/ui/tooltip";
import type { CodingRow } from "@/features/coding/run-types";
import { DisclosureMemory } from "@/features/coding/tool-report";
import { TranscriptBlocks } from "@/features/coding/transcript";
import {
  createTranscriptProjection,
  latestWindow,
} from "@/features/coding/transcript-model";
import { createHistoryScroll } from "@/features/coding/history-scroll";
import { createTranscriptReader } from "@/features/coding/transcript-reader";
import type { TranscriptReader } from "@/features/coding/transcript-reader";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

const REQUEST = "req-1";

function longReasoning(paragraphs: number) {
  const parts: string[] = [];
  for (let index = 0; index < paragraphs; index++) {
    parts.push(
      index % 7 === 3
        ? `- Step ${index}: check the **sleigh** path at altitude ${index % 60}, then the snow puff.\n- Step ${index}b: confirm \`present.y\` reaches the ground.`
        : index % 11 === 5
          ? `\`\`\`js\nconst orbit${index} = (t) => [Math.cos(t) * 40, 30, Math.sin(t) * 40];\n\`\`\``
          : `Paragraph ${index}. The user wants the flyby to sweep over the village before the drop. I should verify the circling radius stays near forty units and that the present lands within four units of the spawn point, otherwise the child will not find it quickly.`,
    );
  }
  return parts.join("\n\n");
}

const user = (id: string, text: string): CodingRow => ({
  id,
  kind: "user",
  text,
  request_id: REQUEST,
});
const prose = (id: string, text: string): CodingRow => ({
  id,
  kind: "assistant",
  text,
  request_id: REQUEST,
});
const reasoning = (text: string): CodingRow => ({
  id: "reasoning:run:1:1:1",
  kind: "reasoning",
  text,
  request_id: REQUEST,
});

const HISTORY: CodingRow[] = Array.from({ length: 6 }, (_, index) => [
  user(`u-${index}`, `Earlier request ${index}`),
  prose(`text:run:0:${index}:0`, longReasoning(4)),
]).flat();

type Frame = { rows: CodingRow[]; version: number };
type Options = { chars: number; gap: number; paragraphs: number; from: number };
const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

declare global {
  interface Window {
    __scroll: {
      ready: boolean;
      start: (options?: Partial<Options>) => void;
      stop: () => void;
      streamedChars: () => number;
      jump: () => void;
      reading: { away: boolean; newActivity: boolean };
    };
  }
}

function Harness() {
  const viewport = useRef<HTMLElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const reader = useRef<TranscriptReader | null>(null);
  const projection = useMemo(createTranscriptProjection, []);
  const [memory] = useState(() => new Map<string, boolean>());
  const [frame, setFrame] = useState<Frame>({
    rows: [...HISTORY, user("u-live", "Build the scene and verify it.")],
    version: 0,
  });
  const [reading, setReading] = useState({ away: false, newActivity: false });
  const blocks = projection.project(frame.rows, latestWindow(REQUEST));
  useLayoutEffect(() => {
    if (!viewport.current || !content.current) return;
    const controller = createTranscriptReader(
      viewport.current,
      content.current,
      (next) => {
        if (window.__scroll) window.__scroll.reading = next;
        setReading((prior) =>
          prior.away === next.away && prior.newActivity === next.newActivity
            ? prior
            : next,
        );
      },
    );
    reader.current = controller;
    const history = createHistoryScroll(
      viewport.current,
      () => ({ before: false, after: false, ready: true, busy: false, error: false }),
      async () => {},
    );
    return () => {
      controller.dispose();
      history.dispose();
    };
  }, []);
  // biome-ignore lint/correctness/useExhaustiveDependencies: mirrors coding-surface.tsx.
  useLayoutEffect(() => {
    reader.current?.activity(frame.version, false);
    reader.current?.restore();
  }, [frame]);
  useLayoutEffect(() => {
    let streaming = false;
    let streamed = 0;
    window.__scroll = {
      ready: true,
      reading: { away: false, newActivity: false },
      start(options) {
        const { chars, gap, paragraphs, from } = {
          chars: 24,
          gap: 16,
          paragraphs: 400,
          from: 0,
          ...options,
        };
        const text = longReasoning(paragraphs);
        streaming = true;
        void (async () => {
          let version = 0;
          for (let end = from + chars; streaming && end < text.length; end += chars) {
            streamed = end;
            setFrame({
              rows: [
                ...HISTORY,
                user("u-live", "Build the scene and verify it."),
                reasoning(text.slice(0, end)),
              ],
              version: ++version,
            });
            await sleep(gap);
          }
        })();
      },
      stop() {
        streaming = false;
      },
      streamedChars: () => streamed,
      jump: () => reader.current?.jump(),
    };
  }, []);
  return (
    <TooltipProvider>
      <div className="relative mx-auto flex h-[720px] w-[900px]">
        <section
          ref={viewport}
          className="min-h-0 min-w-0 flex-1 overflow-y-auto focus-visible:outline-none"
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
        {reading.away && (
          <button
            type="button"
            className="absolute bottom-3 left-1/2 rounded-full border px-2"
            aria-label="Jump to latest"
            onClick={() => reader.current?.jump()}
          >
            ↓
          </button>
        )}
      </div>
    </TooltipProvider>
  );
}

createRoot(document.getElementById("root") as HTMLElement).render(<Harness />);
