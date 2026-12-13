"""POST /api/v1/analyses (FR-01 backend, FR-03 to FR-05, FR-16): validate, parse and store one log file.

The route takes the raw Request instead of a File(...) parameter. FastAPI reads the whole
body before running the route when a File parameter is declared, so the Content-Length check
would come too late. Here the header is checked first, then the form is read.
"""
import logging
from datetime import datetime, timezone
from functools import partial

from fastapi import APIRouter, Depends, Path, Query, Request
from starlette.datastructures import UploadFile  # the class the form parser returns

from backend.app.ai import summaries
from backend.app.auth.dependencies import current_user, require_analyst
from backend.app.errors import ApiError
from backend.app.responses import success_response
from backend.app.services.analysis_service import save_parsed_upload
from backend.app.services import query_service
from backend.app.services.upload_service import UploadLimits, handle_upload
from backend.app.services.upload_validator import check_declared_length

logger = logging.getLogger("cyberguard.upload")
router = APIRouter(prefix="/api/v1", tags=["analyses"])

UPLOAD_REQUEST_BODY = {
    "required": True,
    "content": {
        "multipart/form-data": {
            "schema": {
                "type": "object",
                "required": ["file"],
                "properties": {"file": {"type": "string", "format": "binary"}},
            }
        }
    },
}


async def _read_file_field(request: Request) -> UploadFile:
    """Return the upload from the form field named 'file', or raise a clear 400."""
    form = await request.form()
    file = form.get("file")
    if not isinstance(file, UploadFile):
        raise ApiError(
            400, "VALIDATION_ERROR",
            "The request must include one file in a form field named 'file'.",
        )
    return file


@router.post("/analyses", status_code=201, openapi_extra={"requestBody": UPLOAD_REQUEST_BODY})
async def create_analysis(request: Request, user: dict = Depends(require_analyst)):
    """Analyst only (D-16). The role is checked before the request body is read."""
    settings = request.app.state.settings
    limits = UploadLimits(
        max_bytes=settings.max_upload_bytes,
        max_mb=settings.max_upload_mb,
        upload_dir=settings.upload_dir,
    )
    # The year for syslog lines (which have none) is the year of the upload.
    process = partial(
        save_parsed_upload,
        database_url=settings.database_url,
        upload_year=datetime.now(timezone.utc).year,
        created_by=user["id"],
    )
    try:
        # Early check: reject a clearly oversized request before the body is read.
        check_declared_length(request.headers.get("content-length"),
                              limits.max_bytes, limits.max_mb)
        file = await _read_file_field(request)
        data = await handle_upload(file, limits, process)
    except ApiError as error:
        # Log the reason code only: no filename and no file content.
        logger.warning("Upload rejected (%s)", error.code)
        raise

    # FR-22: Telegram alert for each new Critical incident (sent in the background).
    request.app.state.alerts.notify_critical_incidents(data.get("criticalIncidentIds") or [])
    return success_response(
        data,
        "The analysis was saved with its detection results.",
        status_code=201,
    )


@router.get("/analyses")
def list_analyses(
    request: Request,
    user: dict = Depends(current_user),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
):
    """Previous analyses, newest first, with parsed, skipped, suspicious and incident counts (FR-17)."""
    items, meta = query_service.list_analyses(
        request.app.state.settings.database_url, page=page, limit=limit,
    )
    return success_response(items, "Analyses retrieved.", meta=meta)


@router.get("/analyses/{analysis_id}")
def get_analysis(
    request: Request,
    user: dict = Depends(current_user),
    analysis_id: int = Path(..., ge=1),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
):
    """One analysis summary and a page of its incidents (FR-17)."""
    data = query_service.analysis_detail(
        request.app.state.settings.database_url, analysis_id, page=page, limit=limit,
    )
    return success_response(data, "Analysis retrieved.")


@router.get("/analyses/{analysis_id}/summary")
def get_summary(request: Request, analysis_id: int = Path(..., ge=1),
                user: dict = Depends(current_user)):
    """The latest saved AI summary, or null when none has been requested yet."""
    data = summaries.latest_summary(request.app.state.settings.database_url, analysis_id)
    return success_response({"summary": data}, "AI summary retrieved.")


@router.post("/analyses/{analysis_id}/summary")
def create_summary(request: Request, analysis_id: int = Path(..., ge=1),
                   user: dict = Depends(require_analyst)):
    """Ask Gemini for a short summary of this analysis (FR-19). When AI fails or breaks the output
    rules, a labelled rule-based summary is returned with source "fallback" (FR-21)."""
    data = summaries.summarize_analysis(request.app.state.settings.database_url,
                                        request.app.state.ai_client, analysis_id,
                                        alerts=request.app.state.alerts)
    if data["source"] == "fallback":
        return success_response({"summary": data}, "AI was unavailable; a rule-based summary is shown instead.")
    return success_response({"summary": data}, "AI summary created.")
