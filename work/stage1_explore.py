"""Stage 1: parse level10 scene graph, report stats, find spawn points."""
import sys, json
sys.path.insert(0, r"C:\Not Backed Up C root\Windsurf Projects\Grafton\work")
from grafton_lib import get_env, DATA_DIR
import os

LEVEL = os.path.join(DATA_DIR, "level10")
env = get_env()
lvl = env.files[LEVEL]

objs = lvl.objects  # path_id -> ObjectReader
by_type = {}
for pid, o in objs.items():
    by_type.setdefault(o.type.name, {})[pid] = o

print({k: len(v) for k, v in by_type.items() if k in
       ("GameObject","Transform","MeshFilter","MeshRenderer","SkinnedMeshRenderer",
        "LODGroup","Material","Light","ReflectionProbe","OcclusionPortal","ParticleSystemRenderer")})

# GameObject info
gos = {}
for pid, o in by_type.get("GameObject", {}).items():
    t = o.read_typetree()
    gos[pid] = {"name": t["m_Name"], "active": t["m_IsActive"],
                "components": [c["component"]["m_PathID"] for c in t["m_Component"]
                               if c["component"]["m_FileID"] == 0]}

# component path_id -> (type, gameobject path_id)
comp_info = {}
for tname in ("Transform","MeshFilter","MeshRenderer","SkinnedMeshRenderer","LODGroup"):
    for pid, o in by_type.get(tname, {}).items():
        t = o.read_typetree()
        comp_info[pid] = (tname, t["m_GameObject"]["m_PathID"], t)

# renderer -> gameobject name
names_of_interest = []
spawn_like = []
for pid,(tn,go_pid,t) in comp_info.items():
    if tn in ("MeshRenderer","SkinnedMeshRenderer"):
        go = gos.get(go_pid, {})
        nm = go.get("name","")
        if any(s in nm.lower() for s in ("spawn","player","start","entry","door")):
            spawn_like.append((tn, pid, nm, go.get("active")))

print("\nSpawn-like objects:")
for s in spawn_like[:40]:
    print("  ", s)

# how many mesh renderers enabled & active chain (approx: GO active only, ignore ancestors for now)
en=0; dis=0
for pid,(tn,go_pid,t) in comp_info.items():
    if tn=="MeshRenderer":
        if t.get("m_Enabled",True) and gos.get(go_pid,{}).get("active",True): en+=1
        else: dis+=1
print("\nMeshRenderer enabled+GOactive:", en, "disabled/inactive:", dis)

# LODGroups
lods = by_type.get("LODGroup", {})
print("LODGroups:", len(lods))

# check mesh pptr file ids used
from collections import Counter
mf = Counter(); mr = Counter()
for pid,(tn,go_pid,t) in comp_info.items():
    if tn=="MeshFilter":
        mf[t["m_Mesh"]["m_FileID"]]+=1
    if tn=="MeshRenderer":
        for m in t["m_Materials"]:
            mr[m["m_FileID"]]+=1
print("\nMeshFilter mesh FileID usage:", mf.most_common())
print("MeshRenderer material FileID usage:", mr.most_common())
