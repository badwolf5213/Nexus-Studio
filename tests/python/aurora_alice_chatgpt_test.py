# SPDX-License-Identifier: GPL-2.0-or-later
import io
import json
import tempfile
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch
from bl_ui import aurora_alice_chatgpt as auth, aurora_alice_memory as memory, space_aurora_ai as ai

def stream(*items):
    return io.BytesIO(b"".join(b"data: "+json.dumps(i).encode()+b"\n\n" for i in items))
assert auth._stream(stream({"type":"response.output_text.delta","delta":"ok"},{"type":"response.completed"}))=="ok"
for bad in (stream({"type":"response.output_text.delta","delta":"partial"}),stream({"type":"response.failed"})):
    try:auth._stream(bad)
    except auth.AuthError:pass
    else:raise AssertionError("Incomplete stream accepted")
payloads=[]
class CompletedResponse(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def readline(self, limit=-1): return super().readline(limit)
def provider_open(request, timeout):
    payloads.append(json.loads(request.data))
    return CompletedResponse(b'data: {"type":"response.output_text.delta","delta":"ok"}\n\ndata: {"type":"response.completed"}\n\n')
provider_session={"access_token":"fixture-token","expires_at":10**12,"scopes":[auth.PLAN],"client_id":"fixture"}
with patch.object(auth, "_locked", side_effect=lambda _root: nullcontext()), \
     patch.object(auth, "_session", return_value=({}, provider_session)), \
     patch.object(auth, "_json", return_value={"models":[{"slug":"discovered-plan-model","visibility":"list"}]}), \
     patch.object(auth, "_open", side_effect=provider_open), patch.object(auth, "_save"):
    assert auth.request("fixture-root", [{"role":"user","content":"hello"}], "", "instructions") == "ok"
assert payloads[-1]["model"] == "discovered-plan-model", "Blank ChatGPT model should use automatic eligible-model discovery."
with patch.object(auth,"request",side_effect=auth.AuthError("blocked")),patch.object(ai.credentials,"api_key",side_effect=AssertionError("API fallback attempted")):
    try:ai._request([{"role":"user","content":"test"}],"")
    except auth.AuthError:pass
    else:raise AssertionError("OAuth failure was not reported")
body = json.dumps({"error": {"code": "3p_delegated_access_policy_denied"}}).encode()
denied = auth.urllib.error.HTTPError("https://api.openai.com/v1/models", 403, "Forbidden", {}, io.BytesIO(body))
class DeniedOpener:
    def open(self, request, timeout):
        raise denied
with patch.object(auth.urllib.request, "build_opener", return_value=DeniedOpener()):
    try:
        auth._open(auth.urllib.request.Request("https://api.openai.com/v1/models"))
    except auth.AuthError as exc:
        assert "workspace administrator" in str(exc)
        assert "Buying API credits does not change this policy" in str(exc)
        assert "No API fallback" in str(exc)
    else:
        raise AssertionError("Organization delegated-access denial was not explained")
with tempfile.TemporaryDirectory() as folder:
    root=Path(folder); project=str(root/"hut.blend")
    memory.write(root,project,"account-a",{"notes":"High-poly detail","history":[]})
    memory.append(root,project,"account-a","Make hut","Proposal")
    assert memory.read(root,project,"account-a")["notes"]=="High-poly detail"
    assert len(memory.read(root,project,"account-a")["history"])==2
    assert memory.read(root,project,"account-b")["history"]==[]
    assert memory.read(root,str(root/"other.blend"),"account-a")["notes"]==""
    memory.clear(root,project,"account-a")
    assert memory.read(root,project,"account-a")["notes"]==""
    if auth.sys.platform=="win32":
        secret=b"fixture-not-a-real-token"
        encrypted=auth._dpapi(secret)
        assert encrypted!=secret and auth._dpapi(encrypted,True)==secret
        with auth._locked(root):
            db=auth._load(root);auth._save(root,db)
            assert auth._load(root)["host"]==db["host"]
print("PASS: Alice OAuth stream completion, no paid fallback, project memory isolation, Windows DPAPI where supported")
