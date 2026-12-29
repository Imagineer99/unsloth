# SPDX-License-Identifier: AGPL-3.0-only
"""Ticket-241 rendered inspection with real native delegation, not a live model.

The external provider supplies deterministic replies only. Native Mimir owns
launch, continuation, journaling, outcomes and completion delivery. Browser
faults affect the view transport only, never execution or retained history.
"""

from __future__ import annotations

import hashlib
import json
import re

from coding_ui import expect_connected, open_saved, opened_id, prompt, saved_row


FIRST_OBJECTIVE = "CHILD_INSPECT_ATTEMPT_ONE"
SECOND_OBJECTIVE = "CHILD_INSPECT_ATTEMPT_TWO"
FIRST_RESULT = "CHILD_ONE_RETAINED_RESULT"
FIRST_TAIL = "CHILD_ONE_TAIL_OUTSIDE_PUBLIC_BOUND"
FINAL_RESULT = "PARENT_INTEGRATED_BOTH_CHILD_ATTEMPTS"

# Observe public SSE metadata without fulfilling APIs or saving provider context.
# A tee preserves the application's stream, including backpressure/cancellation.
CHILD_EVENT_CAPTURE = r"""(() => {
  const original = window.fetch.bind(window);
  window.codingChildEvents = [];
  let connection = 0;
  window.fetch = async (...args) => {
    const response = await original(...args);
    const url = String(args[0] instanceof Request ? args[0].url : args[0]);
    if (!url.includes('/api/coding/conversations/') || !url.endsWith('/events') || !response.ok || !response.body) return response;
    const generation = ++connection;
    const reader = response.clone().body.getReader();
    (async () => {
      let buffer = ''; const decoder = new TextDecoder();
      try {
        for (;;) {
          const {done, value} = await reader.read(); if (done) break;
          buffer += decoder.decode(value, {stream:true});
          let end;
          while ((end = buffer.indexOf('\n')) >= 0) {
            const line = buffer.slice(0, end).trimEnd(); buffer = buffer.slice(end + 1);
            if (!line.startsWith('data: ')) continue;
            const item = JSON.parse(line.slice(6)), event = item.event;
            if (window.codingChildEvents.length >= 4096) throw new Error('Child evidence metadata bound exceeded');
            window.codingChildEvents.push({connection:generation, position:item.position, type:event.type,
              child:event.child || null, cut:event.cut || null,
              children:event.children || null, root:event.root?.cut || null});
          }
        }
      } catch (error) {
        // Native view detach/reopen intentionally aborts an existing fetch.
        if (error.name !== 'AbortError' && !(error instanceof TypeError)) window.codingChildCaptureError = String(error);
      }
      finally { reader.releaseLock(); }
    })();
    return response;
  };
})();"""


def admitted_identity(receipt: str, attempt: int) -> tuple[str, int]:
    match = re.search(r"ID (agent-[^,\s]+), attempt (\d+)", receipt)
    assert match, "Actual native background admission receipt omitted child/attempt identity"
    assert int(match[2]) == attempt, "Native admission did not retain the expected attempt"
    return match[1], int(match[2])


def assert_outcome(detail: dict, handle: str, attempt: int, status: str) -> dict:
    outcome = detail.get("outcome")
    assert outcome and (outcome.get("handle"), outcome.get("attempt")) == (
        handle,
        attempt,
    ), "Retained outcome was absent or retargeted to a different attempt"
    assert outcome["status"] == status, "Retained outcome terminal status mismatched"
    # The native contract identifies an outcome by (handle, attempt). There is
    # no independent outcome UUID, so never invent one in the acceptance report.
    return outcome


def validate_child_events(events: list[dict], handle: str) -> dict:
    last = {}
    ended = set()
    scopes = {1: set(), 2: set()}
    lifecycles = {1: [], 2: []}
    for event in events:
        generation, position = event["connection"], event["position"]
        assert generation not in ended, "Native view emitted events after a terminal frame"
        # Reopening invalidates the old connection. Terminal control frames
        # close the subscription without advancing the native journal.
        if event["type"] in ("closed", "invalidated"):
            assert position is None, "Terminal control frame unexpectedly advanced the journal"
            ended.add(generation)
            continue
        assert isinstance(position, int) and position > last.get(
            generation, -1
        ), "Native view positions were not strictly ordered within a connection"
        last[generation] = position
        child = event.get("child")
        if not child or child.get("handle") != handle:
            continue
        attempt = child.get("attempt")
        assert attempt in scopes, "Child event omitted or changed exact attempt identity"
        kind = event["type"]
        scopes[attempt].add(kind)
        if kind == "child":
            lifecycles[attempt].append(child["status"])
        if kind == "checkpoint":
            assert event["cut"]["journal"] == {
                "child": handle
            }, "Child checkpoint used the root or wrong journal"
    for attempt, required in ((1, {"child", "activity", "checkpoint"}), (2, {"child", "activity"})):
        assert (
            required <= scopes[attempt]
        ), f"Missing actual child {attempt} lifecycle/activity/history evidence: {scopes[attempt]}"
    assert (
        "completed" in lifecycles[1] and "failed" in lifecycles[2]
    ), "Launch acceptance was mistaken for child settlement"
    return {
        "connections": len(last),
        "events": len(events),
        "attempt_event_types": {str(key): sorted(value) for key, value in scopes.items()},
        "lifecycle_statuses": {str(key): value for key, value in lifecycles.items()},
    }


def run_child_scenarios(
    page, context, base, provider, first, second_id, report, scenario, snapshot
):
    from playwright.sync_api import expect

    conversation = opened_id(page)
    headers = {
        "Authorization": "Bearer " + page.evaluate("localStorage.getItem('unsloth_auth_token')")
    }
    headers["X-Mimir-Runtime-Generation"] = str(
        context.request.get(base + "/api/coding/runtime", headers = headers).json()["generation"]
    )
    evidence = report.setdefault(
        "children",
        {
            "kind": "deterministic-http-provider-real-native-delegation",
            "requests": [],
            "outcomes": [],
            "inspection_reads": [],
            "events": [],
        },
    )
    prompt_url = base + f"/api/coding/conversations/{conversation}/prompts"
    event_url = base + f"/api/coding/conversations/{conversation}/events"
    child_url = (
        lambda handle, attempt: base
        + f"/api/coding/conversations/{conversation}/children/{handle}/attempts/{attempt}"
    )
    inspector = page.get_by_role("region", name = "Subagent", exact = True)
    panel = page.get_by_test_id("coding-subagent-panel")
    close_panel = panel.get_by_role("button", name = "Close side panel", exact = True)
    status = page.get_by_test_id("coding-run-status")
    row_status = {"running": "running", "completed": "done", "failed": "failed"}
    chip_status = {"running": "Running", "completed": "Done", "failed": "Failed"}

    def reopen_same():
        # A deliberate same-ID open mounts a fresh native view; await it.
        previous = page.get_by_test_id("coding-transcript").element_handle()
        open_saved(page, base, conversation, ready = False)
        page.wait_for_function("node => !node.isConnected", arg = previous, timeout = 60000)

    def read_detail(handle, attempt):
        response = context.request.get(child_url(handle, attempt), headers = headers, timeout = 60000)
        assert response.ok, f"Actual child inspection failed ({response.status})"
        detail = response.json()
        evidence["inspection_reads"].append(
            {
                "handle": handle,
                "attempt": attempt,
                "http_status": response.status,
                "completion_pending": (detail.get("child") or {}).get("completion_pending"),
                "outcome_status": (detail.get("outcome") or {}).get("status"),
            }
        )
        return detail

    def row(handle, attempt):
        return page.locator(
            f'[data-testid="coding-child-row"][data-child-handle="{handle}"][data-child-attempt="{attempt}"]'
        )

    def open_inspector(
        handle,
        attempt,
        expected_status,
        *,
        reopened = False,
    ):
        trigger = row(handle, attempt)
        expect(trigger).to_be_visible(timeout = 60000)
        # The row opens the agent in the panel; the exact attempt is its identity data.
        expect(trigger).to_have_accessible_name(re.compile(r"^Open .+ in the side panel: "))
        expect(trigger).to_have_attribute(
            "data-child-status", row_status[expected_status], timeout = 60000
        )
        trigger.focus()
        trigger.press("Enter")
        expect(inspector).to_be_visible(timeout = 60000)
        expect(inspector).to_have_attribute("data-testid", "coding-child-inspector")
        expect(inspector).to_have_attribute("data-child-handle", handle)
        expect(inspector).to_have_attribute("data-child-attempt", str(attempt))
        expect(inspector.locator("header output")).to_contain_text(
            chip_status[expected_status], timeout = 60000
        )
        # A saved attempt can retain its result without its own journal cut.
        # It must never display a different attempt's transcript.
        task = inspector.get_by_role("region", name = "Task from parent", exact = True)
        if not reopened or (read_detail(handle, attempt).get("child") or {}).get("cut"):
            expect(task.first).to_be_visible(timeout = 60000)
        else:
            assert expected_status != "running"
            expect(inspector.get_by_test_id("coding-child-content")).to_have_attribute(
                "aria-busy", "false", timeout = 60000
            )
            expect(task).to_have_count(0)
        # A retained result exists only once this exact attempt is terminal.
        result = inspector.get_by_role("region", name = "Subagent result", exact = True)
        if expected_status == "running":
            expect(result).to_have_count(0)
        else:
            expect(
                result.get_by_role("heading", name = re.compile(r"^(Final report|Error)$"))
            ).to_be_visible(timeout = 60000)
        assert_child_controls(expected_status == "running")
        return trigger

    def assert_child_controls(live):
        # Stop and the message composer act on a live attempt only; launch and continue never exist.
        expect(inspector.get_by_role("button", name = "Stop", exact = True)).to_have_count(
            1 if live else 0
        )
        expect(inspector.get_by_role("textbox", name = re.compile(r"^Message "))).to_have_count(
            1 if live else 0
        )
        expect(
            inspector.get_by_role("button", name = re.compile(r"^(launch|continue|replace)\b", re.I))
        ).to_have_count(0)

    def dismiss(trigger):
        transcript = inspector.get_by_test_id("coding-child-content")
        transcript.focus()
        expect(transcript).to_be_focused()
        page.keyboard.press("Escape")
        expect(inspector).to_be_hidden()
        expect(trigger).to_be_focused()

    def capture_events():
        assert not page.evaluate(
            "window.codingChildCaptureError || null"
        ), "SSE evidence capture failed"
        evidence["events"].extend(page.evaluate("window.codingChildEvents.splice(0)"))

    prompt(page).fill(
        "CHILD_INSPECT_PARENT: delegate an inspection, integrate its result, continue the exact retained child, then integrate the failed attempt"
    )
    with page.expect_response(
        lambda response: response.url == prompt_url and response.request.method == "POST",
        timeout = 60000,
    ) as waiting:
        prompt(page).press("Enter")
    assert waiting.value.status == 202
    ack = waiting.value.json()
    evidence["requests"].append(ack)
    expect(status).to_have_text("Running", timeout = 60000)

    # This file is a known disposable input, not an expected child result.
    # Native child read_file will execute and journal its actual bounded output.
    (first / "child-large-input.txt").write_text(
        "CHILD_LARGE_INPUT_BEGIN\n" + "x" * 40000 + "\nCHILD_LARGE_INPUT_TAIL\n", encoding = "utf-8"
    )
    provider.request().tool(
        "child-launch",
        "agent",
        {
            "operation": {"kind": "launch", "agent": "explore"},
            "brief": {
                "objective": FIRST_OBJECTIVE,
                "scope": "Read child-large-input.txt in this disposable project; no edits",
            },
            "description": "Inspect oversized native content",
            "run_in_background": True,
        },
    )
    parent = provider.request_matching(lambda request: not request.is_child(FIRST_OBJECTIVE))
    handle, attempt = admitted_identity(parent.tool_result("child-launch"), 1)
    evidence["handle"] = handle
    evidence["attempts"] = [attempt]
    child = provider.request_matching(lambda request: request.is_child(FIRST_OBJECTIVE))
    trigger = open_inspector(handle, 1, "running")
    # The panel must not trap the parent-session cancellation control.
    stop = page.get_by_test_id("coding-composer-surface").get_by_role(
        "button", name = "Stop", exact = True
    )
    expect(stop).to_be_visible()
    expect(stop).to_be_enabled()
    stop.focus()
    expect(stop).to_be_focused()
    expect(inspector).to_be_visible()
    expect(inspector).not_to_contain_text(FIRST_RESULT)
    snapshot(page, "children-desktop-running")
    dismiss(trigger)
    scenario(
        "A2-child-admission-not-terminal",
        f"Actual native functions.agent admitted {handle} attempt 1; keyboard inspector showed running, not completed; main-session Stop remained available beside the agent's own Stop and composer",
    )

    child.tool("child-read-large", "read_file", {"paths": ["child-large-input.txt"]})
    child = provider.request_matching(lambda request: request.is_child(FIRST_OBJECTIVE))
    assert "CHILD_LARGE_INPUT_BEGIN" in child.tool_result("child-read-large")
    # The retained result is a preview. The journal must still serve the entire reply.
    reply = FIRST_RESULT + " " + "y" * 40000 + " " + FIRST_TAIL
    child.text(reply)
    expect(row(handle, 1)).to_have_attribute("data-child-status", "done", timeout = 60000)
    trigger = open_inspector(handle, 1, "completed")
    result = inspector.get_by_role("region", name = "Subagent result", exact = True)
    expect(result).to_contain_text(FIRST_RESULT, timeout = 60000)
    expect(result).to_contain_text("Shortened to fit", timeout = 60000)
    expect(result).not_to_contain_text(FIRST_TAIL)
    box = inspector.bounding_box()
    assert (
        box and box["x"] >= 600 and box["x"] + box["width"] <= 1441
    ), "Desktop inspector was not a right-hand panel"
    detail = read_detail(handle, 1)
    first_outcome = assert_outcome(detail, handle, 1, "completed")
    assert first_outcome["result_clipped"] and first_outcome["result"] == reply[: 16 * 1024]
    expect(result).to_contain_text(first_outcome["result"])
    assert (
        detail["child"]["completion_pending"] is True
    ), "Inspection consumed completion still owed to the held parent"
    cut = detail["child"]["cut"]
    assert cut["journal"] == {"child": handle}
    response = context.request.post(
        base + f"/api/coding/conversations/{conversation}/entries",
        headers = headers,
        data = {"cut": cut, "anchor": "latest", "max_entries": 32, "max_bytes": 8192},
    )
    assert response.ok
    child_page = response.json()
    # "bytes" measures native history. The size limit applies to the wire page.
    assert child_page["cut"] == cut and len(response.body()) <= 8192
    references = [row for row in child_page["rows"] if row["kind"] == "content_ref"]
    assert references, "Oversized child entry has no reference"
    found_reply = False
    for reference in references:
        ref = reference["content_ref"]
        assert ref == {"entry_id": reference["entry_id"], "cut": cut}
        content = context.request.post(
            base + f"/api/coding/conversations/{conversation}/public-entry",
            headers = headers,
            data = ref,
        )
        assert content.ok, content.status
        rows = content.json()
        assert rows and all(item["entry_id"] == ref["entry_id"] for item in rows)
        found_reply |= any(item["kind"] == "assistant" and item["text"] == reply for item in rows)
    assert found_reply, "Child history lost the full reply behind its bounded preview"
    evidence["bounded_history"] = {
        "cut": cut,
        "bytes": len(response.body()),
        "native_bytes": child_page["bytes"],
        "row_ids": [item["id"] for item in child_page["rows"]],
    }
    evidence["outcomes"].append(
        dict(
            first_outcome,
            public_result_sha256 = hashlib.sha256(first_outcome["result"].encode()).hexdigest(),
        )
    )
    snapshot(page, "children-desktop-completed-oversized")
    dismiss(trigger)
    scenario(
        "A2-child-bounded-retained-outcome",
        f"{handle} attempt 1 completed; the bounded journal page resolved to the full reply and the retained preview stayed clipped while completion_pending remained true",
    )

    # Inspecting/reading the outcome cannot satisfy the parent completion debt.
    # Move the held model boundary via the native waiting tool, then verify the
    # next real provider input contains the completion supplied by Mimir.
    parent.tool("parent-await-one", "wait_for_updates", {"timeout_seconds": 30})
    parent = provider.request_matching(lambda request: not request.is_child(FIRST_OBJECTIVE))
    parent_content = json.dumps(parent.body.get("messages", []))
    assert (
        FIRST_RESULT in parent_content and handle in parent_content
    ), "Inspection stole completion owed to native parent"
    evidence["parent_completion_delivery"] = [
        {
            "handle": handle,
            "attempt": 1,
            "result_marker": FIRST_RESULT,
            "received_after_inspection": True,
        }
    ]
    provider.assert_no_request()

    parent.tool(
        "child-continue",
        "agent",
        {
            "operation": {"kind": "continue", "handle": handle},
            "brief": {
                "objective": SECOND_OBJECTIVE,
                "scope": "Demonstrate a terminal provider failure without changing any project files",
            },
            "description": "Continue retained inspection worker",
            "run_in_background": True,
        },
    )
    parent = provider.request_matching(lambda request: not request.is_child(SECOND_OBJECTIVE))
    assert admitted_identity(parent.tool_result("child-continue"), 2) == (handle, 2)
    evidence["attempts"].append(2)
    child = provider.request_matching(lambda request: request.is_child(SECOND_OBJECTIVE))
    expect(row(handle, 2)).to_have_attribute("data-child-status", "running", timeout = 60000)
    expect(row(handle, 1)).to_have_attribute("data-child-status", "done")
    historical = assert_outcome(read_detail(handle, 1), handle, 1, "completed")
    assert historical == first_outcome, "Continuation overwrote retained attempt-one outcome"
    trigger = open_inspector(handle, 1, "completed")
    expect(inspector).to_contain_text(FIRST_RESULT)
    expect(inspector).not_to_contain_text("completion owed")
    snapshot(page, "children-desktop-historical-attempt-one")

    # Attempt navigation lives in the more-actions menu; it is not a launch/continuation control.
    def show_attempt(attempt):
        inspector.get_by_role("button", name = "More agent actions", exact = True).focus()
        page.keyboard.press("Enter")
        page.get_by_role("menuitem", name = f"Show attempt {attempt}", exact = True).click()

    show_attempt(2)
    expect(inspector).to_have_attribute("data-child-attempt", "2")
    # Running attempt 2 has no retained result region; it never shows attempt 1's.
    expect(
        inspector.get_by_role("region", name = "Subagent result", exact = True).filter(
            has_text = FIRST_RESULT
        )
    ).to_have_count(0)
    show_attempt(1)
    expect(inspector).to_have_attribute("data-child-attempt", "1")
    expect(inspector).to_contain_text(FIRST_RESULT, timeout = 60000)
    evidence["keyboard_attempt_navigation"] = [
        {"handle": handle, "from_attempt": 1, "to_attempt": 2},
        {"handle": handle, "from_attempt": 2, "to_attempt": 1},
    ]
    dismiss(trigger)

    # Lose only a browser subscription, then reopen this exact native identity.
    # Hold the outage across automatic retries until we observe the banner.
    def disconnect(route):
        route.abort("connectionreset")

    page.route(event_url, disconnect)
    try:
        reopen_same()
        expect(status).to_contain_text("Disconnected", timeout = 60000)
        snapshot(page, "children-desktop-disconnected")
    finally:
        page.unroute(event_url, disconnect)
    reopen_same()
    expect_connected(page)
    # The same native request is still the running one (no replay below).
    expect(status).to_have_text("Running", timeout = 60000)
    expect(row(handle, 1)).to_have_attribute("data-child-status", "done", timeout = 60000)
    expect(row(handle, 2)).to_have_attribute("data-child-status", "running", timeout = 60000)
    provider.assert_no_request()
    scenario(
        "A2-child-continuation-disconnect",
        f"Continuation admitted the same {handle} attempt 2 while attempt 1 stayed completed and retained; browser-only disconnect/same-ID reopen recovered both attempts without native/provider replay",
    )

    page.set_viewport_size({"width": 390, "height": 844})
    trigger = open_inspector(handle, 2, "running")
    # The narrow layout stacks the workspace below the main session.
    box = panel.bounding_box()
    main = page.get_by_test_id("coding-shell").bounding_box()
    assert box and main and box["y"] >= main["y"] + main["height"] - 1
    assert abs(box["x"] - main["x"]) <= 1 and abs(box["width"] - main["width"]) <= 1
    assert box["x"] >= 0 and box["x"] + box["width"] <= 391 and box["y"] + box["height"] <= 845
    evidence["narrow_inspector_box"] = box
    assert page.evaluate(
        "document.documentElement.scrollWidth <= window.innerWidth"
    ), "Narrow inspector created horizontal document overflow"
    # Trial click checks actual pointer reachability without cancelling work.
    stop.click(trial = True)
    expect(stop).to_be_visible()
    expect(stop).to_be_enabled()
    stop.focus()
    expect(stop).to_be_focused()
    expect(inspector).to_be_visible()
    snapshot(page, "children-narrow-running")
    dismiss(trigger)
    scenario(
        "A10-child-narrow-keyboard",
        "390x844 inspector stacked below the main conversation, no horizontal overflow; Enter activation, Escape dismissal and exact activating-row focus restored; inspection-only controls and main-session Stop available",
    )

    child.fail()
    expect(row(handle, 2)).to_have_attribute("data-child-status", "failed", timeout = 60000)
    trigger = open_inspector(handle, 2, "failed")
    expect(inspector).to_contain_text("failed", ignore_case = True)
    second_detail = read_detail(handle, 2)
    second_outcome = assert_outcome(second_detail, handle, 2, "failed")
    assert "subagent failed" in second_outcome["error"].lower()
    assert "ACCEPTANCE_PROVIDER_FAILURE" not in json.dumps(second_detail)
    expect(inspector).not_to_contain_text("ACCEPTANCE_PROVIDER_FAILURE")
    assert second_detail["child"]["completion_pending"] is True
    expect(inspector).to_contain_text(second_outcome["error"], timeout = 60000)
    evidence["outcomes"].append(second_outcome)
    snapshot(page, "children-narrow-failed")
    dismiss(trigger)
    parent.tool("parent-await-two", "wait_for_updates", {"timeout_seconds": 30})
    parent = provider.request_matching(lambda request: not request.is_child(SECOND_OBJECTIVE))
    parent_content = json.dumps(parent.body.get("messages", []))
    # The public error deliberately omits native provider diagnostics. Match
    # the parent completion by handle, attempt and status instead of UI prose.
    completions = re.findall(r"<subagent_completion>(.*?)</subagent_completion>", parent_content)
    assert any(
        f"<agent_id>{handle}</agent_id>" in item
        and "<attempt>2</attempt>" in item
        and "<status>failed</status>" in item
        and re.search(r"<result_preview>.+?</result_preview>", item)
        for item in completions
    ), "Failed completion was not delivered to native parent after inspection"
    evidence["parent_completion_delivery"].append(
        {"handle": handle, "attempt": 2, "error_received_after_inspection": True}
    )
    parent.text(FINAL_RESULT)
    expect(status).to_have_text("Completed", timeout = 60000)
    expect(page.get_by_test_id("coding-transcript")).to_contain_text(FINAL_RESULT, timeout = 60000)
    expect(stop).to_have_count(0)
    provider.assert_no_request()
    capture_events()
    assert "ACCEPTANCE_PROVIDER_FAILURE" not in json.dumps(
        evidence["events"]
    ), "Provider diagnostics reached the public child stream"
    evidence["ordered_view"] = validate_child_events(evidence["events"], handle)
    scenario(
        "A2-child-parent-completion-debt",
        f"Native parent received completed attempt 1 and failed attempt 2 after browser retained-outcome inspection; integrated both and settled request {ack['request_id']}",
    )

    # Full navigation must reconstruct historical row identities from native
    # saved data, not just the previous tab's in-memory live child inventory.
    page.reload()
    page.get_by_role("button", name = "Toggle Sidebar", exact = True).click()
    # The narrow sidebar sheet unmounts its rows once one is chosen, so the
    # open response and the composer's canonical folder identify the reopen.
    with page.expect_response(
        lambda response: response.url == base + f"/api/coding/conversations/{conversation}/open"
        and response.request.method == "POST",
        timeout = 60000,
    ) as reopened:
        saved_row(page, conversation).click()
    assert reopened.value.ok and reopened.value.json()["id"] == conversation
    expect(page.get_by_test_id("coding-canonical-cwd")).to_have_attribute(
        "title", reopened.value.json()["cwd"], timeout = 60000
    )
    expect_connected(page)
    expect(page.locator('[data-sidebar="sidebar"][data-mobile="true"]')).to_be_hidden(timeout = 60000)
    expect(row(handle, 1)).to_have_attribute("data-child-status", "done", timeout = 60000)
    expect(row(handle, 2)).to_have_attribute("data-child-status", "failed", timeout = 60000)
    trigger = open_inspector(handle, 1, "completed", reopened = True)
    expect(inspector).to_contain_text(FIRST_RESULT, timeout = 60000)
    assert assert_outcome(read_detail(handle, 1), handle, 1, "completed") == first_outcome
    snapshot(page, "children-narrow-reopened-historical")
    close_panel.click()
    expect(trigger).to_be_focused()
    trigger = open_inspector(handle, 2, "failed", reopened = True)
    assert assert_outcome(read_detail(handle, 2), handle, 2, "failed") == second_outcome
    snapshot(page, "children-narrow-reopened-failed")
    dismiss(trigger)
    page.set_viewport_size({"width": 1440, "height": 1000})
    trigger = open_inspector(handle, 2, "failed", reopened = True)
    snapshot(page, "children-desktop-reopened-failed")
    dismiss(trigger)
    scenario(
        "A2-child-saved-historical-inspection",
        f"Full page reload/saved reopen reconstructed exact {handle} attempts 1/2 and unchanged completed/failed outcomes; keyboard and Close-button dismissal restored focus",
    )
    evidence["status"] = "passed"
