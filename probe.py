# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

"""Exercise the built chat and API Monitor with an isolated, GPU-free API fixture."""

from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
from threading import Thread
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

MODEL = "unsloth/Qwen3.5-0.8B-GGUF"
VARIANT = "UD-Q4_K_XL"
SAVED_CONTEXT = 80000
RETRY_CONTEXT = 4096
OOM = "Couldn't allocate memory. Try lowering the context length."
DRIVER = (
    'llama-server could not load its CUDA kernels ("no kernel image is available for execution"): '
    "this llama.cpp CUDA build has no kernels for this GPU's architecture. "
    "This is not the GGUF file and not out of memory. Use the CPU or Vulkan backend. "
    "Full log: /tmp/llama.log"
)
VIEWPORT = {"width": 1440, "height": 850}


class AppHandler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if urlsplit(self.path).path in ("/chat", "/api-monitor"):
            self.path = "/index.html"
        super().do_GET()

    def log_message(self, *_args):
        pass


class AppServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # Chromium may disconnect while the static server is closing a prefetch.
        if not isinstance(sys.exception(), (BrokenPipeError, ConnectionResetError)):
            super().handle_error(request, client_address)


@contextmanager
def serve(frontend):
    handler = partial(AppHandler, directory=str(frontend))
    with AppServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


class RecoveryApi:
    def __init__(self, origin, error):
        self.origin = origin
        self.error = error
        self.loads = []
        self.active_context = None
        self.chat_settings = {}

    def handle(self, route):
        request = route.request
        url = urlsplit(request.url)
        if f"{url.scheme}://{url.netloc}" != self.origin:
            route.abort()
            return
        path = url.path
        if not path.startswith("/api/"):
            route.continue_()
            return
        if path == "/api/inference/load" and request.method == "POST":
            body = request.post_data_json
            self.loads.append({
                field: body.get(field)
                for field in ("model_path", "gguf_variant", "max_seq_length")
            })
            if len(self.loads) == 1:
                route.fulfill(status=500, json={"detail": self.error})
            else:
                self.active_context = body["max_seq_length"]
                route.fulfill(json={
                    "model": MODEL,
                    "status": "loaded",
                    "is_gguf": True,
                    "context_length": self.active_context,
                })
            return
        if path == "/api/chat/settings":
            if request.method == "PUT":
                self.chat_settings.update(request.post_data_json)
            route.fulfill(json={"settings": self.chat_settings})
            return
        empty_inventory = {"models": [], "models_dir": "/models", "hf_cache_dir": "/hf"}
        responses = {
            "/api/auth/status": {"initialized": True, "requires_password_change": False, "login_mode": "single", "full_access": True},
            "/api/health": {"status": "healthy"},
            "/api/models/list": {"models": [], "default_models": []},
            "/api/models/loras": {"loras": [], "outputs_dir": "/output"},
            "/api/hub/local": empty_inventory,
            "/api/models/local": empty_inventory,
            "/api/hub/cached-models": {"cached": [], "scan_confirmed": True},
            "/api/hub/cached-gguf": {
                "cached": [{
                    "repo_id": MODEL, "load_id": MODEL, "size_bytes": 558772480,
                    "cache_path": "/hf/qwen", "capabilities": {"can_chat": True},
                }],
                "scan_confirmed": True,
            },
            "/api/hub/hidden-models": {"hidden": []},
            "/api/chat/threads": {"threads": [], "has_more": False},
            "/api/chat/projects": {"projects": []},
            "/api/chat/pins": {"pinnedIds": []},
            "/api/chat/pins/migrate": {"pinnedIds": []},
            "/api/settings/pinned-models": {"pinned": []},
            "/api/inference/status": {
                "active_model": MODEL if self.active_context is not None else None,
                "loaded_models": [MODEL] if self.active_context is not None else [],
                "is_gguf": self.active_context is not None,
                "context_length": self.active_context,
            },
            "/api/inference/validate": {
                "valid": True, "model": MODEL, "display_name": "Qwen3.5-0.8B-GGUF",
                "is_gguf": True, "is_downloaded": True, "context_length": 262144,
            },
            "/api/inference/unload": {"status": "unloaded"},
        }
        if path in ("/api/hub/gguf-variants", "/api/models/gguf-variants"):
            route.fulfill(json={
                "repo_id": MODEL,
                "variants": [{
                    "filename": f"Qwen3.5-0.8B-{VARIANT}.gguf",
                    "quant": VARIANT, "size_bytes": 558772480, "downloaded": True,
                    "cache_path": "/hf/qwen/model.gguf",
                }],
                "has_vision": False,
                "default_variant": VARIANT,
                "dependencies_resolved": True,
            })
        elif path in responses:
            route.fulfill(json=responses[path])
        else:
            route.fulfill(status=404, json={})


@contextmanager
def scene(browser, origin, path, error):
    api = RecoveryApi(origin, error)
    context = browser.new_context(viewport=VIEWPORT, color_scheme="light", reduced_motion="reduce", service_workers="block")
    # A fake owner token only for the browser fixture. No real credentials enter this run.
    owner = base64.urlsafe_b64encode(b'{"sub":"unsloth","role":"owner","exp":4102444800}').decode()
    settings = {
        "unsloth_auth_token": f"fixture.{owner}.fixture",
        "unsloth_load_settings": json.dumps({
            f"{MODEL}::{VARIANT}": {"contextLength": SAVED_CONTEXT},
        }),
    }
    context.add_init_script(
        "Object.entries(" + json.dumps(settings) + ").forEach(([key, value]) => localStorage.setItem(key, value))"
    )
    context.route("**/*", api.handle)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(12000)
    try:
        page.goto(origin + path, wait_until="domcontentloaded")
        yield page, api
        assert not errors, errors
    except Exception:
        print("Fixture loads:", api.loads, flush=True)
        print("Page path:", urlsplit(page.url).path, "page errors:", errors, flush=True)
        raise
    finally:
        context.close()


def fail_load(page, api, path):
    if path == "/chat":
        trigger = page.locator('[data-tour="chat-model-selector"]').first
    else:
        trigger = page.get_by_role("button", name="Model: Load models", exact=True)
    trigger.click()
    page.get_by_role("tab", name="On Device", exact=True).click()
    page.locator("[data-model-picker-option]", has_text="Qwen3.5-0.8B-GGUF").first.click()
    toast = page.locator("[data-sonner-toast]").filter(has_text=api.error).last
    expect(toast).to_be_visible(timeout=18000)
    assert api.loads == [{
        "model_path": MODEL, "gguf_variant": VARIANT, "max_seq_length": SAVED_CONTEXT,
    }], api.loads
    return toast, trigger


def chat_recovery(browser, origin, side, output):
    with scene(browser, origin, "/chat", OOM) as (page, api):
        toast, _ = fail_load(page, api, "/chat")
        action = toast.get_by_role("button", name="Adjust context", exact=True)
        page.keyboard.press("Escape")
        expect(page.get_by_role("button", name="Model: Select model", exact=True)).to_be_visible()
        page.get_by_role("button", name="Open run settings", exact=True).click()
        expect(page.get_by_role("button", name="Close run settings", exact=True)).to_be_visible()
        field = page.get_by_role("textbox", name="Context", exact=True)
        facts = {"initial_request": api.loads[0].copy()}
        if side == "before":
            expect(field).to_have_count(0)
            expect(action).to_have_count(0)
            facts.update(context_field_visible=False, toast_action_visible=False)
        else:
            notice = page.get_by_text("Last load failed", exact=False)
            if not notice.is_visible():
                page.get_by_role("button", name="Model", exact=True).click()
            expect(notice).to_be_visible()
            expect(field).to_be_visible()
            expect(field).to_have_value(re.compile(r"80,?000"))
            expect(action).to_be_visible()
            facts.update(context_field_visible=True, toast_action_visible=True,
                         context_value=int(field.input_value().replace(",", "")))
        if output:
            expect(toast).to_be_visible()
            page.screenshot(path=str(output / f"{side}.png"), animations="disabled")
        if side != "before":
            field.fill(str(RETRY_CONTEXT))
            with page.expect_response(lambda r: r.url.endswith("/api/inference/load") and r.request.method == "POST"):
                page.get_by_role("button", name="Load model", exact=True).click()
            assert api.loads == [facts["initial_request"], {
                "model_path": MODEL, "gguf_variant": VARIANT, "max_seq_length": RETRY_CONTEXT,
            }], api.loads
            facts["retry_request"] = api.loads[-1]
        print("PASS chat:", json.dumps(facts), flush=True)
        return facts


def monitor_focus(browser, origin, side):
    with scene(browser, origin, "/api-monitor", OOM) as (page, api):
        toast, trigger = fail_load(page, api, "/api-monitor")
        action = toast.get_by_role("button", name="Adjust context", exact=True)
        if side == "before":
            expect(action).to_have_count(0)
            print("PASS baseline API Monitor has no Adjust context action", flush=True)
            return
        action.focus()
        action.press("Enter")
        assert urlsplit(page.url).path == "/api-monitor"
        field = page.get_by_role("textbox", name="Context", exact=True)
        expect(field).to_be_visible()
        if side == "head":
            expect(trigger).to_be_focused()
            expect(field).not_to_be_focused()
            print("REPRODUCED head: API Monitor restored focus to the model picker", flush=True)
        else:
            expect(field).to_be_focused()
            print("PASS candidate: API Monitor keyboard action focused Context", flush=True)


def driver_action(browser, origin, side):
    with scene(browser, origin, "/chat", DRIVER) as (page, api):
        toast, _ = fail_load(page, api, "/chat")
        action = toast.get_by_role("button", name="Adjust context", exact=True)
        logs = toast.get_by_role("button", name="View logs", exact=True)
        if side == "head":
            expect(action).to_be_visible()
            expect(logs).to_have_count(0)
            print("REPRODUCED head: CUDA compatibility error replaced View logs", flush=True)
        else:
            expect(action).to_have_count(0)
            expect(logs).to_be_visible()
            print(f"PASS {side}: CUDA compatibility error kept View logs", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--frontend", type=Path, required=True)
    parser.add_argument("--side", choices=["before", "head", "candidate"], required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    html = args.frontend / "index.html"
    bundle_hash = hashlib.sha256(html.read_bytes()).hexdigest()
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
    print(f"REVISION {args.side} {args.revision} index_sha256={bundle_hash}", flush=True)
    with serve(args.frontend.resolve()) as origin, sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            facts = chat_recovery(browser, origin, args.side, args.output)
            monitor_focus(browser, origin, args.side)
            driver_action(browser, origin, args.side)
        finally:
            browser.close()
    if args.output:
        (args.output / f"{args.side}.json").write_text(json.dumps({
            "revision": args.revision,
            "index_sha256": bundle_hash,
            "app_origin": origin,
            "viewport": VIEWPORT,
            "fixture": "Injected OOM response and synthetic cached GGUF, no inference",
            "facts": facts,
        }, indent=2))


if __name__ == "__main__":
    main()
