// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import { ChatSearchDialog } from "@/features/chat/components/chat-search-dialog";
import { useChatSearchStore } from "@/features/chat/stores/chat-search-store";
import { MessageCircleIcon } from "@/lib/hugeicons-derived";
import { searchHaystack } from "@/lib/search-match";
import { useMemo, useSyncExternalStore } from "react";
import { codingSession } from "../shared-session";
import { chatProject } from "../session";
import { listedTitle, projectLabels } from "./model";
import { useCodingSidebarPrefs } from "./prefs";

/** Search every listed conversation, including those in folded folders and
 * beyond the first page. Respect the sidebar's Show archived setting. */
export function CodingSearchDialog() {
  const open = useChatSearchStore((state) => state.isOpen);
  const state = useSyncExternalStore(codingSession.subscribe, codingSession.getSnapshot);
  const archived = useCodingSidebarPrefs((state) => state.display.showArchived);
  const { conversations, provisionalTitles, loadingConversations } = state;
  const scope = useMemo(() => {
    const listed = open ? conversations.filter((chat) => archived || !chat.meta.archived) : [];
    const labels = projectLabels(listed.flatMap((chat) => chatProject(chat) ?? []));
    return {
      placeholder: "Search Code chats and folders",
      loading: loadingConversations,
      rows: listed.map((chat) => {
        const title = listedTitle(chat, provisionalTitles);
        const path = chatProject(chat);
        return {
          key: `code:${chat.id}`,
          kind: "chats" as const,
          title,
          icon: MessageCircleIcon,
          time: chat.updated_at ?? 0,
          meta: path ? labels.get(path) : undefined,
          haystack: searchHaystack(title, path, chat.cwd),
          open: () => void codingSession.openConversation(chat.id),
        };
      }).sort((a, b) => b.time - a.time),
    };
  }, [open, conversations, provisionalTitles, loadingConversations, archived]);
  return <ChatSearchDialog scope={scope} />;
}
