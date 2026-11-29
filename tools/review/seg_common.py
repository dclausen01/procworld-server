import os, subprocess, sys, tempfile, time, json
from pathlib import Path
REPO = str(Path(__file__).resolve().parents[2]); sys.path.insert(0, REPO + "/tools")
from hub_test import C, wait_listening, cell_key
HUB = REPO + "/hub.py"
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}

def start(port):
    D = Path(tempfile.mkdtemp(prefix="segprobe"))
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(port), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
    p = subprocess.Popen([sys.executable, HUB], env=env, stderr=open(D / "hub.log", "a"), cwd=REPO)
    assert wait_listening(port)
    return p, D

def join(port, name="Anna", pid="anna1234", seg=None, create=False):
    c = C("127.0.0.1", port)
    m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
    if create: m["create"] = CREATE
    if seg is not None: m["seg"] = seg
    c.send(**m)
    w = c.of("welcome")
    return c, w

def place(c, x, z, rid, mid="floor", seg=None):
    pos = [x, 1.0, z]
    m = dict(t="module", op="place", id=mid, pos=pos, rot=0, cell=cell_key("floor", pos, 0), rid=rid)
    if seg is not None: m["seg"] = seg
    c.send(**m)
    return c.of("module", rid=rid)

def save_json(D):
    return json.loads((D / "testwelt" / "save.json").read_text())

def summary(st):
    out = {"0_0": [(p["uid"], tuple(p["pos"])) for p in st["builder"]["pieces"]]}
    for k, v in st.get("hub_segments", {}).items():
        if "builder" in v:
            out[k] = [(p["uid"], tuple(p["pos"])) for p in v["builder"]["pieces"]]
    return out
