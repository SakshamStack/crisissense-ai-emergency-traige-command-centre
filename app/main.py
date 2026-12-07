"""FastAPI application entry point for CrisisSense."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.database import create_incident, init_db, list_incidents, update_incident
from app.schemas import (
    BulkTriageRequest,
    BulkTriageResponse,
    IncidentRecord,
    IncidentUpdateRequest,
    SingleTriageRequest,
)
from app.services.extractor import GeminiConfigurationError, extract_triage

load_dotenv()

logger = logging.getLogger("crisissense")

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite schema on startup."""
    init_db()
    yield


app = FastAPI(
    title="CrisisSense: AI Emergency Triage Command Center",
    version="1.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
async def serve_index() -> FileResponse:
    """Serve the CrisisSense single-page command center."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health_check() -> dict[str, str]:
    """Simple health probe."""
    return {"status": "ok"}


@app.post(
    "/api/triage/single",
    response_model=IncidentRecord,
    status_code=status.HTTP_201_CREATED,
)
async def triage_single(payload: SingleTriageRequest) -> IncidentRecord:
    """Triage one citizen message via Gemini and persist it to SQLite."""
    try:
        masked_message, extraction = extract_triage(payload.message)
    except GeminiConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        logger.exception("Failed to triage single message")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to extract structured triage data from Gemini.",
        ) from exc

    return create_incident(masked_message, extraction)


@app.post(
    "/api/triage/bulk",
    response_model=BulkTriageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def triage_bulk(payload: BulkTriageRequest) -> BulkTriageResponse:
    """Triage newline-separated citizen messages and persist each to SQLite."""
    lines = [line.strip() for line in payload.messages_text.splitlines() if line.strip()]
    created: list[IncidentRecord] = []

    for line in lines:
        try:
            masked_message, extraction = extract_triage(line)
        except GeminiConfigurationError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
        except Exception as exc:
            logger.exception("Failed to triage bulk message line")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to extract structured triage data for one or more messages.",
            ) from exc

        created.append(create_incident(masked_message, extraction))

    return BulkTriageResponse(count=len(created), incidents=created)


@app.get("/api/incidents", response_model=list[IncidentRecord])
async def get_incidents() -> list[IncidentRecord]:
    """Return all incidents sorted by urgency (Critical -> Low), then newest first."""
    return list_incidents()


@app.patch("/api/incidents/{incident_id}", response_model=IncidentRecord)
async def patch_incident(
    incident_id: int,
    payload: IncidentUpdateRequest,
) -> IncidentRecord:
    """Support operator Confirm, Edit, and Reject actions on an incident."""
    updated = update_incident(incident_id, payload)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incident {incident_id} not found.",
        )
    return updated
