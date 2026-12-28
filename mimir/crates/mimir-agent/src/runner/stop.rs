// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0
// Modified for Studio on 2026-12-23. The copyright above covers Unsloth's contributions only.

use std::{fmt::Write as _, time::Duration};

use sha2::{Digest, Sha256};

use mimir_types::ContentBlock;

use crate::FinishedTool;

use super::guidance::GuidanceQueue;

const MAX_TOKENS_RETRY_LIMIT: u32 = 3;
const BARE_THOUGHT_LIMIT: u32 = 2;
const DOOM_LOOP_WINDOW: usize = 6;
const DOOM_LOOP_IDENTICAL_FAILURES: usize = 3;
/// Far above any run seen to end with a right answer.
pub(super) const SAME_CALL_LIMIT: usize = 100;
/// A call that takes this long may be waiting for something, as a poll does.
const WAITING_CALL: Duration = Duration::from_secs(1);
// Bounded so loop detection stays cheap on long commands or generated JSON.
const MAX_SIGNATURE_STRING_CHARS: usize = 256;
const MAX_SIGNATURE_ARRAY_ITEMS: usize = 16;
const MAX_SIGNATURE_OBJECT_FIELDS: usize = 32;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) enum StopDecision {
    Continue,
    Break,
}

#[derive(Debug, Default)]
pub(super) struct StopPolicy {
    max_tokens_retries: u32,
    doom_loop_warned: bool,
    text_tool_call_nudged: bool,
    bare_thoughts: u32,
}

impl StopPolicy {
    pub(super) fn new() -> Self {
        Self::default()
    }

    pub(super) fn tools_called(&mut self) {
        self.text_tool_call_nudged = false;
        self.bare_thoughts = 0;
    }

    pub(super) fn reset_max_tokens(&mut self) {
        self.max_tokens_retries = 0;
    }

    pub(super) fn continue_after_bare_thought(&mut self, message: &mimir_types::Message) -> bool {
        if !is_bare_thought(message) || self.bare_thoughts >= BARE_THOUGHT_LIMIT {
            return false;
        }
        self.bare_thoughts += 1;
        true
    }

    pub(super) const fn handle_end_turn() -> StopDecision {
        StopDecision::Break
    }

    pub(super) const fn handle_terminal_stop() -> StopDecision {
        StopDecision::Break
    }

    pub(super) fn count_max_tokens(&mut self) -> bool {
        self.max_tokens_retries = self.max_tokens_retries.saturating_add(1);
        self.max_tokens_retries <= MAX_TOKENS_RETRY_LIMIT
    }

    pub(super) fn handle_max_tokens(&mut self, guidance: &mut GuidanceQueue) -> StopDecision {
        if !self.count_max_tokens() {
            return StopDecision::Break;
        }

        guidance.push_max_tokens_continuation();
        StopDecision::Continue
    }

    /// At most once until a tool runs, so a model that keeps writing calls as text still ends.
    pub(super) fn nudge_text_tool_call(&mut self, answer: &str, tool_names: &[String]) -> bool {
        if self.text_tool_call_nudged || !is_text_tool_call(answer, tool_names) {
            return false;
        }
        self.text_tool_call_nudged = true;
        true
    }

    pub(super) fn detect_doom_loop(&mut self, tool_calls: &[FinishedTool]) -> bool {
        if self.doom_loop_warned || tool_calls.len() < DOOM_LOOP_IDENTICAL_FAILURES {
            return false;
        }

        let recent: Vec<Option<String>> = tool_calls
            .iter()
            .rev()
            .take(DOOM_LOOP_WINDOW)
            .map(failed_invocation_key)
            .collect();

        let is_three_identical = recent.len() >= DOOM_LOOP_IDENTICAL_FAILURES
            && same_failed_key(&recent, 0, 1)
            && same_failed_key(&recent, 1, 2);
        let is_two_call_pattern = recent.len() >= DOOM_LOOP_WINDOW
            && recent.iter().take(DOOM_LOOP_WINDOW).all(Option::is_some)
            && same_failed_key(&recent, 0, 2)
            && same_failed_key(&recent, 2, 4)
            && same_failed_key(&recent, 1, 3)
            && same_failed_key(&recent, 3, 5);

        if is_three_identical || is_two_call_pattern {
            self.doom_loop_warned = true;
            return true;
        }

        false
    }
}

/// True if the last calls are one call with one result, over and over, and none of them waited.
pub(super) fn repeats_one_call(tool_calls: &[FinishedTool]) -> bool {
    let Some(first) = tool_calls.len().checked_sub(SAME_CALL_LIMIT) else {
        return false;
    };
    let last = &tool_calls[tool_calls.len() - 1];
    // From the end, so a run that does not repeat itself costs one comparison.
    tool_calls[first..].iter().rev().skip(1).all(|call| {
        call.name == last.name && call.input == last.input && call.result == last.result
    }) && tool_calls[first..]
        .iter()
        .all(|call| call.duration < WAITING_CALL)
}

/// True if the answer is only a tool-call envelope; text may precede a tagged one that names a known tool.
fn is_text_tool_call(answer: &str, tool_names: &[String]) -> bool {
    let mut text = answer.trim();
    if let Some(fenced) = text.strip_prefix("```")
        && let Some(body) = fenced.strip_suffix("```")
    {
        text = body.split_once('\n').map_or("", |(_, body)| body).trim();
    }
    let tags = text.to_ascii_lowercase();
    if [
        ("<tool_call>", "</tool_call>"),
        ("<function=", "</function>"),
    ]
    .into_iter()
    .any(|(open, close)| {
        tags.ends_with(close)
            && tags.find(open).is_some_and(|start| {
                start == 0
                    || tool_names
                        .iter()
                        .any(|tool| tags[start..].contains(&tool.to_ascii_lowercase()))
            })
    }) {
        return true;
    }
    serde_json::from_str::<serde_json::Value>(text).is_ok_and(|call| {
        call.get("name")
            .and_then(serde_json::Value::as_str)
            .is_some_and(|name| tool_names.iter().any(|tool| tool == name))
            && (call.get("arguments").is_some() || call.get("parameters").is_some())
    })
}

fn is_bare_thought(message: &mimir_types::Message) -> bool {
    let blocks = message.content_blocks();
    !message.has_tool_call()
        && !blocks.iter().any(|block| matches!(block, ContentBlock::Text { text, .. } if !text.trim().is_empty()))
        && blocks.iter().any(|block| matches!(block, ContentBlock::Thinking { thinking, .. } if !thinking.trim().is_empty()))
}

fn failed_invocation_key(tool_call: &FinishedTool) -> Option<String> {
    if !tool_call.is_error {
        return None;
    }

    let mut key = String::with_capacity(tool_call.name.len() + 64);
    key.push_str(&tool_call.name);
    key.push('\n');
    append_canonical_json(&tool_call.input, &mut key);
    Some(key)
}

fn same_failed_key(keys: &[Option<String>], left: usize, right: usize) -> bool {
    matches!(
        (keys.get(left), keys.get(right)),
        (Some(Some(left)), Some(Some(right))) if left == right
    )
}

fn append_canonical_json(value: &serde_json::Value, out: &mut String) {
    match value {
        serde_json::Value::Null => out.push_str("null"),
        serde_json::Value::Bool(value) => out.push_str(if *value { "true" } else { "false" }),
        serde_json::Value::Number(value) => out.push_str(&value.to_string()),
        serde_json::Value::String(value) => append_canonical_string(value, out),
        serde_json::Value::Array(values) => append_canonical_array(values, out),
        serde_json::Value::Object(map) => append_canonical_object(map, out),
    }
}

fn append_canonical_string(value: &str, out: &mut String) {
    out.push('"');
    let mut chars = value.chars();
    for ch in chars.by_ref().take(MAX_SIGNATURE_STRING_CHARS) {
        for escaped in ch.escape_default() {
            out.push(escaped);
        }
    }
    if chars.next().is_some() {
        // Retries often differ only after the cap, so a digest of the full text separates them.
        let digest = Sha256::digest(value.as_bytes());
        let _ = write!(
            out,
            "...{}#{:02x}{:02x}{:02x}{:02x}",
            value.chars().count(),
            digest[0],
            digest[1],
            digest[2],
            digest[3]
        );
    }
    out.push('"');
}

fn append_canonical_array(values: &[serde_json::Value], out: &mut String) {
    out.push('[');
    for (index, value) in values.iter().take(MAX_SIGNATURE_ARRAY_ITEMS).enumerate() {
        if index > 0 {
            out.push(',');
        }
        append_canonical_json(value, out);
    }
    if values.len() > MAX_SIGNATURE_ARRAY_ITEMS {
        if !values.is_empty() {
            out.push(',');
        }
        out.push_str("...");
    }
    out.push(']');
}

fn append_canonical_object(map: &serde_json::Map<String, serde_json::Value>, out: &mut String) {
    out.push('{');
    let mut entries = map.iter().collect::<Vec<_>>();
    entries.sort_by_key(|(left, _)| *left);
    for (index, (key, value)) in entries.iter().take(MAX_SIGNATURE_OBJECT_FIELDS).enumerate() {
        if index > 0 {
            out.push(',');
        }
        append_canonical_string(key, out);
        out.push(':');
        append_canonical_json(value, out);
    }
    if entries.len() > MAX_SIGNATURE_OBJECT_FIELDS {
        if !entries.is_empty() {
            out.push(',');
        }
        out.push_str("...");
    }
    out.push('}');
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_call_written_after_text_is_a_text_tool_call() {
        let tools = ["shell".to_string()];
        let call = "<tool_call>\n{\"name\": \"shell\", \"arguments\": {}}\n</tool_call>";
        assert!(is_text_tool_call(call, &tools));
        assert!(is_text_tool_call(&format!("Let me look.\n{call}"), &tools));
        assert!(!is_text_tool_call(&format!("{call}\nThat ran it."), &tools));
        assert!(!is_text_tool_call(
            "Models write <tool_call>{...}</tool_call>",
            &tools
        ));
        let mut policy = StopPolicy::new();
        assert!(policy.nudge_text_tool_call(call, &tools));
        assert!(!policy.nudge_text_tool_call(call, &tools));
        policy.tools_called();
        assert!(policy.nudge_text_tool_call(call, &tools));
    }

    #[test]
    fn only_quick_calls_with_one_result_repeat() {
        let call = |result: &str, duration: Duration| FinishedTool {
            name: "shell".into(),
            id: String::new(),
            invocation_id: String::new(),
            display_content: Vec::new(),
            input: serde_json::json!({"command": "cat log"}),
            result: result.into(),
            model_result: result.into(),
            is_error: false,
            outcome: mimir_types::ToolOutcome::Completed,
            details: serde_json::Value::Null,
            output_profile: mimir_tools::ToolOutputProfile::default(),
            presentation: mimir_tools::ToolPresentation::new(
                mimir_tools::ToolDisplayKind::Generic,
                "",
            ),
            duration,
        };
        let quick = Duration::from_millis(20);
        let mut calls = vec![call("empty", quick); SAME_CALL_LIMIT];
        assert!(repeats_one_call(&calls));
        assert!(!repeats_one_call(&calls[1..]));
        calls[40] = call("done", quick);
        assert!(!repeats_one_call(&calls));
        calls[40] = call("empty", Duration::from_secs(5));
        assert!(!repeats_one_call(&calls), "a poll");
        calls.extend(vec![call("empty", quick); 41]);
        assert!(repeats_one_call(&calls));
    }
}
