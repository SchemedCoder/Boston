import logging
import time
import uuid

from fastapi import Depends, FastAPI, HTTPException, Request, status

from app.auth import verify_api_key
from app.config import Settings, get_settings
from app.health import router as health_router
from app.logging_utils import configure_logging
from app.schemas import (
    BatchRecordResult,
    BatchValidationRequest,
    BatchValidationResponse,
    SingleValidationRequest,
    SingleValidationResponse,
    validate_record_payload,
)

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger("boston.api")

app = FastAPI(
    title="Boston Data Validation Service",
    version=settings.app_version,
    description=(
        "Cloud-ready FastAPI data validation microservice designed for local/Azure parity "
        "with Azure Container Apps, Entra ID managed identities, and Azure Key Vault."
    ),
)

app.include_router(health_router)


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    start = time.perf_counter()
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "http_request",
        extra={
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status_code": response.status_code,
            "duration_ms": duration_ms,
        },
    )
    return response


@app.get("/", tags=["meta"])
def root(current_settings: Settings = Depends(get_settings)) -> dict[str, str]:
    """Service metadata endpoint."""
    return {
        "service": current_settings.app_name,
        "environment": current_settings.app_env,
        "version": current_settings.app_version,
        "docs": "/docs",
    }


@app.post(
    "/v1/validate",
    response_model=SingleValidationResponse,
    dependencies=[Depends(verify_api_key)],
    tags=["validation"],
)
def validate_single(payload: SingleValidationRequest) -> SingleValidationResponse:
    """Validate a single order/payment event record."""
    return validate_record_payload(payload.record)


@app.post(
    "/v1/validate/batch",
    response_model=BatchValidationResponse,
    dependencies=[Depends(verify_api_key)],
    tags=["validation"],
)
def validate_batch(
    payload: BatchValidationRequest,
    current_settings: Settings = Depends(get_settings),
) -> BatchValidationResponse:
    """Validate a batch of event records and return per-row validation results."""
    if len(payload.records) > current_settings.max_batch_size:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Batch exceeds maximum allowed size of {current_settings.max_batch_size}.",
        )

    results: list[BatchRecordResult] = []
    valid_count = 0
    for idx, raw_record in enumerate(payload.records):
        outcome = validate_record_payload(raw_record)
        if outcome.valid:
            valid_count += 1
        raw_id = raw_record.get("record_id")
        results.append(
            BatchRecordResult(
                index=idx,
                valid=outcome.valid,
                record_id=raw_id if isinstance(raw_id, str) else None,
                errors=outcome.errors,
            )
        )

    return BatchValidationResponse(
        total=len(results),
        valid_count=valid_count,
        invalid_count=len(results) - valid_count,
        results=results,
    )
