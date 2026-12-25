"""QA-only process: fictional database and delivery sink; never included in Docker image."""
import os,sys,secrets,json
from pathlib import Path
from mongomock_motor import AsyncMongoMockClient
ROOT=Path(__file__).resolve().parents[1]
os.environ.update(MONGO_URL="mongodb://127.0.0.1:27017",DB_NAME="endlesspath_otp_fake",JWT_SECRET_KEY=secrets.token_hex(32),OTP_SIGNING_SECRET=secrets.token_hex(32),OTP_MODE="email",FRONTEND_BUILD_DIR=str(ROOT/"frontend/build"))
os.environ.pop("STAGING_MODE",None)
sys.path.insert(0,str(ROOT/"backend"))
import server,uvicorn
server.db=AsyncMongoMockClient().fictional
async def fake_delivery(channel,recipient,code,challenge):
    if not recipient.endswith("@example.com"):raise RuntimeError("QA delivery must be fictional")
    path=Path(os.environ["QA_OTP_CAPTURE"])
    path.write_text(json.dumps({"code":code,"channel":channel}))
    os.chmod(path,0o600)
server.otp_login.deliver=fake_delivery
uvicorn.run(server.app,host="127.0.0.1",port=8766,log_level="warning")
