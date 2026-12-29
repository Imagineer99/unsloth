// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import { Search01Icon } from "@hugeicons/core-free-icons";
import { HugeiconsIcon, type IconSvgElement } from "@hugeicons/react";
import { type ReactNode, useId } from "react";

export const NEW_TAB_CONTENT =
  "mx-auto flex w-full max-w-3xl flex-col gap-10 px-6 pb-10 in-data-browser-floating:gap-5 in-data-browser-floating:px-4 in-data-browser-floating:pb-5 in-data-browser-floating:pt-4";
export const NEW_TAB_ACTIONS = "flex flex-col gap-8 in-data-browser-floating:gap-4";

export const ADDRESS_BAR =
  "flex items-center gap-0.5 rounded-full transition-colors bg-[color-mix(in_oklab,var(--foreground)_calc(6%*var(--contrast-wash-gain,1)),transparent)] focus-within:bg-[color-mix(in_oklab,var(--foreground)_calc(9%*var(--contrast-wash-gain,1)),transparent)]";
export const NEW_TAB_BAR = cn(ADDRESS_BAR, "h-[calc(52px*var(--ui-space-scale,1))] px-4");
export const NEW_TAB_INPUT =
  "h-10 w-full min-w-0 bg-transparent ps-1 pe-1 pb-px text-ui-16 text-foreground outline-none placeholder:text-muted-foreground";
export const NEW_TAB_RESULTS =
  "absolute inset-x-0 top-[calc(100%+6px)] z-30 rounded-[calc(12px*var(--ui-space-scale,1)+4px)] border border-border/70 bg-popover p-1 text-popover-foreground shadow-lg";

/** Leave one stop for the typed address between the last and first suggestions. */
export function nextSuggestion(at: number, key: "ArrowUp" | "ArrowDown", count: number) {
  const next = at + (key === "ArrowDown" ? 1 : -1);
  return next < -1 ? count - 1 : next >= count ? -1 : next;
}

export function PanelSuggestion({
  id,
  selected,
  onPick,
  onRun,
  children,
}: {
  id: string;
  selected: boolean;
  onPick: () => void;
  onRun: () => void;
  children: ReactNode;
}) {
  return (
    <div
      id={id}
      role="option"
      tabIndex={-1}
      aria-selected={selected}
      onMouseDown={(event) => event.preventDefault()}
      onMouseMove={onPick}
      onClick={onRun}
      className="flex h-[calc(26px*var(--ui-space-scale,1))] min-w-0 cursor-pointer items-center gap-2 rounded-full px-2.5 text-ui-11p5 text-foreground aria-selected:bg-[color-mix(in_oklab,var(--foreground)_calc(8%*var(--contrast-wash-gain,1)),transparent)]"
    >
      {children}
    </div>
  );
}

export function NewTabSearchIcon() {
  return (
    <HugeiconsIcon
      icon={Search01Icon}
      strokeWidth={1.75}
      aria-hidden={true}
      className="me-1.5 size-[calc(18px*var(--ui-space-scale,1))] shrink-0 text-muted-foreground"
    />
  );
}

export function NewTabToggle({
  icon,
  title,
  description,
  checked,
  disabled,
  onCheckedChange,
}: {
  icon: IconSvgElement;
  title: string;
  description: string;
  checked: boolean;
  disabled?: boolean;
  onCheckedChange: (checked: boolean) => void;
}) {
  const id = useId();
  return (
    <label
      htmlFor={id}
      className={cn(
        "flex min-w-0 items-center gap-3 rounded-[18px] bg-[color-mix(in_oklab,var(--foreground)_calc(5%*var(--contrast-wash-gain,1)),transparent)] px-4 py-3",
        disabled ? "cursor-default" : "cursor-pointer",
      )}
    >
      <HugeiconsIcon
        icon={icon}
        strokeWidth={1.75}
        className="size-[calc(18px*var(--ui-space-scale,1))] shrink-0 text-foreground"
      />
      <span className="min-w-0 flex-1">
        <span className="block text-ui-15 text-foreground">{title}</span>
        <span className="block text-ui-13 text-muted-foreground">{description}</span>
      </span>
      <Switch id={id} checked={checked} disabled={disabled} onCheckedChange={onCheckedChange} />
    </label>
  );
}
