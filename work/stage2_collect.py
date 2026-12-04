"""Stage 2: build render item list (mesh + materials + world matrix) from level10."""
import sys, os, pickle, math
sys.path.insert(0, r"C:\Not Backed Up C root\Windsurf Projects\Grafton\work")
from grafton_lib import get_env, DATA_DIR
from collections import Counter, defaultdict

LEVEL = os.path.join(DATA_DIR, "level10")
env = get_env()
lvl = env.files[LEVEL]
objs = lvl.objects

# ---------- quaternion / matrix helpers (column-vector convention) ----------
def qmul(a, b):
    ax, ay, az, aw = a; bx, by, bz, bw = b
    return (aw*bx + ax*bw + ay*bz - az*by,
            aw*by - ax*bz + ay*bw + az*bx,
            aw*bz + ax*by - ay*bx + az*bw,
            aw*bw - ax*bx - ay*by - az*bz)

def qrot(q, v):
    # rotate vector v by quaternion q
    x, y, z, w = q
    vx, vy, vz = v
    # t = 2 * cross(q.xyz, v)
    tx = 2*(y*vz - z*vy); ty = 2*(z*vx - x*vz); tz = 2*(x*vy - y*vx)
    return (vx + w*tx + (y*tz - z*ty),
            vy + w*ty + (z*tx - x*tz),
            vz + w*tz + (x*ty - y*tx))

def trs_matrix(t):
    """local TRS -> 4x4 row-major list (m[row][col]), column-vector convention."""
    q = (t["m_LocalRotation"]["x"], t["m_LocalRotation"]["y"],
         t["m_LocalRotation"]["z"], t["m_LocalRotation"]["w"])
    p = (t["m_LocalPosition"]["x"], t["m_LocalPosition"]["y"], t["m_LocalPosition"]["z"])
    s = (t["m_LocalScale"]["x"], t["m_LocalScale"]["y"], t["m_LocalScale"]["z"])
    x, y, z, w = q
    # rotation matrix (row-major)
    r = [
        [1-2*(y*y+z*z), 2*(x*y-z*w),   2*(x*z+y*w)],
        [2*(x*y+z*w),   1-2*(x*x+z*z), 2*(y*z-x*w)],
        [2*(x*z-y*w),   2*(y*z+x*w),   1-2*(x*x+y*y)],
    ]
    # M = T * R * S
    m = [[0.0]*4 for _ in range(4)]
    for i in range(3):
        for j in range(3):
            m[i][j] = r[i][j]*s[j]
        m[i][3] = p[i]
    m[3][3] = 1.0
    return m

def matmul(a, b):
    return [[sum(a[i][k]*b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]

def mat_vec(m, v):
    return tuple(sum(m[i][j]*v[j] for j in range(3)) + m[i][3] for i in range(3))

def mat_det3(m):
    return (m[0][0]*(m[1][1]*m[2][2]-m[1][2]*m[2][1])
            -m[0][1]*(m[1][0]*m[2][2]-m[1][2]*m[2][0])
            +m[0][2]*(m[1][0]*m[2][1]-m[1][1]*m[2][0]))

# ---------- collect typetrees ----------
gos, trans, filters, renderers, lodgroups = {}, {}, {}, {}, {}
for pid, o in objs.items():
    tn = o.type.name
    if tn == "GameObject":
        t = o.read_typetree()
        gos[pid] = {"name": t["m_Name"], "active": t["m_IsActive"],
                    "components": [(c["component"]["m_FileID"], c["component"]["m_PathID"])
                                   for c in t["m_Component"]]}
    elif tn == "Transform":
        trans[pid] = o.read_typetree()
    elif tn == "MeshFilter":
        filters[pid] = o.read_typetree()
    elif tn == "MeshRenderer":
        renderers[pid] = o.read_typetree()
    elif tn == "LODGroup":
        lodgroups[pid] = o.read_typetree()

# map: gameobject path_id -> {"filter":pid,"renderer":pid,"transform":pid}
go_comps = defaultdict(dict)
for pid, t in trans.items():
    go_comps[t["m_GameObject"]["m_PathID"]]["transform"] = pid
for pid, t in filters.items():
    go_comps[t["m_GameObject"]["m_PathID"]]["filter"] = pid
for pid, t in renderers.items():
    go_comps[t["m_GameObject"]["m_PathID"]]["renderer"] = pid
for pid, t in lodgroups.items():
    go_comps[t["m_GameObject"]["m_PathID"]]["lodgroup"] = pid

# ---------- world matrices (iterative, roots first) ----------
world = {}   # transform path_id -> 4x4
roots = [pid for pid, t in trans.items() if t["m_Father"]["m_PathID"] == 0]
stack = [(pid, None) for pid in roots]
order = []
while stack:
    pid, parent = stack.pop()
    t = trans[pid]
    lm = trs_matrix(t)
    if parent is None or parent not in world:
        wm = lm
    else:
        wm = matmul(world[parent], lm)
    world[pid] = wm
    order.append(pid)
    for c in t["m_Children"]:
        if c["m_FileID"] == 0 and c["m_PathID"] in trans:
            stack.append((c["m_PathID"], pid))

# ---------- active check (walk up ancestors) ----------
def go_active_chain(go_pid):
    seen = 0
    # find transform for go, walk fathers
    tp = go_comps.get(go_pid, {}).get("transform")
    while tp is not None and tp in trans and seen < 100:
        tt = trans[tp]
        g = gos.get(tt["m_GameObject"]["m_PathID"], {})
        if not g.get("active", True):
            return False
        f = tt["m_Father"]
        tp = f["m_PathID"] if f["m_FileID"] == 0 and f["m_PathID"] in trans else None
        seen += 1
    return True

# ---------- LOD selection ----------
# For each LODGroup, mark which renderer path_ids are in chosen LOD (LOD0).
lod_keep = {}   # renderer pid -> bool
lod_of_renderer = {}
for gpid, t in lodgroups.items():
    if not t.get("m_Enabled", True):
        continue
    lods = t.get("m_LODs", [])
    if not lods:
        continue
    chosen = lods[0]  # highest detail
    rset = set()
    for r in chosen.get("renderers", []):
        rp = r["renderer"]["m_PathID"]
        rset.add(rp)
    lod_of_renderer[gpid] = rset

# renderers that belong to any LODGroup
in_lod = set()
for s in lod_of_renderer.values():
    in_lod |= s
all_lod_renderers = set()
for t in lodgroups.values():
    for lod in t.get("m_LODs", []):
        for r in lod.get("renderers", []):
            all_lod_renderers.add(r["renderer"]["m_PathID"])

# ---------- build render items ----------
items = []
file_use_mesh = Counter()
file_use_mat = Counter()

for rpid, rt in renderers.items():
    go_pid = rt["m_GameObject"]["m_PathID"]
    go = gos.get(go_pid)
    if not go or not go["active"]:
        continue
    if not rt.get("m_Enabled", True):
        continue
    # LOD filter: if this renderer is in an LODGroup but not in chosen LOD0, skip
    if rpid in all_lod_renderers:
        # find its group
        keep = False
        for gpid, rset in lod_of_renderer.items():
            if rpid in rset:
                keep = True
                break
        # if it appears in a group we didn't choose (only LOD0 kept), skip unless in keep set
        # simpler: skip if it's an LOD renderer and not in any keep set
        if not keep:
            continue
    comps = go_comps.get(go_pid, {})
    fpid = comps.get("filter")
    if fpid is None:
        continue
    ft = filters[fpid]
    mesh_pp = ft["m_Mesh"]
    if mesh_pp["m_PathID"] == 0:
        continue
    tpid = comps.get("transform")
    if tpid is None or tpid not in world:
        continue
    wm = world[tpid]
    if not go_active_chain(go_pid):
        continue
    mats = rt.get("m_Materials", [])
    det = mat_det3(wm)
    items.append({
        "go": go["name"],
        "wm": wm,
        "det": det,
        "mesh": mesh_pp,
        "mats": mats,
        "lm_index": rt.get("m_LightmapIndex", -1),
        "lm_st": rt.get("m_LightmapTilingOffset"),
    })
    if mesh_pp["m_FileID"]:
        file_use_mesh[lvl.externals[mesh_pp["m_FileID"]-1].path.split("/")[-1]] += 1
    else:
        file_use_mesh["<self>"] += 1
    for m in mats:
        if m["m_FileID"]:
            file_use_mat[lvl.externals[m["m_FileID"]-1].path.split("/")[-1]] += 1
        else:
            file_use_mat["<self>"] += 1

print("render items:", len(items))
print("mesh files:", file_use_mesh.most_common())
print("mat files:", file_use_mat.most_common())

# bounds estimate using mesh local AABB? just transform origin points for now
xs=[];ys=[];zs=[]
for it in items[::max(1,len(items)//5000)]:
    p = mat_vec(it["wm"], (0,0,0))
    xs.append(p[0]); ys.append(p[1]); zs.append(p[2])
print("origin bounds x", min(xs), max(xs), "y", min(ys), max(ys), "z", min(zs), max(zs))

with open(r"C:\Not Backed Up C root\Windsurf Projects\Grafton\work\items.pkl","wb") as f:
    pickle.dump(items, f)
print("saved items.pkl")
