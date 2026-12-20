from fastapi import APIRouter, Depends, Response, status

from app.config import Settings, get_settings

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
def liveness(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    """Liveness probe: confirms the HTTP process is responsive."""
    return {"status": "alive", "version": settings.app_version}


@router.get("/ready")
def readiness(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Readiness probe: confirms required runtime secrets are loaded."""
    if settings.require_api_key and not settings.validation_api_key:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "not_ready",
            "reason": "VALIDATION_API_KEY is not configured",
        }
    return {
        "status": "ready",
        "environment": settings.app_env,
        "version": settings.app_version,
    }
