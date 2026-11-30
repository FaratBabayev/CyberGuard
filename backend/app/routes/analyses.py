"""POST /api/v1/analyses (FR-01 backend, FR-03 to FR-05, FR-16): validate one uploaded log file.

The route takes the raw Request instead of a File(...) parameter. FastAPI reads the whole
body before running the route when a File parameter is declared, so the Content-Length check
would come too late. Here the header is checked first, then the form is read.
"""
import logging

from fastapi import APIRouter, Request
from starlette.datastructures import UploadFile  # the class the form parser returns

from backend.app.errors import ApiError
from backend.app.responses import success_response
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


def _validated_summary(temp_path, original_name: str, size_bytes: int) -> dict:
    """The data for a 202: the file is valid but not parsed yet (parsing arrives in Phase 4)."""
    return {
        "originalFilename": original_name,
        "sizeBytes": size_bytes,
    }


@router.post("/analyses", status_code=202, openapi_extra={"requestBody": UPLOAD_REQUEST_BODY})
async def create_analysis(request: Request):
    settings = request.app.state.settings
    limits = UploadLimits(
        max_bytes=settings.max_upload_bytes,
        max_mb=settings.max_upload_mb,
        upload_dir=settings.upload_dir,
    )
    try:
        # Early check: reject a clearly oversized request before the body is read.
        check_declared_length(request.headers.get("content-length"),
                              limits.max_bytes, limits.max_mb)
        file = await _read_file_field(request)
        data = await handle_upload(file, limits, _validated_summary)
    except ApiError as error:
        # Log the reason code only: no filename and no file content.
        logger.warning("Upload rejected (%s)", error.code)
        raise

    return success_response(
        data,
        "The file passed validation. Parsing is not available yet; it will be added in a later phase.",
        status_code=202,
    )
