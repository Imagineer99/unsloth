// SPDX-License-Identifier: AGPL-3.0-only
import { useEffect, useState } from "react";
import { subscribeModelLifecycle, type ModelLifecycle } from "@/lib/model-lifecycle-events";
import { isExternalModelId } from "../external-providers";
import { useChatRuntimeStore } from "../stores/chat-runtime-store";

type RefreshOptions = { includeLoras: false; ejected?: ModelLifecycle["ejected"] };

// The Chat page stays mounted in Code. Coalesce changes while hidden, and
// also catch a Code load that finishes after the user returns to Chat.
export function useCodeModelRefresh(
  active: boolean,
  refresh: (options: RefreshOptions) => Promise<void>,
) {
  const [pending, setPending] = useState<RefreshOptions | null>(null);
  useEffect(
    () => subscribeModelLifecycle(({ source, ejected }) => {
      if (source === "code-residency") {
        // A poll confirming our own Eject must not replace its identity.
        setPending((previous) => previous ?? { includeLoras: false });
        return;
      }
      if (source !== "code") return;
      const { residentCheckpoint, activeGgufVariant } = useChatRuntimeStore.getState();
      // Eject all can finish with a different model. Keep the matching eject
      // until Chat checks the server, or until a new load supersedes it.
      if (
        ejected &&
        (ejected.checkpoint !== residentCheckpoint ||
          ejected.ggufVariant !== (activeGgufVariant ?? null))
      ) {
        setPending((previous) => previous ?? { includeLoras: false });
      } else {
        setPending(ejected ? { includeLoras: false, ejected } : { includeLoras: false });
      }
    }),
    [],
  );
  useEffect(() => {
    if (!active || !pending) return;
    setPending(null);
    const { params, residentCheckpoint, modelLoading, loadingModelPick } =
      useChatRuntimeStore.getState();
    // An unserved pick can be an intentional, staged selection. For a serving
    // pick, refresh already targets that copy and guards against newer choices.
    if (modelLoading || loadingModelPick || isExternalModelId(params.checkpoint)) return;
    if (params.checkpoint && !residentCheckpoint) return;
    void refresh(pending);
  }, [active, pending, refresh]);
}
