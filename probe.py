import ast, json, sys
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
from core.inference.tools import ALL_TOOLS
from state.tool_policy import set_tool_policy

# Exercise the production initial catalog selection, before optional integrations.
tree = ast.parse(Path("routes/inference.py").read_text())
functions = {n.name:n for n in tree.body if hasattr(n, "name")}
exec(ast.unparse(functions["_base_enable_tools"]))
body = functions["_select_request_tools"].body
start = next(i for i,n in enumerate(body) if ast.unparse(n).startswith("if not tools_on:"))
end = next(i for i,n in enumerate(body) if "BROWSER_SCREENSHOT" in ast.unparse(n))
select = compile(ast.Module(body[start:end], type_ignores=[]), "catalog", "exec")
adapter = Path("../frontend/src/features/chat/api/chat-adapter.ts").read_text()
local = adapter.rsplit("...(supportsTools &&",1)[1].split("mcp_enabled:",1)[0]
question = "request_user_input"
new = "questionTools.length > 0 || toolsEnabled" in local
assert new == ("...questionTools" in local) == (sys.argv[1]=="head")
assert "enable_tools: true" in local
out = {}
for client in ["current","legacy"]:
    enabled = new and client=="current"
    payload = SimpleNamespace(enabled_tools=[question] if enabled else None, enable_tools=enabled,thread_id="saved")
    for policy in [True,False,None]:
        set_tool_policy(policy)
        tools_on = _base_enable_tools(payload)
        ui_events = True
        exec(select)
        out[f"{client}-{policy}"] = sorted(t["function"]["name"] for t in tools)
print(json.dumps(out,indent=2))
Path(sys.argv[2]).write_text(json.dumps(out))
