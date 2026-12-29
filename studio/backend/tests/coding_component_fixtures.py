# SPDX-License-Identifier: AGPL-3.0-only
"""A complete catalog for protocol tests with a simulated native process."""

import json

from core import coding_components as components


def catalog():
    return {
        "runtime_version": components.HOST,
        "packages": [
            {
                "id": plugin_id,
                "version": version,
                "compatible": True,
                "lifetime": lifetime,
                "enabled_frontends": ["headless"],
            }
            for plugin_id, (_, version, lifetime) in components.PLUGINS.items()
        ],
    }


def catalog_script():
    return f"""if sys.argv[1:] == ["plugin","list","--json"]:
    print({json.dumps(catalog())!r})
    sys.exit(0)"""


def development_bundle(root):
    for plugin_id, (folder, version, _) in components.PLUGINS.items():
        directory = root / folder
        directory.mkdir(parents = True)
        (directory / "mimir-plugin.toml").write_text(
            f'id = "{plugin_id}"\nversion = "{version}"\nartifact = "plugin.wasm"\n',
            encoding = "utf-8",
        )
        (directory / "plugin.wasm").write_bytes(b"fixture")
    return str(root)
