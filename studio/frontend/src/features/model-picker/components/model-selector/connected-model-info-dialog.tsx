// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

/* eslint-disable no-restricted-imports -- avoids the chat barrel's React exports */
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { modelCatalogVersion, subscribeModelCatalog } from "@/features/chat";
import type { ProviderApiType } from "@/features/chat/api/providers-api";
import type { CustomReasoningConfig } from "@/features/chat/custom-reasoning";
import { resolveModelCatalogEntry } from "@/features/chat/model-catalog";
import {
  externalReasoningTakesEffort,
  getExternalReasoningCapabilities,
  getPublishedExternalMaxOutputTokens,
} from "@/features/chat/provider-capabilities";
import { type ReactNode, useSyncExternalStore } from "react";
import { connectedModelMarks } from "./connected-model-meta";
import type { ExternalModelOption } from "./types";

const MODALITY_LABELS: Record<string, string> = {
  text: "Text",
  image: "Images",
  audio: "Audio",
  video: "Video",
  pdf: "PDF",
};

function tokens(count: number): string {
  return `${count.toLocaleString()} tokens`;
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-6 py-2">
      <span className="shrink-0 text-xs text-muted-foreground">{label}</span>
      <span className="min-w-0 text-right text-xs text-foreground">
        {children}
      </span>
    </div>
  );
}

function Unset({ children }: { children: string }) {
  return <span className="text-muted-foreground">{children}</span>;
}

interface InfoProps {
  runtimeInfo?: ExternalModelOption["runtimeInfo"];
  onCloseAutoFocus?: (event: Event) => void;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  modelId: string;
  displayName: string;
  providerName: string;
  providerId?: string;
  providerType: string;
  apiType?: ProviderApiType;
  baseUrl?: string | null;
  isReasoningProvider?: boolean;
  reasoningConfig?: CustomReasoningConfig;
}

export function ConnectedModelInfoDialog(props: InfoProps) {
  const { open, onOpenChange, modelId, displayName, providerName, baseUrl, runtimeInfo } = props;
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-xl" onCloseAutoFocus={props.onCloseAutoFocus}>
        <DialogHeader>
          <DialogTitle>{displayName}</DialogTitle>
        </DialogHeader>

        <div className="-mt-2 divide-y divide-border/50">
          <Field label="Model ID">
            <span className="break-all font-mono">{runtimeInfo?.modelId ?? modelId}</span>
          </Field>
          <Field label="Provider">{providerName}</Field>
          {baseUrl ? (
            <Field label="Endpoint">
              <span className="break-all font-mono">{baseUrl}</span>
            </Field>
          ) : null}
          {runtimeInfo ? (
            <>
              <Field label="Context window">
                {runtimeInfo.contextLength ? tokens(runtimeInfo.contextLength) : <Unset>Not reported</Unset>}
              </Field>
              <Field label="Max output">
                {runtimeInfo.maxOutputTokens ? tokens(runtimeInfo.maxOutputTokens) : <Unset>Not reported</Unset>}
              </Field>
              {!!runtimeInfo.reasoningLevels?.length && (
                <Field label="Reasoning effort">
                  {runtimeInfo.reasoningLevels.join(" · ")}
                </Field>
              )}
            </>
          ) : <ChatModelFields {...props} />}
        </div>
      </DialogContent>
    </Dialog>
  );
}

function ChatModelFields({
  providerType,
  modelId,
  providerId,
  apiType,
  baseUrl,
  isReasoningProvider,
  reasoningConfig,
}: InfoProps) {
  useSyncExternalStore(subscribeModelCatalog, modelCatalogVersion);
  const entry = resolveModelCatalogEntry(providerType, modelId);
  const marks = connectedModelMarks({
    providerType,
    modelId,
    baseUrl,
    apiType,
  });
  const reasoning = getExternalReasoningCapabilities(providerType, modelId, {
    id: providerId,
    isReasoningProvider,
    reasoningConfig,
    baseUrl,
    apiType,
  });
  const takesEffort = externalReasoningTakesEffort(reasoning);
  const effortLevels = takesEffort
    ? reasoning.reasoningEffortLevels.filter((level) => level !== "none")
    : [];
  const publishedMaxOutput =
    getPublishedExternalMaxOutputTokens(providerType, modelId) ??
    entry?.maxOutputTokens ??
    null;

  const inputs = entry?.inputModalities?.length
    ? entry.inputModalities
        .map((modality) => MODALITY_LABELS[modality] ?? modality)
        .join(" · ")
    : marks.vision
      ? "Text · Images"
      : "Text";
  const generates = [
    marks.capabilities.imageGen ? "Images" : null,
    marks.capabilities.videoGen ? "Video" : null,
  ].filter(Boolean);

  return (
    <>
      <Field label="Accepts">{inputs}</Field>
      {generates.length > 0 ? (
        <Field label="Generates">{generates.join(" · ")}</Field>
      ) : null}
      <Field label="Context window">
        {entry?.contextLength ? (
          <span className="tabular-nums">
            {tokens(entry.contextLength)}
          </span>
        ) : (
          <Unset>Not published</Unset>
        )}
      </Field>
      <Field label="Max output">
        {publishedMaxOutput ? (
          <span className="tabular-nums">{tokens(publishedMaxOutput)}</span>
        ) : (
          <Unset>Follows the provider</Unset>
        )}
      </Field>
      <Field label="Reasoning">
        {reasoning.supportsReasoning ? (
          <>
            {effortLevels.length > 0
              ? effortLevels.join(" · ")
              : "Supported"}
            {reasoning.reasoningAlwaysOn ? " (always on)" : null}
          </>
        ) : (
          <Unset>No</Unset>
        )}
      </Field>
    </>
  );
}
