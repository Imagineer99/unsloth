import json
from pathlib import Path
a,b=[json.loads(Path(x+".json").read_text()) for x in ("before","head")]
assert "web_search" in a["current-True"]
assert not a["current-False"] and not b["current-False"]
assert "request_user_input" in b["current-None"]
missing=set(a["current-True"])-set(b["current-True"])
legacy="request_user_input" in b["legacy-True"]
print("Missing forced defaults:",sorted(missing))
print("Legacy offered interactive question:",legacy)
assert not missing and not legacy, "Saved chat tool compatibility regression"
