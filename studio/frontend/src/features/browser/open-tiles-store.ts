// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import { type StoreApi, type UseBoundStore, create } from "zustand";
import { persist } from "zustand/middleware";
import { SURFACE_ORDER, type SurfaceId } from "./surfaces";

export type OpenTileId = "runSettings" | SurfaceId | "editorPreview";

export const DEFAULT_TILE_ORDER: readonly OpenTileId[] = [
  "runSettings",
  ...SURFACE_ORDER,
  "editorPreview",
];

export type OpenTilesState<Id extends string = string> = {
  /** null until the reader reorders; then their order, new tiles appended in default order. */
  order: Id[] | null;
  hidden: Id[];
  setShown: (id: Id, shown: boolean) => void;
  move: (id: Id, before: Id | null) => void;
  reset: () => void;
};

export type OpenTilesStore<Id extends string = string> = UseBoundStore<
  StoreApi<OpenTilesState<Id>>
>;

/** One per panel: each keeps its own tile order and pins. */
export function createOpenTilesStore<Id extends string>(
  name: string,
  defaultOrder: readonly Id[],
): OpenTilesStore<Id> {
  return create<OpenTilesState<Id>>()(
    persist(
      (set) => ({
        order: null,
        hidden: [],
        setShown: (id, shown) =>
          set((state) => ({
            hidden: shown
              ? state.hidden.filter((other) => other !== id)
              : [...new Set([...state.hidden, id])],
          })),
        move: (id, before) =>
          set((state) => {
            const order = arrangeTiles(defaultOrder, state.order).filter(
              (other) => other !== id,
            );
            const at = before === null ? -1 : order.indexOf(before);
            order.splice(at < 0 ? order.length : at, 0, id);
            return { order };
          }),
        reset: () => set({ order: null, hidden: [] }),
      }),
      { name, version: 1 },
    ),
  );
}

export const useOpenTilesStore = createOpenTilesStore<OpenTileId>(
  "unsloth_panel_open_tiles",
  DEFAULT_TILE_ORDER,
);

export function arrangeTiles<Id extends string>(
  available: readonly Id[],
  order: readonly Id[] | null,
): Id[] {
  if (!order) return [...available];
  const known = new Set(available);
  const placed = order.filter((id) => known.has(id));
  const rest = available.filter((id) => !placed.includes(id));
  return [...placed, ...rest];
}
