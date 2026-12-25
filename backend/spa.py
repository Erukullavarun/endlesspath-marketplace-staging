from pathlib import Path
from starlette.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

class StagingFrontend(StaticFiles):
    async def get_response(self,path,scope):
        try:response=await super().get_response(path,scope)
        except HTTPException as exc:
            if exc.status_code!=404 or path.startswith("api/") or Path(path).suffix:raise
            response=await super().get_response("index.html",scope)
        response.headers["X-Robots-Tag"]="noindex, nofollow"
        return response
