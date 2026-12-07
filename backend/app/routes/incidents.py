"""Incident endpoints (FR-10, FR-11, FR-13). No create or delete endpoints (D-02)."""
from typing import Optional

from fastapi import APIRouter, Path, Query, Request
from pydantic import BaseModel

from backend.app.responses import success_response
from backend.app.services import query_service

router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])


class StatusUpdate(BaseModel):
    status: str


@router.get("")
def list_incidents(
    request: Request,
    severity: Optional[str] = None,
    status: Optional[str] = None,
    analysisId: Optional[int] = Query(None, ge=1),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
):
    """Newest first. Filters: severity, status, analysisId. Pages of up to 100."""
    items, meta = query_service.list_incidents(
        request.app.state.settings.database_url,
        severity=severity, status=status, analysis_id=analysisId, page=page, limit=limit,
    )
    return success_response(items, "Incidents retrieved.", meta=meta)


@router.get("/{incident_id}")
def get_incident(
    request: Request,
    incident_id: int = Path(..., ge=1),
    evidencePage: int = Query(1, ge=1),
    evidenceLimit: int = Query(100, ge=1, le=100),
):
    """Incident details, peakCount, evidenceCount and one page of evidence events (100 by default)."""
    data = query_service.incident_detail(
        request.app.state.settings.database_url, incident_id,
        evidence_page=evidencePage, evidence_limit=evidenceLimit,
    )
    return success_response(data, "Incident retrieved.")


@router.patch("/{incident_id}/status")
def update_status(
    request: Request,
    body: StatusUpdate,
    incident_id: int = Path(..., ge=1),
):
    """Change the status to Open, Investigating or Resolved. Sets updatedAt."""
    data = query_service.update_incident_status(
        request.app.state.settings.database_url, incident_id, body.status,
    )
    return success_response(data, "Incident status updated.")
