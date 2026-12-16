# SPDX-License-Identifier: AGPL-3.0-only
"""PR 23918. Compare outgoing requests against a loopback provider with synthetic facts."""
import os
import socketserver
import sys
from pathlib import Path

import pytest

from storage import studio_db

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_cloud_summary_compaction as proxy
from test_external_conversation_archive import _chat, _persist


@pytest.fixture
def local_chat(rag_home, rag_conn, stub_embeddings, monkeypatch):
    proxy._client_stays(monkeypatch)
    # Reduce only the loopback test server's shutdown polling interval.
    serve = socketserver.BaseServer.serve_forever
    monkeypatch.setattr(
        socketserver.BaseServer, "serve_forever", lambda self: serve(self, poll_interval=0.01)
    )


def _advance(chat, thread, truncation, turn, question, words):
    for role, content in (
        ("assistant", f"Reply {turn}. " + "word " * words),
        ("user", question),
    ):
        index = len(chat)
        studio_db.upsert_chat_message(
            {
                "id": f"{thread}-{index - 1}",
                "threadId": thread,
                "role": role,
                "content": [{"type": "text", "text": content}],
                "metadata": (
                    {"custom": {"contextTruncation": truncation}} if role == "assistant" else {}
                ),
                "createdAt": index + 1,
            }
        )
        chat.append({"role": role, "content": content})


def _send(chat, thread, mode, **options):
    chunks, summaries, [outgoing] = proxy._bodies(
        proxy._SummarisingHandler,
        messages=chat,
        thread_id=thread,
        context_window=options.pop("context_window", 128_000),
        compaction_mode=mode,
        enable_tools=False,
        **options,
    )
    assert not any(chunk.get("error") for chunk in chunks)
    assert not outgoing.get("tools")
    truncation = proxy._truncations(chunks)[-1]
    assert truncation["fits"]
    return outgoing["messages"], truncation, len(summaries)


@pytest.mark.parametrize("mode", ["rolling", "summary"])
def test_automatic_prefix(local_chat, mode):
    thread = "auto-" + mode
    chat = proxy._recall_chat(thread)
    previous = None
    previous_cut = None
    breaks = []
    compactions = 0
    for turn in range(10):
        messages, truncation, summaries = _send(
            chat, thread, mode, compact_context=False, context_overflow="truncate_oldest",
            compaction_threshold=8_000, max_tool_calls_per_message=0,
        )
        cut = truncation.get("dropped_messages")
        changed = summaries > 0 if mode == "summary" else cut != previous_cut
        if changed:
            compactions += 1
        elif previous and messages[:len(previous)] != previous:
            breaks.append(turn + 1)
        previous, previous_cut = messages, cut
        question = f"What else did the report say about the ward on floor {turn}?"
        _advance(chat, thread, truncation, turn, question, 120)
    print(f"{mode} had {compactions} compactions and {len(breaks)} prefix changes between them")
    assert 1 <= compactions < 10
    if os.environ["AB_SIDE"] == "base":
        assert breaks, "Baseline did not reproduce the prefix change"
    else:
        assert not breaks, f"Changed prefix on requests {breaks}"


@pytest.mark.parametrize("mode,window", [
    ("checkpoint", 128_000), ("summary", 128_000), ("summary", 8_000)
])
def test_new_fact_after_manual_compaction(local_chat, mode, window):
    department = 1
    thread = f"fact-{mode}-{window}-{department}"
    chat = _chat()
    for i in range(10):
        chat[3 + 2*i]["content"] = (
            f"Department violet{i} conference room number is IVY{i}41. " + "word " * 380
        )
        chat[4 + 2*i]["content"] = (
            f"Facilities indigo{i} access code is TULIP{i}99. " + "word " * 380
        )
    _persist(thread, chat)
    question = f"Which conference room number was assigned to department violet{department}?"
    expected = f"IVY{department}41"
    for turn in range(16):
        # The first checkpoint must be allowed to start. Subsequent requests
        # have a zero call limit, so search_conversation cannot retrieve facts.
        options = {} if mode == "checkpoint" and turn == 0 else {"max_tool_calls_per_message": 0}
        messages, truncation, summaries = _send(
            chat, thread, mode, compact_context=(turn == 0),
            context_window=128_000 if turn == 0 else window, **options
        )
        if turn == 0:
            assert truncation["manual"] and truncation["dropped_messages"] > 0
        assert summaries == int(turn == 0 and mode == "summary")
        if turn == 15:
            break
        follow_up = f"What else did the report say about the ward on floor {turn}?"
        _advance(chat, thread, truncation, turn, question if turn == 14 else follow_up, 6)
    assert question in str(messages[-1])
    print(f"{mode} window={window} requested_fact_present={expected in str(messages)}")
    assert expected in str(messages), f"{mode} omitted {expected} from the provider request"


def test_zero_reserve_with_spare_capacity(local_chat, monkeypatch):
    from core.rag import config

    monkeypatch.setattr(config, "CONVERSATION_RECALL_RESERVE_TOKENS", 0)
    thread = "reserve-0"
    messages, truncation, summaries = _send(
        proxy._recall_chat(thread), thread, "summary",
        compact_context=True, max_tool_calls_per_message=0,
    )
    assert summaries == 1 and truncation["manual"]
    print("Zero reserve retrieved", truncation.get("recalled_chunks", 0), "passages")
    assert "055 794 3321" in str(messages[-1]), "No inline recall with zero reserve"

