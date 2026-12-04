"""Stage 3: extract geometry+materials+textures from level10/sharedassets -> grafton.glb"""
import sys, os, pickle, json, io, time
sys.path.insert(0, r"C:\Not Backed Up C root\Windsurf Projects\Grafton\work")
import numpy as np
from grafton_lib import get_env, DATA_DIR, load_file, resolve, extern_name
from UnityPy.helpers.MeshHelper import MeshHandler
from PIL import Image

LEVEL = os.path.join(DATA_DIR, "level10")
OUT_GLB = r"C:\Not Backed Up C root\Windsurf Projects\Grafton\grafton.glb"
MAX_TEX = 1024  # downscale cap

for n in ["sharedassets9.assets","sharedassets2.assets","sharedassets10.assets","sharedassets4.assets",
          "sharedassets8.assets","sharedassets3.assets","sharedassets5.assets","sharedassets1.assets",
          "resources.assets","sharedassets6.assets","sharedassets0.assets"]:
    load_file(n)

env = get_env()
lvl = env.files[LEVEL]
items = pickle.load(open(r"C:\Not Backed Up C root\Windsurf Projects\Grafton\work\items.pkl","rb"))

# ---------- matrix helpers ----------
def matmul(a, b):
    return [[sum(a[i][k]*b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]

S_MIRROR = [[1,0,0,0],[0,1,0,0],[0,0,-1,0],[0,0,0,1]]  # negate Z (Unity LH -> glTF RH)

def final_matrix(wm):
    """world matrix (Unity) -> glTF-space matrix (mirror Z baked in)."""
    return matmul(S_MIRROR, wm)

def normal_matrix(fm):
    """inverse-transpose of upper 3x3 of fm."""
    m = [[fm[i][j] for j in range(3)] for i in range(3)]
    a,b,c = m[0]; d,e,f = m[1]; g,h,i = m[2]
    A = e*i - f*h; B = -(d*i - f*g); C = d*h - e*g
    det = a*A + b*B + c*C
    if abs(det) < 1e-12:
        return [[1,0,0],[0,1,0],[0,0,1]]
    inv = [
        [A/det, -(b*i - c*h)/det, (b*f - c*e)/det],
        [B/det,  (a*i - c*g)/det, -(a*f - c*d)/det],
        [C/det, -(a*h - b*g)/det, (a*e - b*d)/det],
    ]
    # inverse-transpose = transpose of inverse of original... we computed inv of m;
    # normal matrix = transpose(inv(m))? No: N = inverse(transpose(m)) = transpose(inverse(m)).
    # inv above IS inverse(m); transpose it:
    return [[inv[j][i] for j in range(3)] for i in range(3)]

# ---------- caches ----------
mesh_cache = {}   # (file_key, path_id) -> dict(verts,normals,uv0,submesh_slices)
mat_cache = {}    # (file_key, path_id) -> material dict
tex_cache = {}    # (file_key, path_id) -> image bytes key

# ---------- material parsing ----------
def parse_material(mo):
    """mo: ObjectReader Material -> dict of glTF-ish props."""
    key = None
    t = mo.read_typetree()
    props = t.get("m_SavedProperties", {})
    texenvs = dict(props.get("m_TexEnvs", []))
    floats = dict(props.get("m_Floats", []))
    colors = dict(props.get("m_Colors", []))

    def tex_ref(name):
        e = texenvs.get(name)
        if not e: return None
        tp = e.get("m_Texture", {})
        if tp.get("m_PathID", 0) == 0: return None
        return tp

    base_tex = None
    for cand in ("_BaseMap", "_Base_Map", "_MainTex", "_Main_Map", "_BaseColorMap", "_BaseColor_Map", "_Albedo", "_Diffuse", "_Diffuse_Map"):
        r = tex_ref(cand)
        if r:
            base_tex = r
            break

    # base color factor
    bc = None
    for cn in ("_BaseColor", "_Base_Color", "_Color", "_BaseColorTint", "_Base_Color_Tint"):
        if cn in colors:
            c = colors[cn]
            bc = (c.get("r",1.0), c.get("g",1.0), c.get("b",1.0), c.get("a",1.0))
            break
    if bc is None:
        bc = (1,1,1,1)

    # alpha mode
    keywords = set(t.get("m_ValidKeywords", [])) | set(t.get("m_InvalidKeywords", []))
    rendertype = ""
    for k, v in t.get("stringTagMap", []):
        if k == "RenderType": rendertype = v
    alpha_cutoff = floats.get("_Cutoff", floats.get("_AlphaClip", 0.5))
    if "_ALPHATEST_ON" in keywords or "TransparentCutout" in rendertype or floats.get("_AlphaClip",0)>0.5:
        alpha_mode, cutoff = "MASK", float(alpha_cutoff if alpha_cutoff else 0.5)
    elif "Transparent" in rendertype and "Cutout" not in rendertype:
        alpha_mode, cutoff = "BLEND", None
    else:
        alpha_mode, cutoff = "OPAQUE", None

    # metallic/roughness (URP: _Metallic, _Smoothness)
    metal = floats.get("_Metallic", floats.get("_MetallicGlossMap", 0.0))
    smooth = floats.get("_Smoothness", floats.get("_Glossiness", 0.5))
    # Phasmophobia often packs metallic in R and smoothness in A of a map; ignore maps for now
    rough = max(0.0, min(1.0, 1.0 - smooth))
    metal = max(0.0, min(1.0, metal))

    # emissive
    emis_tex = None
    for cand in ("_EmissionMap", "_Emission_Map", "_Emission"):
        r = tex_ref(cand)
        if r:
            emis_tex = r
            break
    emis_col = colors.get("_EmissionColor") or colors.get("_Emission_Color")
    emis_factor = None
    if emis_col:
        emis_factor = [emis_col.get("r",0), emis_col.get("g",0), emis_col.get("b",0)]
    elif emis_tex:
        emis_factor = [1,1,1]

    dsg = bool(t.get("m_DoubleSidedGI", False))
    return {
        "name": t.get("m_Name","mat"),
        "base_tex": base_tex,
        "base_color": bc,
        "alpha_mode": alpha_mode,
        "alpha_cutoff": cutoff,
        "metallic": metal,
        "roughness": rough,
        "emis_tex": emis_tex,
        "emis_factor": emis_factor,
        "double_sided": dsg,
    }

# ---------- texture -> bytes ----------
def texture_bytes(tmo):
    """tmo: ObjectReader Texture2D -> (bytes, mime) or None."""
    try:
        img = tmo.read().image
    except Exception as e:
        return None
    if img is None: return None
    if img.mode not in ("RGB","RGBA","L","LA","P"):
        try: img = img.convert("RGBA")
        except Exception: return None
    # downscale
    w,h = img.size
    if max(w,h) > MAX_TEX:
        s = MAX_TEX/max(w,h)
        img = img.resize((max(1,int(w*s)), max(1,int(h*s))), Image.LANCZOS)
    has_alpha = img.mode in ("RGBA","LA") or (img.mode=="P" and "transparency" in img.info)
    if has_alpha:
        if img.mode != "RGBA": img = img.convert("RGBA")
        a = img.getchannel("A")
        if a.getextrema()[0] >= 255:
            has_alpha = False
    buf = io.BytesIO()
    if has_alpha:
        img.save(buf, "PNG", optimize=True)
        return buf.getvalue(), "image/png"
    if img.mode != "RGB": img = img.convert("RGB")
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue(), "image/jpeg"

# ---------- mesh processing ----------
def get_mesh(pptr, src_sf):
    mo = resolve(pptr, src_sf)
    if mo is None or mo.type.name != "Mesh":
        return None
    fkey = (os.path.basename(mo.assets_file.name).lower(), mo.path_id)
    if fkey in mesh_cache:
        return mesh_cache[fkey]
    try:
        mesh = mo.read()
        mh = MeshHandler(mesh)
        mh.process()
        verts = np.array(mh.m_Vertices, dtype=np.float32) if mh.m_Vertices else None
        if verts is None or len(verts)==0:
            mesh_cache[fkey] = None; return None
        norms = None
        if mh.m_Normals:
            arr = np.array([n[:3] for n in mh.m_Normals], dtype=np.float32)
            norms = arr
        uv0 = None
        if mh.m_UV0:
            a = np.array(mh.m_UV0, dtype=np.float32)
            if a.ndim == 2 and a.shape[1] >= 2:
                uv0 = a[:, :2].copy()
            elif a.ndim == 2 and a.shape[1] == 1:
                uv0 = np.concatenate([a, np.zeros((len(a),1),np.float32)], axis=1)
        idx = np.array(mh.m_IndexBuffer, dtype=np.int64) if mh.m_IndexBuffer else None
        # submesh slices
        subs = []
        for sm in mesh.m_SubMeshes:
            subs.append((int(sm.firstVertex), int(sm.indexCount)))
        out = {"verts": verts, "normals": norms, "uv0": uv0, "idx": idx, "subs": subs,
               "name": getattr(mesh, "m_Name", "?")}
    except Exception as e:
        print("  mesh fail", fkey, e)
        out = None
    mesh_cache[fkey] = out
    return out

def get_material(pptr, src_sf):
    mo = resolve(pptr, src_sf)
    if mo is None or mo.type.name != "Material":
        return None
    fkey = (os.path.basename(mo.assets_file.name).lower(), mo.path_id)
    if fkey in mat_cache:
        return mat_cache[fkey]
    try:
        md = parse_material(mo)
        md["key"] = fkey
        # stash the texture pptr + its source file for later resolution
        md["_base_tex_obj"] = None
        md["_emis_tex_obj"] = None
        mat_cache[fkey] = md
        return md
    except Exception as e:
        print("  mat fail", fkey, e)
        mat_cache[fkey] = None
        return None

# ---------- accumulate primitives per material ----------
# group key -> dict of arrays
groups = {}
stats = {"items":0,"skipped_no_mesh":0,"skipped_no_mat":0,"tris":0,"verts":0}
missing_tex_files = set()

def mat_key_for(pptr, src_sf):
    md = get_material(pptr, src_sf)
    if md is None: return None
    return md["key"]

t0=time.time()
for ii, it in enumerate(items):
    if ii % 500 == 0:
        print(f"item {ii}/{len(items)} ({time.time()-t0:.0f}s)", flush=True)
    stats["items"] += 1
    mesh = get_mesh(it["mesh"], lvl)
    if mesh is None:
        stats["skipped_no_mesh"] += 1; continue
    fm = final_matrix(it["wm"])
    # transform verts: v' = F * v  (F row-major, column vec)
    F3 = np.array([[fm[i][j] for j in range(3)] for i in range(3)], dtype=np.float32)
    Ft = np.array([fm[0][3], fm[1][3], fm[2][3]], dtype=np.float32)
    verts_w = mesh["verts"] @ F3.T + Ft
    if mesh["normals"] is not None:
        nm = normal_matrix(fm)
        NM = np.array(nm, dtype=np.float32)
        norms_w = mesh["normals"] @ NM.T
        ln = np.linalg.norm(norms_w, axis=1, keepdims=True)
        ln[ln==0] = 1
        norms_w = norms_w / ln
    else:
        norms_w = None
    if mesh["uv0"] is not None:
        uv = mesh["uv0"].copy()
        uv[:,1] = 1.0 - uv[:,1]   # Unity bottom-left -> glTF top-left
    else:
        uv = None
    idx = mesh["idx"]
    nsub = len(mesh["subs"])
    mats = it["mats"]
    for si,(fv,ic) in enumerate(mesh["subs"]):
        if ic <= 0 or idx is None: continue
        # material for this submesh
        mp = mats[min(si, len(mats)-1)] if mats else None
        if mp is None or mp.get("m_PathID",0)==0:
            stats["skipped_no_mat"] += 1; continue
        mk = mat_key_for(mp, lvl)
        if mk is None:
            stats["skipped_no_mat"] += 1; continue
        g = groups.get(mk)
        if g is None:
            md = mat_cache[mk]
            g = {"pos":[], "nrm":[], "uv":[], "idx":[], "base_off":0, "mat":md}
            groups[mk] = g
        sub_idx = idx[fv:fv+ic]
        if len(sub_idx) % 3 != 0:
            continue
        # compact: keep only vertices referenced by this submesh
        uniq, inv = np.unique(sub_idx, return_inverse=True)
        sv = verts_w[uniq]
        sn = norms_w[uniq] if norms_w is not None else None
        suv = uv[uniq] if uv is not None else None
        # winding fix: ensure geometric normal agrees with shading normals
        if sn is not None:
            tri = inv.reshape(-1,3).copy()
            a = sv[tri[:,0]]; b = sv[tri[:,1]]; c = sv[tri[:,2]]
            gn = np.cross(b-a, c-a)
            snrm = sn[tri].mean(axis=1)
            flip = (gn*snrm).sum(axis=1) < 0
            if flip.any():
                tt = tri[flip]
                tt[:,[1,2]] = tt[:,[2,1]]
                tri[flip] = tt
            new_idx = tri.reshape(-1).astype(np.uint32)
        else:
            new_idx = inv.astype(np.uint32)
        base = g["base_off"]
        g["pos"].append(sv.astype(np.float32))
        if sn is not None:
            g["nrm"].append(sn.astype(np.float32))
        else:
            g["nrm"].append(np.tile(np.array([0,1,0],dtype=np.float32),(len(sv),1)))
        if suv is not None:
            g["uv"].append(suv.astype(np.float32))
        else:
            g["uv"].append(np.zeros((len(sv),2),dtype=np.float32))
        g["idx"].append(new_idx + base)
        g["base_off"] += len(sv)
        stats["tris"] += ic//3
        stats["verts"] += len(sv)

print("done collecting", stats, "groups:", len(groups), f"{time.time()-t0:.0f}s")

# ---------- resolve material textures ----------
print("resolving material textures...")
tex_images = {}   # image_key -> (bytes,mime)
mat_entries = []  # per group
img_list = []

def image_key_for(texpptr, src_sf_for_mat):
    """texpptr is relative to the MATERIAL's file, not level10!"""
    pass

# We must resolve texture pptrs relative to the material's own SerializedFile.
# mat_cache stores fkey=(basename,path_id); find that SerializedFile.
file_by_base = {k: v for k, v in __import__('grafton_lib')._files.items()}
lvl_key = os.path.basename(LEVEL).lower()

def sf_for_key(fkey):
    base, pid = fkey
    if base == lvl_key or base == "level10":
        return lvl
    return file_by_base.get(base)

for mk, g in groups.items():
    md = g["mat"]
    sf = sf_for_key(md["key"])
    entry = {"name": md["name"], "alphaMode": md["alpha_mode"],
             "doubleSided": md["double_sided"]}
    if md["alpha_cutoff"] is not None:
        entry["alphaCutoff"] = md["alpha_cutoff"]
    pbr = {}
    pbr["baseColorFactor"] = list(md["base_color"])
    pbr["metallicFactor"] = md["metallic"]
    pbr["roughnessFactor"] = md["roughness"]
    # base texture
    bt = md.get("base_tex_raw")
    # we stored pptr dict in md? we stored 'base_tex' as pptr dict earlier
    btex = md.get("base_tex")
    if btex and sf is not None:
        to = resolve(btex, sf)
        if to is not None and to.type.name == "Texture2D":
            ikey = (os.path.basename(to.assets_file.name).lower(), to.path_id)
            if ikey not in tex_images:
                tb = texture_bytes(to)
                if tb:
                    tex_images[ikey] = tb
                    img_list.append({"_key": ikey, "data": tb[0], "mime": tb[1]})
            if ikey in tex_images:
                img_idx = next(i for i,e in enumerate(img_list) if e["_key"]==ikey)
                pbr["baseColorTexture"] = {"index": img_idx}
    if md.get("emis_tex") and sf is not None:
        to = resolve(md["emis_tex"], sf)
        if to is not None and to.type.name == "Texture2D":
            ikey = (os.path.basename(to.assets_file.name).lower(), to.path_id)
            if ikey not in tex_images:
                tb = texture_bytes(to)
                if tb:
                    tex_images[ikey] = tb
                    img_list.append({"_key": ikey, "data": tb[0], "mime": tb[1]})
            if ikey in tex_images:
                img_idx = next(i for i,e in enumerate(img_list) if e["_key"]==ikey)
                pbr["emissiveTexture"] = {"index": img_idx}
                if md.get("emis_factor"):
                    pbr["emissiveFactor"] = md["emis_factor"]
    entry["pbrMetallicRoughness"] = pbr
    mat_entries.append(entry)
    g["mat_index"] = len(mat_entries)-1

print("images:", len(img_list))

# ---------- build GLB ----------
print("building GLB...")
binbuf = bytearray()
bufferViews = []
accessors = []

def add_view(data: bytes, target=None):
    # pad to 4
    while len(binbuf) % 4: binbuf.append(0)
    off = len(binbuf)
    binbuf.extend(data)
    bv = {"buffer":0, "byteOffset":off, "byteLength":len(data)}
    if target: bv["target"]=target
    bufferViews.append(bv)
    return len(bufferViews)-1

def add_accessor(view, ctype, count, atype, minv=None, maxv=None):
    acc = {"bufferView":view, "componentType":ctype, "count":count, "type":atype}
    if minv is not None: acc["min"]=minv; acc["max"]=maxv
    accessors.append(acc)
    return len(accessors)-1

primitives = []
for mk, g in groups.items():
    pos = np.concatenate(g["pos"], axis=0)
    nrm = np.concatenate(g["nrm"], axis=0)
    uv  = np.concatenate(g["uv"], axis=0)
    idx = np.concatenate(g["idx"], axis=0)
    nv = len(pos)
    vpos = add_view(pos.tobytes(), 34962)
    vnrm = add_view(nrm.tobytes(), 34962)
    vuv  = add_view(uv.tobytes(), 34962)
    vidx = add_view(idx.tobytes(), 34963)
    pmin = pos.min(axis=0).tolist(); pmax = pos.max(axis=0).tolist()
    a_pos = add_accessor(vpos, 5126, nv, "VEC3", pmin, pmax)
    a_nrm = add_accessor(vnrm, 5126, nv, "VEC3")
    a_uv  = add_accessor(vuv,  5126, nv, "VEC2")
    a_idx = add_accessor(vidx, 5125, len(idx), "SCALAR")
    primitives.append({
        "attributes": {"POSITION":a_pos, "NORMAL":a_nrm, "TEXCOORD_0":a_uv},
        "indices": a_idx,
        "material": g["mat_index"],
    })
    print("  prim", mk, "verts", nv, "tris", len(idx)//3)

# pad bin to 4
while len(binbuf)%4: binbuf.append(0)
# images -> bufferViews appended AFTER geometry? bufferViews order doesn't matter; but we already
# wrote geometry views. Append image views now.
images_json = []
textures_json = []
samplers_json = [{"wrapS":10497,"wrapT":10497}]
# We referenced image indices earlier as img_list position; keep mapping.
for i, e in enumerate(img_list):
    while len(binbuf)%4: binbuf.append(0)
    off=len(binbuf); binbuf.extend(e["data"])
    bv={"buffer":0,"byteOffset":off,"byteLength":len(e["data"])}
    bufferViews.append(bv)
    images_json.append({"bufferView":len(bufferViews)-1,"mimeType":e["mime"],"name":e["_key"][1]})
    textures_json.append({"sampler":0,"source":i})

# fix material texture indices: they referenced img_list index == source index. Already consistent.

gltf = {
    "asset": {"version":"2.0","generator":"grafton-extractor"},
    "scene":0,
    "scenes":[{"nodes":[0]}],
    "nodes":[{"mesh":0,"name":"Grafton Farmhouse"}],
    "meshes":[{"name":"grafton","primitives":primitives}],
    "materials": mat_entries,
    "textures": textures_json,
    "images": images_json,
    "samplers": samplers_json,
    "accessors": accessors,
    "bufferViews": bufferViews,
    "buffers": [{"byteLength": len(binbuf)}],
}
# remove internal keys from materials
for m in mat_entries:
    m.pop("_tex_src", None)

gltf_json = json.dumps(gltf, separators=(",",":")).encode()
while len(gltf_json)%4: gltf_json += b" "

total = 12 + 8 + len(gltf_json) + 8 + len(binbuf)
header = struct_pack = None
import struct
with open(OUT_GLB,"wb") as f:
    f.write(struct.pack("<III", 0x46546C67, 2, total))
    f.write(struct.pack("<II", len(gltf_json), 0x4E4F534A))
    f.write(gltf_json)
    f.write(struct.pack("<II", len(binbuf), 0x004E4942))
    f.write(binbuf)

print("WROTE", OUT_GLB, f"{os.path.getsize(OUT_GLB)/1e6:.1f} MB")
