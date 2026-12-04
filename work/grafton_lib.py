"""Shared helpers for extracting Grafton Farmhouse from Phasmophobia Unity files."""
import os
import UnityPy

DATA_DIR = r"C:\XboxGames\Phasmophobia\Content\Phasmophobia_Data"
LEVEL = os.path.join(DATA_DIR, "level10")

_env = None
_files = {}  # basename(lower) -> SerializedFile


def get_env():
    global _env
    if _env is None:
        _env = UnityPy.load(LEVEL)
    return _env


def load_file(name):
    """Load a serialized file (basename like 'sharedassets10.assets') into the env."""
    key = name.lower()
    if key in _files:
        return _files[key]
    path = os.path.join(DATA_DIR, name)
    if not os.path.exists(path):
        return None
    env = get_env()
    # load_file adds to the same environment/container
    env.load_file(path)
    sf = env.files[path]
    _files[key] = sf
    return sf


def extern_name(sf, file_id):
    """Map a PPtr m_FileID to an external file basename (or None for self)."""
    if file_id == 0:
        return None
    idx = file_id - 1
    if idx >= len(sf.externals):
        return None
    p = sf.externals[idx].path
    # strip archive:/assets/ prefixes, take basename
    p = p.split("/")[-1].split("\\")[-1]
    return p


def resolve(pptr, src_sf):
    """Resolve a {m_FileID,m_PathID} dict to an ObjectReader, or None."""
    fid, pid = pptr.get("m_FileID", 0), pptr.get("m_PathID", 0)
    if pid == 0:
        return None
    if fid == 0:
        return src_sf.objects.get(pid)
    name = extern_name(src_sf, fid)
    if not name:
        return None
    key = name.lower()
    if key == "unity default resources" or "unity default" in key:
        return None  # builtin, skip
    sf = _files.get(key)
    if sf is None:
        sf = load_file(name)
        if sf is None:
            return None
    return sf.objects.get(pid)


def ensure_loaded(names):
    for n in names:
        load_file(n)
