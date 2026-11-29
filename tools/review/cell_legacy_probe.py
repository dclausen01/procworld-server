import json, os, subprocess, sys, tempfile, time
from pathlib import Path as _P; H = str(_P(__file__).resolve().parents[2]); sys.path.insert(0, H + "/tools")
from hub_test import C
D=tempfile.mkdtemp()
ENV=dict(os.environ, PW_BIND="127.0.0.1", PW_DATA=D, WORLD_testwelt="test", PW_PORT="18897", PW_HUB_PORT="18898")
os.makedirs(D+"/testwelt", exist_ok=True)
gen={"size_m":1100.0,"resolution":257,"max_height_m":110.0,"sea_fraction":0.4}
mods=json.load(open(H+"/modules.json"))["modules"]
wall=next(k for k,v in mods.items() if v["place"]=="wall" and not v["vehicle"])
flo=next(k for k,v in mods.items() if v["place"]=="floor" and not v["vehicle"] and v["needs"]!="wall_below")
# Altstand wie nach einem Stufe-1-Upload: Module ohne cell (Savegame.capture schreibt kein cell)
save={"version":2,"seed":7,"gen":gen,"player":{"pos":[0,0,0],"yaw":0,"pitch":0},"hour":9.0,"day":0,"inventory":{},
 "builder":{"pieces":[{"uid":0,"id":flo,"pos":[10.0,3.0,10.0],"rot":0,"by":"Anna#abcd1234"},
                      {"uid":1,"id":wall,"pos":[10.0,3.25,12.0],"rot":0,"by":"Anna#abcd1234"}],"next_uid":2},
 "gathering":{"nodes":0,"regrow":[],"regrow_keys":[]},"poi":{"discovered":[]},"funde":[],"quest":{}}
open(D+"/testwelt/save.json","w").write(json.dumps(save))
hub=subprocess.Popen([sys.executable, H+"/hub.py"], env=ENV, stderr=open(D+"/hub.log","w")); time.sleep(1.2)
try:
    c=C("127.0.0.1",18898); c.send(t="join",name="Ben",welt="testwelt",passwort="test",protocol=1,pid="beef0001"); c.of("welcome")
    c.send(t="module",op="place",id=flo,pos=[10.0,3.0,10.0],rot=0,rid=1); r1=c.of("module")
    c.send(t="module",op="place",id=wall,pos=[10.0,3.25,12.0],rot=2,rid=2); r2=c.of("module")
    print("Boden", flo, "exakt auf Alt-Boden:", "ANGENOMMEN" if r1.get("ok") else "abgelehnt: "+str(r1.get("reason")))
    print("Wand", wall, "rot2 auf Alt-Wand rot0:", "ANGENOMMEN" if r2.get("ok") else "abgelehnt: "+str(r2.get("reason")))
    c.close(); time.sleep(0.5)
finally:
    hub.terminate(); hub.wait(5)
