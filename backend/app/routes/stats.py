"""Dashboard statistics (FR-12)."""
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request

from backend.app.auth.dependencies import current_user

from backend.app.responses import success_response
from backend.app.services import query_service

router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])


@router.get("/stats")
def dashboard_stats(request: Request, analysisId: Optional[int] = Query(None, ge=1),
                    user: dict = Depends(current_user)):
    """All counts come from SQL. With analysisId, every count is limited to that analysis."""
    data = query_service.dashboard_stats(request.app.state.settings.database_url, analysisId)
    return success_response(data, "Dashboard statistics retrieved.")
