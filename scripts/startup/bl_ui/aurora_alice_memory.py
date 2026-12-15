# SPDX-License-Identifier: GPL-2.0-or-later
"""User-controlled local Alice notes and project conversation history."""
import hashlib
import json
import math
import os
from pathlib import Path
import uuid

def path(root, blend_path, account):
    if not blend_path:
        raise ValueError("Save the .blend project first to enable persistent Alice history.")
    identity=os.path.normcase(os.path.realpath(blend_path))+"\0"+account
    return Path(root)/"alice-projects"/(hashlib.sha256(identity.encode()).hexdigest()+".json")

def read(root, blend_path, account):
    p=path(root,blend_path,account)
    if not p.exists():return {"notes":"","history":[],"references":[]}
    try:
        d=json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            raise ValueError()
        references=[]
        for item in d.get("references",[])[:128]:
            if not isinstance(item,dict):continue
            if not isinstance(item.get("id"),str) or not isinstance(item.get("path"),str):continue
            dimensions=item.get("dimensions")
            if (not isinstance(dimensions,list) or len(dimensions)!=3 or
                    any(type(value) not in (int,float) or not math.isfinite(value) or value<0 or value>100000 for value in dimensions)):
                dimensions=None
            references.append({
                "id":item["id"][:64],"path":item["path"][:2000],
                "view":item.get("view") if item.get("view") in {"FRONT","REAR","LEFT","RIGHT","TOP","PERSPECTIVE","OTHER"} else "OTHER",
                "source_of_truth":item.get("source_of_truth",False) is True,
                "note":item.get("note","")[:2000] if isinstance(item.get("note",""),str) else "",
                "dimensions":dimensions,
            })
        return {"standards":str(d.get("standards",""))[:4000],
                "decisions":str(d.get("decisions",""))[:4000],
                "notes":str(d.get("notes",""))[:12000],
                "history":[m for m in d.get("history",[]) if isinstance(m,dict) and m.get("role") in ("user","assistant") and isinstance(m.get("content"),str)][-40:],
                "references":references}
    except (OSError,ValueError,TypeError):
        raise ValueError("Local Alice project history could not be read.") from None

def write(root,blend_path,account,data):
    p=path(root,blend_path,account);p.parent.mkdir(parents=True,exist_ok=True)
    t=p.with_name(p.name+"."+uuid.uuid4().hex+".tmp")
    try:
        t.write_text(json.dumps(data,ensure_ascii=False),encoding="utf-8")
        os.replace(t,p)
    finally:t.unlink(missing_ok=True)

def clear(root,blend_path,account):
    path(root,blend_path,account).unlink(missing_ok=True)

def append(root,blend_path,account,user,answer):
    d=read(root,blend_path,account)
    d["history"]=(d["history"]+[{"role":"user","content":user[:12000]},{"role":"assistant","content":answer[:12000]}])[-40:]
    write(root,blend_path,account,d)
