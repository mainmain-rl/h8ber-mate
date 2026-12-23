"""Health check endpoints for liveness and readiness probes."""

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.shared.database import get_db
from src.shared.settings import settings

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check(db: AsyncSession = Depends(get_db)):
    """
    Health check endpoint for Kubernetes liveness and readiness probes

    Returns:
        - 200 OK if the application is healthy and database is accessible
        - 500 Error if there are issues
    """
    try:
        # Check database connection
        await db.execute(text("SELECT 1"))

        return {"status": "healthy", "database": "connected", "version": settings.APP_VERSION}
    except Exception as e:
        return JSONResponse(status_code=500, content={"status": "unhealthy", "database": "error", "error": str(e)})


@router.get("/ready")
async def readiness_check(db: AsyncSession = Depends(get_db)):
    """
    Readiness check endpoint - checks if the application is ready to serve traffic
    """
    try:
        # Check database connection
        await db.execute(text("SELECT 1"))

        return {"status": "ready", "database": "connected"}
    except Exception as e:
        return JSONResponse(status_code=503, content={"status": "not_ready", "database": "error", "error": str(e)})


@router.get("/live")
async def liveness_check():
    """
    Liveness check endpoint - checks if the application is alive
    (doesn't check external dependencies like database)
    """
    return {"status": "alive"}
