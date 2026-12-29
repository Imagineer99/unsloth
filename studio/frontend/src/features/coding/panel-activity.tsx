// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import { useBrowserStore } from "@/features/browser/store";
import { cn } from "@/lib/utils";
import {
  Activity,
  Bot,
  Check,
  ChevronRight,
  CircleX,
  ListChecks,
  LoaderCircle,
} from "lucide-react";
import { type ReactNode, useState, useSyncExternalStore } from "react";
import { type ActivityCall, activityCalls, panelActivity } from "./activity-model";
import type { PanelHost, PanelView } from "./panel-controller";
import { PanelEmpty } from "./panel-empty";
import type { CodingRun } from "./run-session";
import { useChildState } from "./subagent-card";
import { todoCounts } from "./todos";
import { projectTranscript, transcriptWindow } from "./transcript-model";
import { todoList } from "./workspace-model";

// Cleared per chat for this page session; a view filter, nothing is deleted.
const clearedByConversation = new Map<string, Set<string>>();

/** Scrolls the conversation to a call, or to the activity group holding it. */
function jumpToCall(key: string, run: CodingRun) {
  const transcript = document.querySelector<HTMLElement>("[data-coding-transcript]");
  if (!transcript) return;
  const find = (id: string) =>
    transcript.querySelector<HTMLElement>(`[data-reading-key="${CSS.escape(id)}"]`);
  let target = find(key);
  if (!target) {
    // A folded group unmounts its rows. Use the transcript's own grouping
    // only on a miss, including calls grouped behind a reasoning row.
    const state = run.getSnapshot();
    const group = projectTranscript(state.rows, transcriptWindow(state)).find(
      (block) => block.kind === "activity" && block.items.some((item) => item.key === key),
    );
    if (!group) return;
    target = find(group.key);
  }
  if (!target) return;
  const reveal = () => {
    target.scrollIntoView({ block: "center", behavior: "smooth" });
    const control = target.querySelector<HTMLElement>("[data-row-content], [data-reading-control]");
    (control ?? transcript).focus({ preventScroll: true });
  };
  const panel = useBrowserStore.getState();
  if (!panel.fullView) return reveal();
  // Full view makes the transcript inert and zero-width until the next layout.
  panel.setFullView(false);
  requestAnimationFrame(reveal);
}

const ROW =
  "flex h-[calc(34px*var(--ui-space-scale,1))] w-full min-w-0 items-center gap-2.5 rounded-[10px] px-2 text-left text-ui-13 hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
const SECTION = "font-heading text-ui-13 font-medium text-muted-foreground";

function stateIcon(call: ActivityCall): ReactNode {
  if (call.state === "running")
    return <LoaderCircle className="size-3.5 shrink-0 animate-spin text-muted-foreground" aria-label="Running" />;
  if (call.state === "failed")
    return <CircleX className="size-3.5 shrink-0 text-destructive" aria-label="Failed" />;
  return <Check className="size-3.5 shrink-0 text-primary" aria-label="Done" />;
}

function CallRow({ call, run }: { call: ActivityCall; run: CodingRun }) {
  return (
    <li>
      <button type="button" className={ROW} onClick={() => jumpToCall(call.key, run)} title={call.detail ?? call.title}>
        {stateIcon(call)}
        <span className="min-w-0 truncate font-medium">{call.title}</span>
        {call.detail && (
          <span className="min-w-0 flex-1 truncate font-mono text-ui-12 text-muted-foreground">
            {call.detail}
          </span>
        )}
      </button>
    </li>
  );
}

function ActivityList({ run, host }: { run: CodingRun; host: PanelHost }) {
  const state = useSyncExternalStore(run.subscribe, run.getSnapshot);
  const children = useChildState(host.children);
  const { hasPlan, agents } = panelActivity(state, children?.attempts);
  const conversation = host.conversation?.id ?? "";
  const [cleared, setCleared] = useState(
    () => clearedByConversation.get(conversation) ?? new Set<string>(),
  );
  const [showFinished, setShowFinished] = useState(false);
  const todos = todoList(state);
  const { running, finished: all } = activityCalls(state.rows);
  const finished = all.filter((call) => !cleared.has(call.key));
  if (!hasPlan && !running.length && !finished.length && !agents.length)
    return (
      <PanelEmpty
        icon={Activity}
        title="No activity in this chat yet"
        detail="Tool calls, subagents and the task list show here as the agent works."
      />
    );
  const next = todos?.nextStep || state.native?.plan?.name;
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-[calc(18px*var(--ui-space-scale,1))] pt-[calc(18px*var(--ui-space-scale,1))] pb-5 font-heading" data-testid="coding-activity-panel">
      {hasPlan && (
        <section className="flex flex-col gap-1" aria-label="Plan">
          {next && next !== "Plan" && <h3 className={SECTION}>Plan</h3>}
          <button type="button" className={ROW} onClick={() => host.panel.open({ kind: "plan" })}>
            <ListChecks className="size-3.5 shrink-0 text-muted-foreground" strokeWidth={1.75} />
            <span className="min-w-0 flex-1 truncate font-medium">
              {next || "Plan"}
            </span>
            {todos?.items.length ? (
              <span className="shrink-0 text-xs text-muted-foreground">
                {todoCounts(todos).completed} of {todos.items.length} done
              </span>
            ) : null}
          </button>
        </section>
      )}
      {(running.length > 0 || agents.length > 0) && (
        <section className="flex flex-col gap-1" aria-label="Running">
          <h3 className={SECTION}>Running</h3>
          <ul className="flex flex-col">
            {agents.map((agent) => (
              <li key={agent.id}>
                <button
                  type="button"
                  className={ROW}
                  onClick={() => host.panel.open({ kind: "agent", child: agent.identity })}
                >
                  <Bot className="size-3.5 shrink-0 text-muted-foreground" strokeWidth={1.75} />
                  <span className="min-w-0 truncate font-medium">{agent.label ?? agent.name}</span>
                  <span className="min-w-0 flex-1 truncate text-ui-12 text-muted-foreground">{agent.activity ?? agent.task}</span>
                  <LoaderCircle className="size-3.5 shrink-0 animate-spin text-muted-foreground" aria-label="Running" />
                </button>
              </li>
            ))}
            {running.map((call) => (
              <CallRow key={call.key} call={call} run={run} />
            ))}
          </ul>
        </section>
      )}
      {finished.length > 0 && (
        <section className="flex flex-col gap-1" aria-label="Finished">
          <div className="flex items-center justify-between">
            <button
              type="button"
              aria-expanded={showFinished}
              onClick={() => setShowFinished(!showFinished)}
              className={cn(SECTION, "flex items-center gap-1 rounded-md hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring")}
            >
              <ChevronRight className={cn("size-3.5 transition-transform", showFinished && "rotate-90")} />
              {finished.length} finished
            </button>
            <button
              type="button"
              className="rounded-md px-1.5 text-xs text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              onClick={() => {
                const next = new Set([...cleared, ...finished.map((call) => call.key)]);
                clearedByConversation.set(conversation, next);
                setCleared(next);
              }}
            >
              Clear finished
            </button>
          </div>
          {showFinished && (
            <ul className="flex flex-col">
              {finished.map((call) => (
                <CallRow key={call.key} call={call} run={run} />
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  );
}

export const activityPanel: PanelView<"activity"> = {
  title: () => "Activity",
  Body: ({ host }) => (host.run ? <ActivityList run={host.run} host={host} /> : null),
};
