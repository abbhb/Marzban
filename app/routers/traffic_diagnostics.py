from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

from app.dependencies import MGMA_NO_STORE_HEADERS
from app.models.admin import Admin
from app.services import traffic_archives
from config import TRAFFIC_DIAGNOSTICS_ARCHIVE_DIRS


router = APIRouter(
    prefix="/api/traffic-diagnostics",
    tags=["Traffic diagnostics"],
    dependencies=[Depends(Admin.check_sudo_admin)],
)


@router.get("/archives")
def list_traffic_archives(
    search: str = Query("", max_length=100),
    offset: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
):
    result = traffic_archives.list_archives(TRAFFIC_DIAGNOSTICS_ARCHIVE_DIRS, search.strip(), offset, limit)
    return JSONResponse(result, headers=MGMA_NO_STORE_HEADERS)


@router.get("/archives/{source}/{user_id}/{capture_id}")
def read_traffic_archive(source: int, user_id: str, capture_id: str):
    try:
        stream, size = traffic_archives.archive_snapshot(
            TRAFFIC_DIAGNOSTICS_ARCHIVE_DIRS, source, user_id, capture_id,
        )
    except OSError:
        raise HTTPException(status_code=404, detail="Traffic archive not found") from None
    return StreamingResponse(
        traffic_archives.stream_snapshot(stream, size),
        media_type="application/x-ndjson",
        headers={**MGMA_NO_STORE_HEADERS, "Content-Length": str(size)},
        background=BackgroundTask(stream.close),
    )
