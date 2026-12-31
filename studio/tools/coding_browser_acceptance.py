#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Actual rendered coding acceptance; real native tools, no GPU or mocked execution APIs.

Build studio/frontend/dist and install backend dependencies and Playwright in a
task-owned venv. Run as a user subject to filesystem permissions (the suite
checks access to a mode-000 directory). Example from the repository root:
 .venv/bin/python -m playwright install chromium
 .venv/bin/python studio/tools/coding_browser_acceptance.py \
   --mimir-source ./mimir --workload plan --evidence-dir /tmp/studio-plan

To reuse a build, pass --mimir /path/to/mimir and --plugins /path/to/target/studio-plugins
instead of --mimir-source. Use --workload opening for a shorter smoke test.
The child server mounts production auth/coding modules and built Studio UI only,
not ML/training startup. Default deterministic mode uses an external HTTP protocol
fixture and real native tools, not a live model. For live, inputs-live and file-changes-live,
supply provider credentials via environment variables. Every workload uses a
fresh native profile and HOME. Saved credentials and settings are never copied.
Disposable projects, Studio auth and evidence stay in evidence-dir. Use a distinct
evidence directory for each run. --workload opening runs the previous opening suite;
--workload plan exercises native Plan refusal, each action, history and lost-ACK recovery.
--workload questions covers keyboard answers, durable history, stale targets,
pre/post-delivery ACK loss, reconnect/reopen and Stop while native ask_user waits.
--workload picker adds ticket-244 rendered model/reasoning/favorites/layout checks
and a held real native provider call to distinguish running from next selection.
Choosing a folder only selects it; the landing's Send creates a conversation and
sends its text. Idle conversations are therefore created through the authenticated
native HTTP API and opened deliberately from the sidebar.
--workload file-changes verifies real write/edit/edit profiles and replay, followed
by separately labelled synthetic rendered history edge cases. file-changes-live
requests the same operations from the environment-configured provider (180-second deadline).
--workload reading verifies paced real native streaming and reader geometry/focus
at desktop/narrow sizes, then explicitly SYNTHETIC bounded long-history pages,
repeated/large diffs and tool outputs with backward/forward access and reopen.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import secrets
import select
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from coding_acceptance_plugins import (
    install_plugins,
    parse_runtime_args,
    plugin_files,
    runtime_env,
    runtime_inputs,
    sha256,
)
from coding_provider_fixture import ProviderFixture
from coding_run_scenarios import run_scenarios
from coding_picker_scenarios import run_picker_scenarios
from coding_catalog_scenarios import run_catalog_scenarios
from coding_input_scenarios import prepare_input_project, input_scenarios, live_input_scenario
from coding_recovery_scenarios import run_recovery_scenarios
from coding_maintenance_scenarios import run_maintenance_scenarios, verify_shutdown
from coding_plan_scenarios import run_plan_scenarios
from coding_goal_scenarios import run_goal_scenarios
from coding_question_scenarios import run_question_scenarios
from coding_command_scenarios import run_command_scenarios
from coding_concurrency_scenarios import run_concurrency_scenarios
from coding_child_scenarios import CHILD_EVENT_CAPTURE, run_child_scenarios
from coding_file_change_scenarios import LIVE_PROFILE_OBSERVER, run_file_change_scenarios
from coding_reading_scenarios import READING_VIEW_FAULT, run_reading_scenarios
from coding_ui import (
    create_and_open,
    expect_connected,
    expect_opened,
    header_action,
    open_saved,
    prompt,
    refresh_saved,
    saved_row,
    show_sidebar,
)


WORKLOADS = (
    "opening",
    "deterministic",
    "picker",
    "catalog",
    "recovery",
    "maintenance",
    "plan",
    "goals",
    "questions",
    "commands",
    "concurrency",
    "children",
    "inputs",
    "live",
    "inputs-live",
    "file-changes",
    "file-changes-live",
    "reading",
)
FIXTURE_WORKLOADS = (
    "deterministic",
    "picker",
    "catalog",
    "recovery",
    "maintenance",
    "plan",
    "goals",
    "questions",
    "commands",
    "concurrency",
    "children",
    "inputs",
    "file-changes",
    "reading",
)


def shared_trust_path() -> Path:
    """Locate the actual native saved policy before installing isolated fixtures."""
    # mimir-memory::paths::agent_dir defaults to ~/.mimir/agent, not ~/.mimir.
    return (
        Path(os.environ.get("MIMIR_CODING_AGENT_DIR", Path.home() / ".mimir" / "agent"))
        / "trust.json"
    )


def link_compilation_cache(native: Path, cache: Path) -> Path:
    """Reuse only native content-keyed compilation, never another run's saved state."""
    cache = cache.resolve(strict = True)
    if not cache.is_dir() or cache.stat().st_uid != os.geteuid():
        raise ValueError("Compilation cache must be a task-owned directory")
    (native / "cache").mkdir(exist_ok = True)
    (native / "cache" / "wasmtime").symlink_to(cache, target_is_directory = True)
    return cache


def main() -> None:
    parser = argparse.ArgumentParser(description = __doc__)
    parser.add_argument(
        "--commands-package",
        type = Path,
        help = "Current packaged SDK test.commands contribution fixture (commands workload only)",
    )
    parser.add_argument(
        "--compilation-cache",
        type = Path,
        help = "Task-owned content-keyed Wasmtime cache only; never configuration/history/credentials",
    )
    parser.add_argument("--evidence-dir", type = Path, required = True)
    parser.add_argument(
        "--workload",
        choices = WORKLOADS,
        default = "deterministic",
        help = "Fixture workloads use controlled HTTP provider replies with real native execution; live workloads require provider credentials in the environment",
    )
    parser.add_argument("--browser", choices = ("chromium", "firefox"), default = "chromium")
    parser.add_argument(
        "--chrome",
        default = "/usr/bin/google-chrome" if Path("/usr/bin/google-chrome").is_file() else None,
        help = "Chromium executable (defaults to system Google Chrome or Playwright Chromium)",
    )
    args = parse_runtime_args(parser, install_timeout = 240)
    live = args.workload in ("live", "inputs-live", "file-changes-live")
    if live and args.compilation_cache:
        parser.error("Compilation cache reuse is restricted to isolated fixture workloads")
    if args.workload == "commands" and args.commands_package is None:
        parser.error("--commands-package is required for contributed command acceptance")
    root = Path(__file__).resolve().parents[2]
    evidence = args.evidence_dir.resolve()
    if evidence.is_relative_to(root):
        parser.error("Evidence must be outside the Git worktree")
    evidence.mkdir(parents = True, exist_ok = True)
    state_root = evidence / ("state-" + secrets.token_hex(4))
    state_root.mkdir()
    try:
        mimir, plugins = runtime_inputs(args, state_root)
    except Exception as exc:
        report = {
            "kind": "browser",
            "run_id": state_root.name,
            "command": [sys.executable, *sys.argv],
            "status": "failed",
            "setup_stage": "runtime-inputs",
            "error": str(exc),
            "cleanup": {"hosted_runtime_started": False},
        }
        (evidence / "report.json").write_text(json.dumps(report, indent = 2) + "\n", encoding = "utf-8")
        raise
    native = state_root / "mimir-home"
    native.mkdir()
    if args.compilation_cache:
        args.compilation_cache = link_compilation_cache(native, args.compilation_cache)
    provider = ProviderFixture() if args.workload in FIXTURE_WORKLOADS else None
    if provider:
        provider.configure(
            native,
            picker = args.workload in ("picker", "catalog"),
            images = args.workload == "inputs",
            subagents = args.workload == "children",
        )
    projects = state_root / "projects"
    projects.mkdir(exist_ok = True)
    first, second, denied = [
        projects / name for name in ("first-project", "second-project", "os-denied")
    ]
    for folder in (first, second, denied):
        folder.mkdir(exist_ok = True)
    (first / "src").mkdir(exist_ok = True)
    trust = {str(projects.resolve()): False}
    if args.workload in ("inputs", "inputs-live"):
        trust[str(first.resolve())] = True  # Only this fixture needs project skills.
        prepare_input_project(first, live = args.workload == "inputs-live")
    alias = projects / "first-alias"
    if not alias.exists():
        alias.symlink_to(first, target_is_directory = True)
    file_path = projects / "not-a-directory.txt"
    file_path.write_text("directory validation fixture\n", encoding = "utf-8")
    denied.chmod(0)
    trust_path = native / "trust.json"
    trust_path.write_text(json.dumps(trust) + "\n", encoding = "utf-8")
    shared_trust = shared_trust_path()

    def fingerprint(path):
        return sha256(path) if path.is_file() else None

    trust_before = fingerprint(trust_path)
    shared_before = fingerprint(shared_trust)
    password = secrets.token_urlsafe(24)
    env = runtime_env(state_root, mimir, live = live)
    env.update(
        CODING_ACCEPTANCE_PASSWORD = password,
        PYTHONPATH = str(root / "studio" / "backend"),
    )
    source_revisions = {
        "studio": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd = root, text = True).strip()
    }
    if args.mimir_source:
        source = args.mimir_source.resolve()
        if source == root / "mimir":
            source_revisions["mimir"] = source_revisions["studio"]
        elif (source / ".git").exists():
            source_revisions["mimir"] = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd = source, text = True
            ).strip()
    report = {
        "kind": "browser",
        "command": [sys.executable, *sys.argv],
        "source_revisions": source_revisions,
        "native_sha256": fingerprint(mimir),
        "plugin_sha256": {
            str(path.relative_to(plugins)): fingerprint(path) for path in plugin_files(plugins)
        },
        "frontend_index_sha256": fingerprint(root / "studio/frontend/dist/index.html"),
        "projects": {"first": str(first), "second": str(second)},
        "composition": "production coding/auth routers + built Studio UI + three installed Code plugins + native Mimir",
        "provider_workload": args.workload,
        "run_id": state_root.name,
        "viewports": [[1440, 1000], [390, 844]],
        "scenarios": [],
        "conversation_ids": [],
        "artifacts": [],
        "limitations": [
            "Unrelated Studio ML/training routers are not mounted by this CPU-only acceptance composition."
        ],
    }
    if args.compilation_cache:
        report["compilation_cache"] = str(args.compilation_cache)
    if provider:
        report["limitations"].append(
            "Deterministic HTTP protocol fixture is not live-model success; native plugin/runtime/tools are real."
        )

    def scenario(name, detail):
        report["scenarios"].append({"id": name, "status": "passed", "detail": detail})

    def snapshot(page, name):
        path = evidence / f"{name}.png"
        page.screenshot(path = str(path), full_page = True, animations = "disabled")
        report["artifacts"].append(str(path))

    setup_stage = "product-plugin-install"
    try:
        install_plugins(
            plugins,
            env = env,
            cwd = first,
            log = evidence / "plugin-install.log",
            timeout = args.install_timeout,
        )
        if args.workload == "commands":
            setup_stage = "commands-plugin-install"
            with (evidence / "commands-install.log").open("w", encoding = "utf-8") as output:
                subprocess.run(
                    [
                        str(mimir),
                        "plugin",
                        "install",
                        str(args.commands_package.resolve()),
                    ],
                    env = env,
                    cwd = first,
                    stdout = output,
                    stderr = subprocess.STDOUT,
                    check = True,
                    timeout = args.install_timeout,
                )
            report["commands_fixture_sha256"] = fingerprint(
                args.commands_package.resolve() / "plugin.wasm"
            )
    except BaseException as exc:
        # Setup is not browser/native-workload success. Preserve source/run/hash
        # evidence even when an incompatible or stale runtime refuses installation.
        denied.chmod(0o700)
        if provider:
            provider.close()
        report.update(
            status = "failed",
            setup_stage = setup_stage,
            error = str(exc),
            cleanup = {
                "hosted_runtime_started": False,
                "provider_thread_settled": not provider.thread.is_alive() if provider else None,
            },
        )
        (evidence / "report.json").write_text(json.dumps(report, indent = 2) + "\n", encoding = "utf-8")
        raise
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    output = (evidence / "server.log").open("w", encoding = "utf-8")
    server_args = [
        sys.executable,
        "-m",
        "uvicorn",
        "tests.coding_acceptance_app:create_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
    ]
    server = subprocess.Popen(
        server_args,
        cwd = root / "studio" / "backend",
        env = env,
        stdout = output,
        stderr = subprocess.STDOUT,
    )

    def restart_server(*, native_crash = False):
        nonlocal server
        import psutil

        children = [
            child
            for child in psutil.Process(server.pid).children()
            if child.cmdline()[1:] == ["plugin", "run", "studio.frontend"]
        ]
        assert len(children) == 1
        before = children[0].pid
        if native_crash:
            # Fault-inject owner loss only into this acceptance server's verified
            # product child. A normal clean quit instead records a manual pause.
            children[0].kill()
            children[0].wait(timeout = 45)
        server.terminate()
        assert server.wait(timeout = 45) in (0, -15)
        assert not children[0].is_running(), "Acceptance restart left its native owner running"
        report.setdefault("runtime_generations", []).append(
            {
                "pid": before,
                "native_settled": True,
                "mode": "abrupt-native-owner-loss" if native_crash else "awaited-clean-shutdown",
                "request_cleanup_awaited": not native_crash,
            }
        )
        server = subprocess.Popen(
            server_args,
            cwd = root / "studio" / "backend",
            env = env,
            stdout = output,
            stderr = subprocess.STDOUT,
        )
        startup_deadline = time.monotonic() + 60
        while time.monotonic() < startup_deadline:
            assert server.poll() is None, "Restarted acceptance server exited"
            try:
                urllib.request.urlopen(base + "/api/auth/status", timeout = 1).close()
                return server.pid
            except (urllib.error.URLError, TimeoutError):
                time.sleep(0.1)
        raise AssertionError("Restarted acceptance server did not become ready")

    try:
        # Cold imports on this shared host can exceed the former 10-second
        # connection-refusal loop. Bound setup by a recorded wall-clock deadline;
        # native protocol, behavioral assertions and cleanup deadlines are unchanged.
        report["server_startup_deadline_seconds"] = 60
        startup_deadline = time.monotonic() + 60
        while time.monotonic() < startup_deadline:
            if server.poll() is not None:
                raise RuntimeError("Acceptance server exited; inspect server.log")
            try:
                urllib.request.urlopen(base + "/api/auth/status", timeout = 1)
                break
            except (urllib.error.URLError, TimeoutError):
                time.sleep(0.1)
        else:
            raise RuntimeError("Acceptance server did not become ready")
        from playwright.sync_api import sync_playwright, expect

        with sync_playwright() as playwright:
            if args.browser == "firefox":
                browser = playwright.firefox.launch(
                    headless = True,
                    firefox_user_prefs = {
                        "gfx.webrender.software": True,
                        "layers.acceleration.disabled": True,
                    },
                )
            else:
                browser = playwright.chromium.launch(
                    executable_path = args.chrome, headless = True, args = ["--disable-gpu"]
                )
            report["browser"] = {
                "engine": args.browser,
                "version": browser.version,
                "rendering": "hardware acceleration disabled",
            }
            context = browser.new_context(viewport = {"width": 1440, "height": 1000})
            context.add_init_script(
                "localStorage.setItem('unsloth_show_loaded_models_indicator', 'true')"
            )
            if args.workload == "concurrency":
                from coding_recovery_scenarios import VIEW_FAULT_SCRIPT
                context.add_init_script(VIEW_FAULT_SCRIPT)
            if args.workload == "children":
                context.add_init_script(CHILD_EVENT_CAPTURE)
            if args.workload in ("file-changes", "file-changes-live"):
                context.add_init_script(LIVE_PROFILE_OBSERVER)
            if args.workload == "reading":
                context.add_init_script(READING_VIEW_FAULT)
            page = context.new_page()
            page.on(
                "pageerror", lambda error: report.setdefault("page_errors", []).append(str(error))
            )
            model_mutations = []
            model_polls = 0

            def observe_model_request(request):
                nonlocal model_polls
                path = urlparse(request.url).path
                if request.method == "GET" and path == "/api/inference/status":
                    model_polls += 1
                if (
                    request.method == "POST"
                    and path.startswith(("/api/inference/", "/api/coding/models/"))
                    and path.endswith(("/load", "/unload"))
                ):
                    model_mutations.append(path)

            page.on("request", observe_model_request)
            page.goto(base + "/code")
            expect(page).to_have_url(base + "/login")
            scenario("A6-auth-route", "Unauthenticated coding navigation redirects to Studio login")
            # Authenticate through the real Studio password endpoint, no auth dependency override.
            login = context.request.post(
                base + "/api/auth/login", data = {"username": "unsloth", "password": password}
            )
            assert login.ok, f"Login failed ({login.status})"
            tokens = login.json()
            page.evaluate(
                "tokens => { localStorage.setItem('unsloth_auth_token', tokens.access_token); localStorage.setItem('unsloth_auth_refresh_token', tokens.refresh_token); localStorage.setItem('unsloth_auth_session_mark', 'coding-acceptance'); }",
                tokens,
            )
            model_mutations.clear()
            page.goto(base + "/code")
            headers = {"Authorization": "Bearer " + tokens["access_token"]}
            expect(page.get_by_role("heading", name = "What should we build?")).to_be_visible()
            if args.workload == "opening":
                code = page.get_by_role("radio", name = "Code", exact = True)
                chat = page.get_by_role("radio", name = "Chat", exact = True)
                expect(code).to_be_checked()
                code.focus()
                page.keyboard.press("ArrowLeft")
                expect(chat).to_be_checked()
                expect(page).to_have_url(base + "/chat")
                chat.focus()
                page.keyboard.press("ArrowRight")
                expect(code).to_be_checked()
                expect(page).to_have_url(base + "/code")
                scenario(
                    "A10-mode-keyboard",
                    "Arrow keys switched between Code and Chat with matching route and selected radio",
                )
            expect(page.get_by_test_id("coding-opened-conversation")).to_have_text(
                "New conversation"
            )
            expect(page.get_by_role("button", name = "Send", exact = True)).to_be_disabled()
            chooser = page.get_by_test_id("coding-project-chooser")
            expect(chooser).to_have_text("No project")
            surface = page.get_by_test_id("coding-composer-surface")
            composer_box = surface.bounding_box()
            chooser_box = chooser.bounding_box()
            assert (
                composer_box
                and chooser_box
                and composer_box["y"] + composer_box["height"] <= chooser_box["y"]
            )
            snapshot(page, "desktop-unopened")
            prompt(page).fill("A folder is optional.")
            expect(page.get_by_role("button", name = "Send", exact = True)).to_be_enabled()
            assert surface.bounding_box()["height"] == composer_box["height"]
            prompt(page).press("Shift+Enter")
            assert surface.bounding_box()["height"] == composer_box["height"]
            prompt(page).press("Shift+Enter")
            page.wait_for_function(
                "height => document.querySelector('[data-testid=coding-composer-surface]').offsetHeight > height",
                arg = composer_box["height"],
            )
            prompt(page).fill("")
            expect(surface).to_have_css("height", f'{composer_box["height"]:g}px')
            scenario(
                "A10-layout",
                "1440x1000: the welcome prompt holds two lines, grows for a third and shrinks on clearing, with an optional project below",
            )

            def browse(path):
                field = page.get_by_role("combobox", name = "Folder path", exact = True)
                field.fill(str(path))
                expect(field).to_have_value(str(path))
                expect(page.get_by_role("listbox", name = "Host folders")).to_have_attribute(
                    "aria-busy", "false", timeout = 60000
                )

            def choose_folder():
                chooser.click()
                page.get_by_role("menuitem", name = "Open folder…", exact = True).click()
                dialog = page.get_by_role("dialog")
                expect(dialog).to_be_visible(timeout = 60000)
                # The dialog starts an initial OS browse of the selected folder (which a
                # previous step may have removed). Await its rendered outcome before
                # filling so that initialization is not typing into the field.
                expect(dialog.get_by_role("combobox", name = "Folder path")).to_be_focused()
                expect(dialog.get_by_role("listbox", name = "Host folders")).to_have_attribute(
                    "aria-busy", "false", timeout = 60000
                )

            def select_folder(path):
                # Choosing only selects where the next conversation runs.
                choose_folder()
                browse(path)
                expect(page.get_by_test_id("coding-browsed-path")).to_have_text(
                    str(Path(path).resolve())
                )
                page.get_by_role("button", name = "Use this folder", exact = True).click()
                expect(page.get_by_role("dialog")).not_to_be_visible(timeout = 60000)
                expect(chooser).to_have_text(Path(path).resolve().name)
                return Path(path).resolve()

            def saved_ids():
                listed = context.request.get(base + "/api/coding/conversations", headers = headers)
                assert listed.ok, listed.status
                return {item["id"] for item in listed.json()["conversations"]}

            choose_folder()
            for name, path, message in (
                ("missing", projects / "missing" / "child", "does not exist"),
                ("file", file_path, "not a file"),
                ("denied", denied, "denies access"),
            ):
                browse(path)
                expect(page.get_by_role("alert").filter(has_text = message)).to_be_visible()
                expect(
                    page.get_by_role("button", name = "Use this folder", exact = True)
                ).to_be_disabled()
                snapshot(page, "desktop-" + name)
                scenario(
                    "A6-folder-" + name,
                    "Real host OS failure shown with actionable error; folder selection disabled",
                )
            page.get_by_role("button", name = "Cancel", exact = True).click()
            expect(chooser).to_have_text("No project")
            # A conversation is created by the landing's Send together with its
            # first prompt. Without a prompt, create natively in the selected folder.
            selected = select_folder(alias)
            created, _ = create_and_open(page, context, base, headers, selected)
            first_id = created["id"]
            report["conversation_ids"].append(first_id)
            import psutil

            product = [
                child
                for child in psutil.Process(server.pid).children()
                if child.cmdline()[1:] == ["plugin", "run", "studio.frontend"]
            ]
            assert len(product) == 1, "Studio must supervise exactly one native product process"
            report["supervised_pid"] = product[0].pid
            cwd = page.get_by_test_id("coding-canonical-cwd")
            expect(cwd).to_have_attribute("title", str(first))
            expect(cwd).to_have_text(first.name)
            snapshot(page, "desktop-opened")
            scenario(
                "A6-canonical",
                "Symlink browsed and selected resolves to its canonical folder; native conversation reports canonical directory "
                + str(first),
            )
            for name, message in (
                ("native-missing", "does not exist"),
                ("native-denied", "denies access"),
            ):
                changing = projects / name
                changing.mkdir(exist_ok = True)
                header_action(page, "New conversation").click()
                expect(page.get_by_test_id("coding-opened-conversation")).to_have_text(
                    "New conversation"
                )
                select_folder(changing)
                if name == "native-missing":
                    changing.rmdir()
                else:
                    changing.chmod(0)
                try:
                    before = saved_ids()
                    draft = "Must not be sent: " + name
                    prompt(page).fill(draft)
                    with page.expect_response(
                        lambda response: response.url == base + "/api/coding/conversations"
                        and response.request.method == "POST",
                        timeout = 60000,
                    ) as refused:
                        page.get_by_role("button", name = "Send", exact = True).click()
                    assert not refused.value.ok, refused.value.status
                    expect(page.get_by_role("alert").filter(has_text = message)).to_be_visible(
                        timeout = 60000
                    )
                    expect(page.get_by_test_id("coding-opened-conversation")).to_have_text(
                        "New conversation"
                    )
                    expect(prompt(page)).to_have_value(draft)
                    assert (
                        saved_ids() == before
                    ), "Refused landing Send created a native conversation"
                    if provider:
                        provider.assert_no_request()
                    expect(saved_row(page, first_id)).to_be_visible()
                    snapshot(page, name)
                    scenario(
                        "A6-" + name,
                        "Folder changed after selection; the landing Send's native creation was refused with an actionable error, nothing was created or sent, the draft and the saved conversation were preserved",
                    )
                finally:
                    if changing.exists():
                        changing.chmod(0o700)
                prompt(page).fill("")
            created, _ = create_and_open(page, context, base, headers, second)
            second_id = created["id"]
            report["conversation_ids"].append(second_id)
            assert second_id != first_id
            expect(cwd).to_have_attribute("title", str(second))
            original = saved_row(page, first_id)
            reopened = open_saved(page, base, first_id)
            expect(cwd).to_have_attribute("title", str(first))
            expect_connected(page)
            scenario(
                "A6-change-reopen",
                "Different project creates a different native identity; deliberate reopen preserves first ID and cwd",
            )
            if args.workload == "opening":
                original.click(button = "right")
                page.get_by_role("menuitem", name = "Delete chat…").click()
                expect(page.get_by_role("dialog", name = "Delete this chat?")).to_be_visible()
                page.keyboard.press("Escape")
                expect(original).to_be_focused()
                expect_opened(page, first_id)
                scenario(
                    "A10-cancel-delete",
                    "Escape kept the chat and returned focus to its sidebar row",
                )
            if args.workload == "recovery":
                saved_second = saved_row(page, second_id)
                for failure, expected_error in (
                    ("denied", "denies access"),
                    ("missing", "does not exist"),
                ):
                    if failure == "denied":
                        second.chmod(0)
                    else:
                        second.rmdir()  # This empty disposable folder was created above by this run.
                    try:
                        saved_second.click()
                        expect(
                            page.get_by_role("alert").filter(has_text = expected_error)
                        ).to_be_visible(timeout = 60000)
                        expect_opened(page, first_id)
                        snapshot(page, "recovery-saved-folder-" + failure)
                    finally:
                        if failure == "missing":
                            second.mkdir()
                        second.chmod(0o700)
                scenario(
                    "A6-saved-folder-reopen-errors",
                    "Missing and OS-denied saved folders were refused on deliberate reopen even with retained native ownership; current conversation identity stayed unchanged, no replacement folder or fork",
                )
            if args.workload != "opening":
                try:
                    if args.workload == "goals":
                        run_goal_scenarios(
                            page,
                            context,
                            base,
                            provider,
                            first,
                            report,
                            scenario,
                            snapshot,
                            restart_server,
                        )
                        product = [
                            child
                            for child in psutil.Process(server.pid).children()
                            if child.cmdline()[1:] == ["plugin", "run", "studio.frontend"]
                        ]
                        assert len(product) == 1
                        report["supervised_pid"] = product[0].pid
                    elif args.workload == "picker":
                        run_picker_scenarios(
                            page, context, base, provider, first, report, scenario, snapshot
                        )
                    elif args.workload == "catalog":
                        run_catalog_scenarios(
                            page,
                            context,
                            base,
                            provider,
                            native,
                            first,
                            report,
                            scenario,
                            snapshot,
                            restart_server,
                        )
                    elif args.workload == "inputs":
                        input_scenarios(
                            page, context, base, provider, first, second_id, report, scenario, snapshot
                        )
                    elif args.workload == "inputs-live":
                        live_input_scenario(page, context, base, first, report, scenario, snapshot)
                    elif args.workload == "recovery":
                        run_recovery_scenarios(
                            page,
                            context,
                            base,
                            provider,
                            first,
                            second_id,
                            report,
                            scenario,
                            snapshot,
                            restart_server,
                            select_folder,
                        )
                        product = [
                            child
                            for child in psutil.Process(server.pid).children()
                            if child.cmdline()[1:] == ["plugin", "run", "studio.frontend"]
                        ]
                        assert len(product) == 1
                        report["supervised_pid"] = product[0].pid
                    elif args.workload == "maintenance":
                        run_maintenance_scenarios(
                            page,
                            context,
                            base,
                            provider,
                            first,
                            second_id,
                            report,
                            scenario,
                            snapshot,
                            server.pid,
                        )
                    elif args.workload == "plan":
                        run_plan_scenarios(
                            page,
                            context,
                            base,
                            provider,
                            first,
                            second_id,
                            report,
                            scenario,
                            snapshot,
                            opening_generation = reopened.json()["runtime_generation"],
                        )
                    elif args.workload == "questions":
                        run_question_scenarios(
                            page,
                            context,
                            base,
                            provider,
                            first,
                            second_id,
                            report,
                            scenario,
                            snapshot,
                        )
                    elif args.workload == "commands":
                        run_command_scenarios(
                            page, context, base, provider, first, report, scenario, snapshot
                        )
                    elif args.workload == "concurrency":
                        run_concurrency_scenarios(
                            page,
                            context,
                            base,
                            provider,
                            first,
                            second,
                            second_id,
                            alias,
                            report,
                            scenario,
                            snapshot,
                            select_folder,
                        )
                    elif args.workload == "children":
                        run_child_scenarios(
                            page,
                            context,
                            base,
                            provider,
                            first,
                            second_id,
                            report,
                            scenario,
                            snapshot,
                        )
                    elif args.workload in ("file-changes", "file-changes-live"):
                        run_file_change_scenarios(
                            page,
                            context,
                            base,
                            provider,
                            first,
                            second_id,
                            report,
                            scenario,
                            snapshot,
                            live = live,
                        )
                    elif args.workload == "reading":
                        run_reading_scenarios(
                            page,
                            context,
                            base,
                            provider,
                            first,
                            second_id,
                            report,
                            scenario,
                            snapshot,
                        )
                    else:
                        run_scenarios(
                            page,
                            context,
                            base,
                            provider,
                            first,
                            second_id,
                            report,
                            scenario,
                            snapshot,
                            live = live,
                        )
                except Exception:
                    show_error = page.get_by_role("button", name = "Show Error", exact = True)
                    if show_error.count():
                        show_error.click()
                        report["browser_failure_details"] = page.locator("pre").all_inner_texts()
                    snapshot(page, "failed-workload")
                    raise
            # The stream may recover before a disconnect banner can paint.
            # Assert the aborted request and successful replacement directly.
            event_url = base + f"/api/coding/conversations/{first_id}/events"
            aborted_events = []

            def abort_events(route):
                aborted_events.append(route.request.url)
                route.abort("connectionreset")

            page.route(event_url, abort_events, times = 1)
            show_sidebar(page)
            with page.expect_response(
                lambda response: response.url == event_url and response.ok, timeout = 60000
            ):
                with page.expect_response(
                    lambda response: response.url
                    == base + f"/api/coding/conversations/{first_id}/open"
                    and response.request.method == "POST",
                    timeout = 60000,
                ) as faulted:
                    original.click()
                assert faulted.value.ok
            assert aborted_events == [event_url]
            expect_connected(page)
            open_saved(page, base, first_id, ready = False)
            expect_connected(page)
            scenario(
                "A6-same-id-view-reopen",
                "After one browser SSE request was aborted, the view reconnected; deliberate same-ID reopen also acquired a fresh stream without changing identity",
            )
            # A separate actual native process owns a third conversation. The Studio
            # process must refuse it, leave its current owner alone, then open only
            # after that other process confirms EOF cleanup.
            with (evidence / "foreign-owner.log").open("w", encoding = "utf-8") as foreign_log:
                foreign = subprocess.Popen(
                    [str(mimir), "plugin", "run", "studio.frontend"],
                    env = env,
                    stdin = subprocess.PIPE,
                    stdout = subprocess.PIPE,
                    stderr = foreign_log,
                )
                try:
                    data = json.dumps(
                        {"id": 1, "method": "create", "params": {"cwd": str(second)}}
                    ).encode()
                    foreign.stdin.write(struct.pack(">I", len(data)) + data)
                    foreign.stdin.flush()

                    def read_exact(count):
                        result = b""
                        deadline = time.monotonic() + 60
                        while len(result) < count:
                            remaining = deadline - time.monotonic()
                            assert (
                                remaining > 0
                                and select.select([foreign.stdout], [], [], remaining)[0]
                            ), "Foreign native owner timed out"
                            chunk = os.read(foreign.stdout.fileno(), count - len(result))
                            assert chunk, "Foreign native owner disconnected"
                            result += chunk
                        return result

                    size = struct.unpack(">I", read_exact(4))[0]
                    assert 0 < size <= 1024 * 1024
                    result = json.loads(read_exact(size))
                    assert "result" in result, result
                    foreign_id = result["result"]["info"]["id"]
                    report["conversation_ids"].append(foreign_id)
                    refresh_saved(page)
                    owned_elsewhere = saved_row(page, foreign_id)
                    expect(owned_elsewhere).to_be_visible()
                    with page.expect_response(
                        lambda response: response.url
                        == base + f"/api/coding/conversations/{foreign_id}/open"
                        and response.request.method == "POST",
                        timeout = 60000,
                    ) as refusal:
                        owned_elsewhere.click()
                    assert (
                        refusal.value.status == 409
                    ), "Studio bypassed native execution lease admission"
                    refusal_detail = refusal.value.json()["detail"]
                    assert (
                        refusal_detail
                        == "Conversation is in use by another process. Close that owner before reopening."
                    ), refusal_detail
                    expect(page.get_by_role("alert").filter(has_text = refusal_detail)).to_be_visible(
                        timeout = 60000
                    )
                    expect_opened(page, first_id)
                    assert foreign.poll() is None, "Studio cancelled the foreign owner"
                    snapshot(page, "desktop-lease-refusal")
                    foreign.stdin.close()
                    assert foreign.wait(timeout = 30) == 0
                    open_saved(page, base, foreign_id)
                    scenario(
                        "A6-cross-process-lease",
                        "Browser showed in-use refusal without changing current ID or cancelling foreign owner; same ID opened after confirmed native EOF cleanup",
                    )
                finally:
                    if foreign.poll() is None:
                        foreign.stdin.close()
                        try:
                            foreign.wait(timeout = 30)
                        except subprocess.TimeoutExpired:
                            foreign.kill()
                            foreign.wait()
            children = psutil.Process(server.pid).children()
            product = [
                child
                for child in children
                if child.cmdline()[1:] == ["plugin", "run", "studio.frontend"]
            ]
            assert (
                len(product) == 1
            ), "Studio must supervise one product process across conversations"
            assert (
                report["supervised_pid"] == product[0].pid
            ), "Studio replaced the native owner during browser scenarios"
            scenario(
                "A1-one-runtime",
                f"{len(report['conversation_ids'])} native conversations retained in one Studio-supervised product process; PID unchanged",
            )
            page.set_viewport_size({"width": 390, "height": 844})
            # The folder chooser belongs to a new conversation's landing.
            show_sidebar(page)
            header_action(page, "New conversation").click()
            expect(chooser).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            chooser.click()
            page.get_by_role("menuitem", name = "Open folder…", exact = True).click()
            expect(page.get_by_role("dialog")).to_be_visible()
            expect(page.get_by_role("combobox", name = "Folder path", exact = True)).to_be_focused()
            snapshot(page, "narrow-picker")
            page.keyboard.press("Escape")
            expect(page.get_by_role("dialog")).not_to_be_visible()
            expect(chooser).to_be_focused()
            # Leave the last native conversation open again for the remaining checks.
            open_saved(page, base, foreign_id)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            snapshot(page, "narrow-opened")
            scenario(
                "A10-narrow-keyboard",
                "390x844: no horizontal document overflow; landing folder picker focus, Escape dismissal and chip focus restored; saved conversation reopened from the narrow sidebar",
            )
            # Requests on known IDs still require ordinary Studio authentication.
            unauth = playwright.request.new_context(base_url = base)
            from urllib.parse import urlencode

            denied_requests = []
            for method, path, kwargs in (
                ("get", "/api/coding/runtime", {}),
                (
                    "post",
                    "/api/coding/runtime/restart",
                    {"data": {"scope": "all_hosted_conversations"}},
                ),
                ("get", "/api/coding/projects/browse", {}),
                ("get", "/api/coding/catalog?" + urlencode({"cwd": str(first)}), {}),
                ("get", "/api/coding/conversations", {}),
                ("post", "/api/coding/conversations", {"data": {"cwd": str(first)}}),
                ("post", f"/api/coding/conversations/{first_id}/open", {}),
                ("get", f"/api/coding/conversations/{first_id}/events", {}),
                ("get", f"/api/coding/conversations/{first_id}/models", {}),
                ("post", f"/api/coding/conversations/{first_id}/models/refresh", {}),
                ("get", f"/api/coding/conversations/{first_id}/overlap", {}),
                ("get", f"/api/coding/conversations/{first_id}/skills", {}),
                (
                    "post",
                    f"/api/coding/conversations/{first_id}/prompts",
                    {
                        "data": {
                            "submission_key": "unauthenticated-valid-key",
                            "text": "Must not execute",
                        }
                    },
                ),
                (
                    "post",
                    f"/api/coding/conversations/{first_id}/requests/{report.get('workload', report.get('recovery', report.get('plan', report.get('children', report.get('file_changes', {}))))).get('requests', [{}])[0].get('request_id', 'known-request')}/cancel",
                    {},
                ),
                (
                    "post",
                    f"/api/coding/conversations/{first_id}/entries",
                    {"data": {"cut": {}, "anchor": "latest", "max_entries": 10, "max_bytes": 1024}},
                ),
                *(
                    (
                        (
                            "post",
                            f"/api/coding/conversations/{first_id}/mode",
                            {"data": {"mode": "build"}},
                        ),
                        (
                            "post",
                            f"/api/coding/conversations/{first_id}/plan-actions",
                            {
                                "data": {
                                    "plan_id": report["plan"]["plans"][-1]["id"],
                                    "revision": report["plan"]["plans"][-1]["revision"],
                                    "decision": "implement",
                                }
                            },
                        ),
                    )
                    if args.workload == "plan"
                    else ()
                ),
                (
                    "post",
                    f"/api/coding/conversations/{first_id}/goal",
                    {"data": {"revision": "unauthenticated-native-revision", "action": "pause"}},
                ),
            ):
                response = getattr(unauth, method)(path, **kwargs)
                assert response.status in (401, 403), (method, path, response.status)
                denied_requests.append({"method": method, "path": path, "status": response.status})
            if args.workload == "children":
                for attempt in report["children"]["attempts"]:
                    path = f"/api/coding/conversations/{first_id}/children/{report['children']['handle']}/attempts/{attempt}"
                    response = unauth.get(path)
                    assert response.status in (401, 403), (path, response.status)
                    denied_requests.append(
                        {"method": "get", "path": path, "status": response.status}
                    )
            unauth.dispose()
            if provider:
                provider.assert_no_request()
            report["unauthenticated_requests"] = denied_requests
            scenario(
                "A6-known-id-auth",
                f"All {len(denied_requests)} checked coding surfaces, including exact native identities and workload-specific controls, refused unauthenticated requests",
            )
            # The global loaded-model card polls text and media when enabled.
            # Give it more than two poll intervals and verify it didn't start
            # or cancel any ordinary workload from Coding.
            model_polls = 0
            page.wait_for_timeout(11000)
            assert model_polls, "No model status polls observed while the indicator was enabled"
            # The coding-only server has no inference routes, so the global
            # indicator can show a reconnecting card even with no models.
            close_models = page.get_by_role("button", name = "Close loaded models", exact = True)
            if close_models.is_visible():
                close_models.click()
            expect(close_models).to_have_count(0)
            assert not model_mutations, model_mutations
            report["ordinary_model_observer"] = {
                "preference_enabled": True,
                "minimum_observation_ms": 11000,
                "status_polls": model_polls,
                "mutation_requests": model_mutations,
            }
            scenario(
                "A9-ordinary-observer-isolation",
                "No ordinary model was loaded or unloaded while observing residency from Coding",
            )
            if args.workload == "maintenance":
                verify_shutdown(page, context, base, provider, report, scenario)
            browser.close()
        assert (
            fingerprint(trust_path) == trust_before
        ), "Isolated saved ancestor distrust was changed"
        assert (
            fingerprint(shared_trust) == shared_before
        ), "Shared saved trust changed during acceptance"
        report["trust"] = {
            "isolated_before": trust_before,
            "isolated_after": fingerprint(trust_path),
            "shared_before": shared_before,
            "shared_after": fingerprint(shared_trust),
            "shared_path": str(shared_trust),
        }
        scenario(
            "A6-saved-policy",
            "Opened/reopened beneath isolated saved ancestor distrust; isolated and real shared trust fingerprints unchanged",
        )
        report["status"] = report.get("workload", {}).get("status", "passed")
    except BaseException as exc:
        report["status"] = "failed"
        report["error"] = str(exc)
        raise
    finally:
        denied.chmod(0o700)
        server.terminate()
        try:
            server.wait(timeout = 45)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
            report["limitations"].append(
                "Acceptance server required forced termination; clean drain not established."
            )
        output.close()
        if provider:
            provider.close()
        report["server_exit"] = server.returncode
        # A successful browser interaction is not proof that native owners drained.
        # Inspect the exact child captured above, not an arbitrary same-user PID.
        native_settled = (
            all(not child.is_running() for child in product) if "product" in locals() else None
        )
        with socket.socket() as probe:
            port_closed = probe.connect_ex(("127.0.0.1", port)) != 0
        report["cleanup"] = {
            "native_process_settled": native_settled,
            "server_port_closed": port_closed,
            "provider_thread_settled": not provider.thread.is_alive() if provider else None,
        }
        cleanup_failed = report.get("status") == "passed" and not (
            native_settled and port_closed and server.returncode in (0, -15)
        )
        if cleanup_failed:
            report["status"] = "failed"
            report["limitations"].append(
                "Acceptance cleanup did not confirm native settlement and a closed server port."
            )
        (evidence / "report.json").write_text(json.dumps(report, indent = 2) + "\n", encoding = "utf-8")
        if cleanup_failed:
            raise RuntimeError("Acceptance cleanup failed; inspect report.json and server.log")
    if report.get("status") in ("blocked", "failed"):
        raise SystemExit(2 if report["status"] == "blocked" else 1)


if __name__ == "__main__":
    main()
