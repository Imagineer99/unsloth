// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import { useEffect } from "react";
import { create } from "zustand";

/** Run settings open from the header and from the side panel's Run settings card. */
export const useCodingRunSettings = create<{
  settings: "unopened" | "open" | "closed";
  /** Model selectors on screen; the card is offered only while one can render the panel. */
  hosts: number;
  setOpen: (open: boolean) => void;
}>((set) => ({
  settings: "unopened",
  hosts: 0,
  setOpen: (open) => set({ settings: open ? "open" : "closed" }),
}));

export function useRunSettingsHost(): void {
  useEffect(() => {
    useCodingRunSettings.setState((state) => ({ hosts: state.hosts + 1 }));
    return () =>
      useCodingRunSettings.setState((state) => ({ hosts: state.hosts - 1 }));
  }, []);
}
