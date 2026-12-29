// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import { Button } from "@/components/ui/button";
import { SkillsSection, skillKey, useSkillsCatalog } from "@/features/chat";
import { openAppsPage } from "@/features/connectors";
import { useT } from "@/i18n";
import { useMemo } from "react";
import { skillCodingReach, summarizeCodingReach } from "../coding-agent/coding-reach";
import { CodingReachLine, SettingsPageHeader } from "../coding-agent/coding-reach-view";

export function CodingSkillsTab() {
  const t = useT();
  const { skills, initialized } = useSkillsCatalog();
  const summary = useMemo(() => summarizeCodingReach(skills.map(skillCodingReach)), [skills]);
  return (
    <div className="settings-page">
      <SettingsPageHeader
        title={t("settings.codingAgent.skills.title")}
        description={t("settings.codingAgent.skills.description")}
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <CodingReachLine summary={summary} ready={initialized} />
        <Button type="button" variant="outline" size="sm" onClick={() => openAppsPage({ tab: "skills" })}>
          {t("browser.manage")}
        </Button>
      </div>
      <SkillsSection
        query=""
        onNew={() => openAppsPage({ tab: "skills", add: true })}
        onOpen={(skill) => openAppsPage({ tab: "skills", skillKey: skillKey(skill) })}
      />
    </div>
  );
}
