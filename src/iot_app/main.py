import json
import os
from datetime import datetime, timezone
from enum import Enum
from http import HTTPStatus
from typing import Any, Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request as UrlRequest, urlopen

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

# Đọc biến môi trường với giá trị mặc định
SERVICE_NAME = os.getenv("SERVICE_NAME", "b5-analytics")
SERVICE_VERSION = os.getenv("SERVICE_VERSION", "1.0.0")
AUTH_TOKEN = os.getenv("AUTH_TOKEN", "local-dev-token")

B1_BASE_URL = os.getenv("B1_BASE_URL", "http://192.168.61.41:8000")
B1_EVENT_TYPE = os.getenv("B1_EVENT_TYPE", "sensor.reading.processed")

UPSTREAM_AUTH_TOKEN = os.getenv("UPSTREAM_AUTH_TOKEN", AUTH_TOKEN)

B3_BASE_URL = os.getenv("B3_BASE_URL", "http://192.168.61.15:8000")
B3_ACCESS_LOGS_PATH = os.getenv("B3_ACCESS_LOGS_PATH", "/access/logs/recent")
B3_AUTH_TOKEN = os.getenv("B3_AUTH_TOKEN", UPSTREAM_AUTH_TOKEN)

B7_BASE_URL = os.getenv("B7_BASE_URL", "http://192.168.61.75:8000")
B7_NOTIFICATION_LOGS_PATH = os.getenv("B7_NOTIFICATION_LOGS_PATH", "/internal/notifications/logs")
B7_AUTH_TOKEN = os.getenv("B7_AUTH_TOKEN", UPSTREAM_AUTH_TOKEN)

app = FastAPI(
    title="FIT4110 Lab 05 - IoT Ingestion Service",
    version=SERVICE_VERSION,
    description=(
        "IoT Ingestion API chạy trong ngữ cảnh Docker Compose cho Lab 05. "
        "Luồng logic được kế thừa từ Lab 04 và tiếp tục được dùng để kiểm thử end‑to‑end."
    ),
)


class SensorMetric(str, Enum):
    temperature = "temperature"
    humidity = "humidity"
    motion = "motion"
    smoke = "smoke"


class SensorUnit(str, Enum):
    celsius = "celsius"
    percent = "percent"
    boolean = "boolean"
    ppm = "ppm"


class ProblemDetails(BaseModel):
    type: str = "about:blank"
    title: str
    status: int = Field(..., ge=400, le=599)
    detail: str
    instance: Optional[str] = None


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str


class SensorReadingCreate(BaseModel):
    device_id: str = Field(..., min_length=3, examples=["ESP32-LAB-A01"])
    metric: SensorMetric = Field(..., examples=["temperature"])
    value: float = Field(
        ...,
        ge=-40,
        le=80,
        description="Boundary range used in Lab 03 và Lab 04: -40 đến 80.",
        examples=[31.5],
    )
    unit: Optional[SensorUnit] = Field(default=None, examples=["celsius"])
    timestamp: str = Field(..., examples=["2026-05-13T08:30:00+07:00"])


class SensorReading(BaseModel):
    reading_id: str
    device_id: str
    metric: SensorMetric
    value: float
    unit: Optional[SensorUnit] = None
    timestamp: str
    created_at: str


class SensorReadingCreated(BaseModel):
    reading_id: str
    device_id: str
    metric: SensorMetric
    accepted: bool
    created_at: str

class AnalyticsEventRequest(BaseModel):
    event_id: str = Field(..., min_length=1, examples=["evt-b4-001"])
    event_type: str = Field(..., min_length=1, examples=["vision.analysis.completed"])
    source_service: str = Field(..., min_length=1, examples=["B4"])
    occurred_at: str = Field(..., examples=["2026-06-17T03:00:00Z"])
    payload: Dict[str, object] = Field(default_factory=dict)


class AnalyticsEventAcceptedResponse(BaseModel):
    event_id: str
    status: str
    message: str

READINGS: List[Dict] = []
ANALYTICS_EVENTS: List[Dict] = []

def build_problem(
    *,
    status_code: int,
    title: str,
    detail: str,
    instance: Optional[str] = None,
    problem_type: str = "about:blank",
) -> Dict:
    problem = {
        "type": problem_type,
        "title": title,
        "status": status_code,
        "detail": detail,
    }
    if instance:
        problem["instance"] = instance
    return problem


@app.exception_handler(HTTPException)
async def http_exception_handler(
    request: Request,
    exc: HTTPException
) -> JSONResponse:

    # Nếu detail đã là Problem Details thì dùng luôn
    if isinstance(exc.detail, dict):
        problem = exc.detail
    else:
        problem = build_problem(
            status_code=exc.status_code,
            title=HTTPStatus(exc.status_code).phrase,
            detail=str(exc.detail),
            instance=str(request.url.path),
        )

    problem.setdefault("status", exc.status_code)
    problem.setdefault(
        "title",
        HTTPStatus(exc.status_code).phrase
    )
    problem.setdefault("type", "about:blank")
    problem.setdefault("detail", "Request failed")
    problem.setdefault("instance", str(request.url.path))

    return JSONResponse(
        status_code=exc.status_code,
        content=problem,
        media_type="application/problem+json",
        headers=getattr(exc, "headers", None),
    )

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    first_error = exc.errors()[0] if exc.errors() else {}
    location = ".".join(str(item) for item in first_error.get("loc", []))
    message = first_error.get("msg", "Request validation error")
    detail = f"{location}: {message}" if location else message

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=build_problem(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            title="Validation error",
            detail=detail,
            instance=str(request.url.path),
            problem_type="https://smart-campus.local/problems/validation-error",
        ),
        media_type="application/problem+json",
    )


def verify_bearer_token(authorization: Optional[str] = Header(default=None)) -> None:
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=build_problem(
                status_code=status.HTTP_401_UNAUTHORIZED,
                title="Unauthorized",
                detail="Missing Authorization header",
                problem_type="https://smart-campus.local/problems/unauthorized",
            ),
        )

    expected = f"Bearer {AUTH_TOKEN}"
    if authorization != expected:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=build_problem(
                status_code=status.HTTP_401_UNAUTHORIZED,
                title="Unauthorized",
                detail="Invalid bearer token",
                problem_type="https://smart-campus.local/problems/unauthorized",
            ),
        )


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def next_reading_id() -> str:
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"R-{today}-{len(READINGS) + 1:04d}"


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        service=SERVICE_NAME,
        version=SERVICE_VERSION,
    )

@app.post(
    "/analytics/events",
    response_model=AnalyticsEventAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        202: {"model": AnalyticsEventAcceptedResponse},
        400: {"model": ProblemDetails},
        409: {"model": ProblemDetails},
        422: {"model": ProblemDetails},
    },
)
def receive_analytics_event(payload: AnalyticsEventRequest) -> AnalyticsEventAcceptedResponse:
    for item in ANALYTICS_EVENTS:
        if item.get("event_id") == payload.event_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=build_problem(
                    status_code=status.HTTP_409_CONFLICT,
                    title="Duplicate event",
                    detail="event_id has already been processed",
                    instance="/analytics/events",
                    problem_type="https://smart-campus.local/problems/duplicate-event",
                ),
            )

    ANALYTICS_EVENTS.append(payload.model_dump())

    return AnalyticsEventAcceptedResponse(
        event_id=payload.event_id,
        status="accepted",
        message="Analytics event received",
    )


@app.get("/analytics/events")
def list_analytics_events(
    event_type: Optional[str] = Query(default=None),
    source_service: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> Dict[str, Any]:
    items = ANALYTICS_EVENTS

    if event_type:
        items = [item for item in items if item.get("event_type") == event_type]

    if source_service:
        items = [item for item in items if item.get("source_service") == source_service]

    result = items[-limit:]

    return {
        "items": result,
        "count": len(result),
    }


def extract_items(data: Any) -> List[Dict[str, Any]]:
    if isinstance(data, list):
        return data

    if isinstance(data, dict):
        for key in ["items", "data", "events", "logs", "results"]:
            value = data.get(key)
            if isinstance(value, list):
                return value

    return []


def save_normalized_event(event: Dict[str, Any]) -> None:
    event_id = event.get("event_id")

    if not event_id:
        return

    for item in ANALYTICS_EVENTS:
        if item.get("event_id") == event_id:
            return

    ANALYTICS_EVENTS.append(event)


def http_get_json(url: str, token: Optional[str] = None, instance: str = "/integrations") -> Any:
    headers = {
        "Accept": "application/json",
    }

    if token:
        headers["Authorization"] = f"Bearer {token}"

    request = UrlRequest(
        url,
        headers=headers,
        method="GET",
    )

    try:
        with urlopen(request, timeout=10) as response:
            body = response.read().decode("utf-8")
            if not body:
                return {}
            return json.loads(body)

    except HTTPError as exc:
        raise HTTPException(
            status_code=exc.code,
            detail=build_problem(
                status_code=exc.code,
                title="Upstream service error",
                detail=f"Upstream returned HTTP {exc.code}",
                instance=instance,
                problem_type="https://smart-campus.local/problems/upstream-error",
            ),
        )

    except URLError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=build_problem(
                status_code=status.HTTP_502_BAD_GATEWAY,
                title="Upstream unavailable",
                detail=f"Cannot connect to upstream: {exc.reason}",
                instance=instance,
                problem_type="https://smart-campus.local/problems/upstream-unavailable",
            ),
        )


@app.get("/integrations/b1/events")
def pull_b1_events(
    limit: int = Query(default=10, ge=1, le=100),
) -> Dict[str, Any]:
    params = {
        "eventType": B1_EVENT_TYPE,
        "limit": limit,
    }

    url = f"{B1_BASE_URL.rstrip('/')}/events?{urlencode(params)}"
    data = http_get_json(
        url=url,
        token=UPSTREAM_AUTH_TOKEN,
        instance="/integrations/b1/events",
    )

    items = extract_items(data)
    normalized_items = []

    for item in items:
        payload = item.get("payload") or item.get("data") or item

        event_id = (
            item.get("event_id")
            or item.get("eventId")
            or payload.get("event_id")
            or payload.get("eventId")
            or item.get("id")
        )

        occurred_at = (
            item.get("occurred_at")
            or item.get("occurredAt")
            or payload.get("timestamp")
            or payload.get("created_at")
            or payload.get("createdAt")
        )

        event = {
            "event_id": event_id,
            "event_type": item.get("event_type") or item.get("eventType") or B1_EVENT_TYPE,
            "source_service": item.get("source_service") or item.get("sourceService") or "team-iot",
            "occurred_at": occurred_at,
            "payload": payload,
        }

        if event["event_id"]:
            save_normalized_event(event)
            normalized_items.append(event)

    return {
        "source_service": "B1",
        "event_type": B1_EVENT_TYPE,
        "pulled_count": len(normalized_items),
        "items": normalized_items,
    }


@app.get("/integrations/b3/access-logs")
def pull_b3_access_logs(
    limit: int = Query(default=10, ge=1, le=100),
) -> Dict[str, Any]:
    params = {
        "limit": limit,
    }

    url = f"{B3_BASE_URL.rstrip('/')}{B3_ACCESS_LOGS_PATH}?{urlencode(params)}"
    data = http_get_json(
        url=url,
        token=B3_AUTH_TOKEN,
        instance="/integrations/b3/access-logs",
    )

    items = extract_items(data)
    normalized_items = []

    for item in items:
        log_id = item.get("logId") or item.get("log_id") or item.get("id")
        timestamp = item.get("timestamp") or item.get("occurred_at") or item.get("created_at")

        event = {
            "event_id": log_id,
            "event_type": "access.log.created",
            "source_service": "B3",
            "occurred_at": timestamp,
            "payload": {
                "log_id": log_id,
                "card_id": item.get("cardId") or item.get("card_id"),
                "gate_id": item.get("gateId") or item.get("gate_id"),
                "direction": item.get("direction"),
                "status": item.get("status"),
                "operator_note": item.get("operatorNote") or item.get("operator_note"),
            },
        }

        if event["event_id"]:
            save_normalized_event(event)
            normalized_items.append(event)

    return {
        "source_service": "B3",
        "event_type": "access.log.created",
        "pulled_count": len(normalized_items),
        "items": normalized_items,
    }


@app.get("/integrations/b7/notification-logs")
def pull_b7_notification_logs(
    limit: int = Query(default=20, ge=1, le=100),
) -> Dict[str, Any]:
    params = {
        "limit": limit,
    }

    url = f"{B7_BASE_URL.rstrip('/')}{B7_NOTIFICATION_LOGS_PATH}?{urlencode(params)}"
    data = http_get_json(
        url=url,
        token=B7_AUTH_TOKEN,
        instance="/integrations/b7/notification-logs",
    )

    items = extract_items(data)
    normalized_items = []

    for item in items:
        alert_id = item.get("alert_id") or item.get("alertId") or item.get("id")
        status_value = item.get("status", "created")
        created_at = item.get("created_at") or item.get("createdAt") or item.get("timestamp")

        if status_value == "delivered":
            event_type = "notification.delivered"
        elif status_value == "failed":
            event_type = "notification.failed"
        elif status_value == "duplicate":
            event_type = "notification.duplicate"
        else:
            event_type = "notification.log.created"

        event = {
            "event_id": f"b7-{alert_id}-{status_value}-{created_at}",
            "event_type": event_type,
            "source_service": "B7",
            "occurred_at": created_at,
            "payload": item,
        }

        if event["event_id"]:
            save_normalized_event(event)
            normalized_items.append(event)

    return {
        "source_service": "B7",
        "event_type": "notification.log.created",
        "pulled_count": len(normalized_items),
        "items": normalized_items,
    }

@app.post(
    "/readings",
    response_model=SensorReadingCreated,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_bearer_token)],
    responses={
        401: {"model": ProblemDetails},
        422: {"model": ProblemDetails},
        429: {"model": ProblemDetails},
    },
)
def create_reading(payload: SensorReadingCreate, response: Response) -> SensorReadingCreated:
    # Ví dụ logic cảnh báo: nếu nhiệt độ >= 70 thì thêm header cảnh báo
    if payload.metric == SensorMetric.temperature and payload.value >= 70:
        response.headers["X-Warning"] = "high-temperature"

    reading_id = next_reading_id()
    created_at = now_iso()

    item = {
        "reading_id": reading_id,
        "device_id": payload.device_id,
        "metric": payload.metric.value,
        "value": payload.value,
        "unit": payload.unit.value if payload.unit else None,
        "timestamp": payload.timestamp,
        "created_at": created_at,
    }
    READINGS.append(item)

    return SensorReadingCreated(
        reading_id=reading_id,
        device_id=payload.device_id,
        metric=payload.metric,
        accepted=True,
        created_at=created_at,
    )


@app.get("/readings/latest", dependencies=[Depends(verify_bearer_token)])
def latest_readings(
    device_id: Optional[str] = Query(default=None),
    limit: int = Query(default=10, ge=1, le=100),
) -> Dict[str, List[Dict]]:
    items = READINGS

    if device_id:
        items = [item for item in items if item["device_id"] == device_id]

    return {"items": items[-limit:]}


@app.get("/readings/{reading_id}", dependencies=[Depends(verify_bearer_token)])
def get_reading(reading_id: str) -> Dict:
    for item in READINGS:
        if item["reading_id"] == reading_id:
            return item

    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=build_problem(
            status_code=status.HTTP_404_NOT_FOUND,
            title="Not Found",
            detail=f"Reading {reading_id} does not exist",
            instance=f"/readings/{reading_id}",
            problem_type="https://smart-campus.local/problems/not-found",
        ),
    )