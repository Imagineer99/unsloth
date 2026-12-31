# SPDX-License-Identifier: AGPL-3.0-only
"""Decide whether a Mimir call to one of Studio's MCP servers runs (0), asks first (10) or is refused (125)."""

import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
# The backend logs to sys.stdout.
sys.stdout = open(os.devnull, "w", encoding = "utf-8")


def check(mode: str, server_id: str, tool: str, arguments: dict) -> tuple[int, str]:
    from core.inference import mcp_client, tools
    from core.inference.mcp_permissions import needs_approval
    from storage import mcp_servers_db

    row = mcp_servers_db.get_server(server_id)
    if row is None:
        # Not one of Studio's servers, or a deleted one, which the bridge refuses.
        return 0, ""
    if not mcp_client.tool_enabled(row, tool):
        return 125, f"{tool} is turned off for {row['display_name']}."
    # This process never listed the tools, so take their read-only hints from the bridge's listing.
    saved = json.loads(mcp_servers_db.saved_tools(row) or "null")
    if saved:
        mcp_client.cache_tools(server_id, saved["tools"])
    name = f"mcp__{server_id}__{tool}"
    asks = mode != "full" and needs_approval(
        name,
        arguments,
        mode,
        lambda: tools.is_high_risk_tool_call(name, arguments),
        for_agent = True,
    )
    return (10, f"{tool} on {row['display_name']}") if asks else (0, "")


def main() -> int:
    try:
        [mode] = sys.argv[1:]
        if mode not in {"ask", "auto", "off", "full"}:
            raise ValueError("Unknown permission mode.")
        request = json.load(sys.stdin)
        status, said = check(
            mode, request["server"], request["tool"], request.get("arguments") or {}
        )
    except Exception as exc:
        status, said = 125, str(exc)
    print(said, file = sys.stderr)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
