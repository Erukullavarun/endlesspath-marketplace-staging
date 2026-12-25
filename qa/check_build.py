import json,os,secrets,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
os.environ.update(MONGO_URL="mongodb://127.0.0.1:27017",DB_NAME="endlesspath_local",JWT_SECRET_KEY=secrets.token_hex(32),FRONTEND_BUILD_DIR=str(ROOT/"frontend/build"))
sys.path.insert(0,str(ROOT/"backend"))
import server
from fastapi.testclient import TestClient
c=TestClient(server.app)
for path in ("/","/customer/dashboard","/services","/admin/bookings"):
    r=c.get(path);assert r.status_code==200 and "noindex" in r.headers["x-robots-tag"]
    print("PASS",path)
main=json.loads((ROOT/"frontend/build/asset-manifest.json").read_text())["files"]["main.js"]
assert c.get(main).status_code==200;print("PASS built JavaScript")
assert c.get("/api/").json()["status"]=="running";print("PASS API route")
assert c.get("/api/unknown-page").status_code==404;print("PASS missing API route")
