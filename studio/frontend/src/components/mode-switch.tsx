// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import { Tooltip, TooltipContent } from "@/components/ui/tooltip";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { BubbleChatIcon, SourceCodeIcon } from "@hugeicons/core-free-icons";
import { HugeiconsIcon, type IconSvgElement } from "@hugeicons/react";
import { Tooltip as TooltipPrimitive } from "radix-ui";
import { useId } from "react";

export type StudioMode = "chat" | "code";

const MODES: { id: StudioMode; icon: IconSvgElement }[] = [
  { id: "chat", icon: BubbleChatIcon },
  { id: "code", icon: SourceCodeIcon },
];

/** A single tab stop in the sidebar, with arrow navigation along the rail. */
export function ModeSwitch({
  mode,
  onChange,
  vertical = false,
  labelled = false,
  className,
}: {
  mode: StudioMode;
  onChange: (mode: StudioMode) => void;
  vertical?: boolean;
  /** Each half names its mode beside the icon and the pair fills the row. */
  labelled?: boolean;
  className?: string;
}) {
  const group = useId();
  const t = useT();
  const labels = { chat: t("routes.chat"), code: t("routes.coding") };
  return (
    <div
      role="radiogroup"
      aria-orientation={vertical ? "vertical" : "horizontal"}
      aria-label={`${labels.chat} / ${labels.code}`}
      data-mode-switch=""
      className={cn(
        "flex shrink-0 items-center gap-px rounded-full bg-[color-mix(in_oklab,var(--foreground)_calc(6%*var(--contrast-wash-gain,1)),transparent)] p-[calc(2px*var(--ui-space-scale,1))]",
        vertical && "flex-col",
        labelled && "w-full",
        className,
      )}
    >
      {MODES.map(({ id, icon }) => {
        const label = labels[id];
        const selected = mode === id;
        return (
          <Tooltip key={id}>
            <TooltipPrimitive.Trigger asChild={true}>
              <label
                data-mode={id}
                className={cn(
                  "relative inline-flex h-[calc(28px*var(--ui-space-scale,1))] cursor-pointer items-center justify-center gap-1.5 rounded-full text-ui-13 font-medium transition-colors",
                  labelled ? "min-w-0 flex-1" : "w-[calc(28px*var(--ui-space-scale,1))]",
                  selected
                    ? "bg-[color-mix(in_oklab,var(--foreground)_calc(12%*var(--contrast-wash-gain,1)),transparent)] text-foreground"
                    : "text-nav-fg-muted hover:text-foreground",
                )}
              >
                <input
                  type="radio"
                  name={group}
                  value={id}
                  aria-label={label}
                  checked={selected}
                  onChange={() => onChange(id)}
                  onClick={selected ? () => onChange(id) : undefined}
                  className="absolute inset-0 size-full cursor-pointer appearance-none rounded-full focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                />
                <HugeiconsIcon icon={icon} strokeWidth={1.75} className="size-icon shrink-0" />
                {labelled ? <span className="truncate">{label}</span> : null}
              </label>
            </TooltipPrimitive.Trigger>
            <TooltipContent side={vertical ? "right" : "bottom"} sideOffset={6} className="tooltip-compact">
              {label}
            </TooltipContent>
          </Tooltip>
        );
      })}
    </div>
  );
}
