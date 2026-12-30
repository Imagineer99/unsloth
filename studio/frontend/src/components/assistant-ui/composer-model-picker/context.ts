// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import type {
  DeletedModelRef,
  ExternalConnectionRef,
  ExternalModelOption,
  LoraModelOption,
  LoadedModelSummary,
  ModelConfigHandoffRequest,
  ModelOption,
  ModelSelectorChangeMeta,
  PerModelConfig,
} from "@/features/model-picker";
import type { ComparePaneKey } from "@/features/chat/stores/compare-reasoning-store";
import { createContext, type ReactNode, useContext, useMemo, useState } from "react";

export interface ComposerRuntimeControls {
  disabled: boolean;
  /** Cancels only a load this picker started. A polled loading state grants no authority. */
  cancelLoad?: () => void;
  /** Only the selected model has settings in a session-owned picker. */
  openModelSettings?: (id: string) => void;
  preserveThinking?: {
    value: boolean;
    onChange: (value: boolean) => void;
  };
  reasoning: {
    thinking?: {
      enabled: boolean;
      lockedOn: boolean;
      onChange: (enabled: boolean) => void;
    };
    levels: readonly string[];
    value: string;
    onChange: (value: string) => void;
  };
}

import type { ResidentEditorSnapshot } from "@/features/model-picker";

export interface ComposerModelPickerSource {
  /** Host feedback for a picker action, such as retrying a failed catalog read. */
  feedback?: ReactNode;
  resident?: ResidentEditorSnapshot;
  /** Authoritative residents when the host owns its model lifecycle. */
  loadedModels?: readonly LoadedModelSummary[];
  /** Resolve a routed provider to its Studio settings, if it has a saved connection. */
  connectionSettingsId?: (providerId: string) => string | null;
  /** The host owns connected providers and per-session configuration. */
  runtimeControls?: ComposerRuntimeControls;
  models: readonly ModelOption[];
  loraModels: readonly LoraModelOption[];
  lorasFromChatStore?: boolean;
  externalModels: readonly ExternalModelOption[];
  onPick: (id: string, meta: ModelSelectorChangeMeta) => void;
  eject: (modelId?: string) => void;
  ejectAll: () => void;
  externalConnections: readonly ExternalConnectionRef[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  configRequest: ModelConfigHandoffRequest | null;
  onConfigRequestAdopted: (requestId: string) => void;
  onFoldersChange: () => void;
  onModelsChange: (deleted?: DeletedModelRef) => void;
  deleteDisabled: boolean;
  activeModelConfig: PerModelConfig | null;
  activeModelCheckpoint?: string | null;
  loadedContextLength: number | null;
  loaded: boolean;
  browseOnly?: boolean;
  downloadsDisabled?: boolean;
  listsAudioChat?: boolean;
  hiddenIds?: ReadonlySet<string>;
  connections?: boolean;
  selection?: {
    id: string;
    reasoningPane?: ComparePaneKey;
    pairId?: string;
    ggufVariant: string | null;
    loaded?: boolean;
    operation?: "catalog" | "loading" | "unloading";
    placeholder?: string;
    config?: PerModelConfig | null;
  };
}

const NOT_FOR_ROWS = [
  "open",
  "configRequest",
  "activeModelConfig",
  "loadedContextLength",
] as const;
export type RowSource = Omit<
  ComposerModelPickerSource,
  (typeof NOT_FOR_ROWS)[number]
>;

export function sameSourceForRows(
  a: ComposerModelPickerSource | null,
  b: ComposerModelPickerSource | null,
): boolean {
  if (a === null || b === null) {
    return a === b;
  }
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]) as Set<keyof ComposerModelPickerSource>;
  for (const key of NOT_FOR_ROWS) {
    keys.delete(key);
  }
  return [...keys].every((key) => Object.is(a[key], b[key]));
}

export const ComposerModelPickerContext =
  createContext<ComposerModelPickerSource | null>(null);

export function useComposerModelPickerSource(): ComposerModelPickerSource | null {
  return useContext(ComposerModelPickerContext);
}

/** Side chats share the model controls, not the primary composer's popover or config handoff. */
export function useSideChatModelPickerSource(
  active: boolean,
  onOpen: () => void,
): ComposerModelPickerSource | null {
  const source = useComposerModelPickerSource();
  const [open, setOpen] = useState(false);
  if (!active && open) setOpen(false);
  return useMemo(
    () => source ? {
      ...source,
      open: active && open,
      onOpenChange: (next) => {
        if (active && next && !open) onOpen();
        setOpen(active && next);
      },
      configRequest: null,
    } : null,
    [source, active, open, onOpen],
  );
}
