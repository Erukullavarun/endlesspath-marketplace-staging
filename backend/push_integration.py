"""Inventory-ready push source integration; hard-disabled in this release.

The complete original implementations are imported to catch dependency drift.
Do NOT call their install, transport or worker here. A future, separately
reviewed release must implement real native consent/auth binding and prove
device delivery before activating these routes.
"""
from fastapi import Depends,Response
import background_push
import native_push_handoff

def install(router, auth):
    # This capability deliberately ignores environment flags. Registration,
    # native grant issuance/exchange and sender remain absent from the app.
    @router.get("/push/config")
    async def push_config(response:Response,user:dict=Depends(auth)):
        response.headers["Cache-Control"]="no-store, private"
        return {"registration_enabled":False,"delivery_enabled":False}
