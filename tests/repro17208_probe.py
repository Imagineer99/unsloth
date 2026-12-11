# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026-present the Unsloth AI Inc. team. All rights reserved. See /studio/LICENSE.AGPL-3.0

import base64
import io
import json
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from auth import storage

from routes.data_recipe import jobs as route

IMAGE_MODEL = "stabilityai/sdxl-turbo"


def _png(color = (200, 30, 30), size = (8, 8)) -> str:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format = "PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


@pytest.fixture(name = "provider")
def fixture_provider():
    requests: list[tuple[str, dict]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, body))
            if self.path.endswith("/images/generations"):
                reply = {"created": 0, "data": [{"b64_json": _png()}]}
            else:
                reply = {
                    "id": "c",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "x",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "a picture"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                }
            data = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target = server.serve_forever, daemon = True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1", requests
    server.shutdown()


def _recipe(
    endpoint,
    *,
    model = IMAGE_MODEL,
    local = True,
):
    model_config = {
        "alias": "painter",
        "model": model,
        "provider": "p",
        "skip_health_check": True,
        "inference_parameters": {
            "generation_type": "image",
            "extra_body": {
                "size": "512x512",
                "steps": 1,
                "guidance": 0,
                "response_format": "b64_json",
            },
        },
    }
    if local:
        model_config["unsloth_diffusion_route"] = True
    return {
        "model_providers": [{"name": "p", "endpoint": endpoint, "provider_type": "openai"}],
        "model_configs": [model_config],
        "columns": [
            {
                "column_type": "sampler",
                "name": "subject",
                "sampler_type": "category",
                "params": {"values": ["mug", "lamp"]},
            },
            {
                "column_type": "image",
                "name": "photo",
                "model_alias": "painter",
                "prompt": "A product photo of a {{ subject }}",
            },
        ],
    }


def _paths(requests):
    return [path for path, _ in requests]

def test_image_endpoint(tmp_path, provider, monkeypatch):
    import os
    from core.data_recipe.service import build_config_builder, create_data_designer

    endpoint, requests = provider
    recipe = _recipe(endpoint, local=False)
    recipe["model_providers"][0]["is_local"] = True
    monkeypatch.setattr(route, "_resolve_local_v1_endpoint", lambda request: endpoint)
    monkeypatch.setattr(route, "_loaded_local_image_model", lambda: IMAGE_MODEL, raising=False)
    monkeypatch.setattr(storage, "create_api_key", lambda **kw: ("sk-unsloth-test", {"id": 7}))
    route._inject_local_providers(recipe, SimpleNamespace())
    # The loopback provider accepts a dummy key on both sides to isolate endpoint selection.
    recipe["model_providers"][0]["api_key"] = "local-test"
    designer = create_data_designer(recipe, artifact_path=str(tmp_path))
    def preview():
        return designer.preview(build_config_builder(recipe), num_records=1)

    if os.environ["REVISION"] == "base":
        with pytest.raises(Exception, match="Dataset is empty"):
            preview()
        assert set(_paths(requests)) == {"/v1/chat/completions"}
    else:
        assert len(preview().dataset) == 1
        assert _paths(requests) == ["/v1/images/generations"]
        assert requests[0][1]["prompt"] in {"A product photo of a mug", "A product photo of a lamp"}
    print(os.environ["REVISION"], "observed endpoints:", _paths(requests))

def test_legacy_sampler(tmp_path):
    from core.data_recipe.service import build_config_builder, create_data_designer
    recipe = {"columns": [{"name": "x", "column_type": "sampler", "sampler_type": "category",
                           "params": {"values": ["a", "b"]}}]}
    designer = create_data_designer(recipe, artifact_path=str(tmp_path))
    rows = designer.preview(build_config_builder(recipe), num_records=2).dataset
    assert len(rows) == 2
    print("sampler returned two rows")
