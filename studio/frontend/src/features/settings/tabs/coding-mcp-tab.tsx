// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import { Button } from "@/components/ui/button";
import { type McpServerConfig, listMcpServers } from "@/features/chat";
import { openAppsPage } from "@/features/connectors";
import { type TranslationKey, useT } from "@/i18n";
import { ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";
import {
  type McpCodingLimit,
  mcpCodingReach,
  summarizeCodingReach,
} from "../coding-agent/coding-reach";
import {
  CodingLimitBadge,
  CodingReachLine,
  SettingsPageHeader,
} from "../coding-agent/coding-reach-view";

const LIMIT_LABEL: Record<McpCodingLimit, TranslationKey> = {
  "local-command": "settings.codingAgent.mcp.reach.localCommand",
  oauth: "settings.codingAgent.mcp.reach.oauth",
  "studio-internal": "settings.codingAgent.mcp.reach.studioInternal",
  unavailable: "settings.codingAgent.mcp.reach.other",
};

// Edits, sign-in and connection tests all belong to the shared Apps page.
export function CodingMcpTab() {
  const t = useT();
  const [servers, setServers] = useState<McpServerConfig[] | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let current = true;
    void listMcpServers().then(
      (rows) => { if (current) setServers(rows); },
      () => { if (current) setFailed(true); },
    );
    return () => { current = false; };
  }, []);
  const rows = (servers ?? []).map((server) => ({ server, reach: mcpCodingReach(server) }));
  return (
    <div className="settings-page">
      <SettingsPageHeader
        title={t("settings.codingAgent.mcp.title")}
        description={t("settings.codingAgent.mcp.description")}
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <CodingReachLine summary={summarizeCodingReach(rows.map(({ reach }) => reach))} ready={servers !== null} />
        <Button type="button" variant="outline" size="sm" onClick={() => openAppsPage({ tab: "servers" })}>
          {t("settings.connectors.manageMcpServers")}
        </Button>
      </div>
      {!servers && (
        <p role="status" className="text-sm text-muted-foreground">
          {t(failed ? "settings.connectors.failed" : "common.loading")}
        </p>
      )}
      <div className="-mx-3 flex flex-col">
        {rows.map(({ server, reach }) => (
          <button
            key={server.id}
            type="button"
            onClick={() => openAppsPage({ serverId: server.id })}
            className="flex items-center gap-3 rounded-lg px-3 py-2 text-start text-sm hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
          >
            <span className="min-w-0 flex-1 truncate">{server.display_name}</span>
            {reach.state === "limited" ? (
              <CodingLimitBadge label={t(Object.hasOwn(LIMIT_LABEL, reach.reason)
                ? LIMIT_LABEL[reach.reason as McpCodingLimit]
                : "settings.codingAgent.mcp.reach.other")} />
            ) : (
              <span className="text-xs text-muted-foreground">
                {t(reach.state === "off" ? "settings.mcp.status.off" : "settings.mcp.status.on")}
              </span>
            )}
            <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          </button>
        ))}
      </div>
    </div>
  );
}
