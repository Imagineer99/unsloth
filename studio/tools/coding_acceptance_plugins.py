# SPDX-License-Identifier: AGPL-3.0-only
"""Build and install the same Code plugins in each acceptance run's private home."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


PLUGINS = ("studio-frontend", "git-workspace", "studio-sandbox-terminal")


def parse_runtime_args(parser, *, install_timeout: int):
    runtime = parser.add_mutually_exclusive_group(required = True)
    runtime.add_argument("--mimir", type = Path, help = "Prebuilt native Mimir executable")
    runtime.add_argument(
        "--mimir-source", type = Path, help = "Build the CLI and all three Code plugins from source"
    )
    parser.add_argument(
        "--plugins",
        type = Path,
        help = "Built plugin root containing " + ", ".join(PLUGINS) + " (required with --mimir)",
    )
    parser.add_argument("--install-timeout", type = int, default = install_timeout)
    args = parser.parse_args()
    if args.mimir and not args.plugins:
        parser.error("--plugins is required with --mimir")
    if args.mimir_source and args.plugins:
        parser.error("--mimir-source builds its own plugins; omit --plugins")
    return args


def runtime_inputs(args, run: Path) -> tuple[Path, Path]:
    if args.mimir:
        return args.mimir.resolve(strict = True), args.plugins.resolve(strict = True)

    source = args.mimir_source.resolve(strict = True)
    plugins = run / "studio-plugins"
    with (run / "paired-build.log").open("w", encoding = "utf-8") as log:

        def build(command):
            subprocess.run(
                command,
                cwd = source,
                stdout = log,
                stderr = subprocess.STDOUT,
                check = True,
                timeout = 1200,
            )

        build(["cargo", "build", "--locked", "-p", "mimir-cli", "--bin", "mimir"])
        for slug in PLUGINS:
            build([sys.executable, "plugins/build.py", slug, "--output", str(plugins / slug)])
        metadata = json.loads(
            subprocess.check_output(
                ["cargo", "metadata", "--no-deps", "--format-version", "1"], cwd = source
            )
        )
    executable = "mimir.exe" if os.name == "nt" else "mimir"
    return Path(metadata["target_directory"]) / "debug" / executable, plugins


def plugin_files(plugins: Path):
    for slug in PLUGINS:
        yield plugins / slug / "mimir-plugin.toml"
        yield plugins / slug / "plugin.wasm"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def runtime_env(
    run: Path,
    mimir: Path,
    *,
    live: bool = False,
):
    # No inherited Studio runtime selection, project instructions or saved native profile.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("UNSLOTH_MIMIR_") and (live or not key.endswith("_API_KEY"))
    }
    native = run / "mimir-home"
    env.update(
        HOME = str(run),
        UNSLOTH_STUDIO_HOME = str(run / "studio-home"),
        MIMIR_CODING_AGENT_DIR = str(native),
        UNSLOTH_MIMIR_EXECUTABLE = str(mimir),
        UNSLOTH_MIMIR_LOCAL_SERVING = "0",
        CUDA_VISIBLE_DEVICES = "",
    )
    for key in (
        "MIMIR_SKILLS_DIR",
        "MIMIR_HOST_CONFIG",
        "MIMIR_MODELS_PATH",
        "CODING_ACCEPTANCE_DIST",
    ):
        env.pop(key, None)
    if not live:
        env.update(MIMIR_DISABLE_MODELS_FETCH = "1", MIMIR_MODELS_PATH = str(native / "catalog.json"))
    return env


def install_plugins(plugins: Path, *, env: dict, cwd: Path, log: Path, timeout: int):
    with log.open("w", encoding = "utf-8") as output:
        for path in plugin_files(plugins):
            if not path.is_file():
                raise FileNotFoundError(f"Missing Code plugin artifact: {path}")
        for slug in PLUGINS:
            print(f"Installing {slug}", file = output, flush = True)
            subprocess.run(
                [env["UNSLOTH_MIMIR_EXECUTABLE"], "plugin", "install", str(plugins / slug)],
                cwd = cwd,
                env = env,
                stdout = output,
                stderr = subprocess.STDOUT,
                check = True,
                timeout = timeout,
            )
