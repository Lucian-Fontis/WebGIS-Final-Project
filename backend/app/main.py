import logging
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from . import database
from .analysis import router as analysis_router
from .impact import router as impact_router
from .layers import router as layers_router
from .tiles import router as tiles_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    database.engine.dispose()


app = FastAPI(
    title="Kalimantan Wildfire Impact API",
    version="0.4.0",
    lifespan=lifespan,
)
app.include_router(tiles_router)
app.include_router(layers_router)
app.include_router(analysis_router)
app.include_router(impact_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=database.settings.cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


class Health(BaseModel):
    status: Literal["ok", "unavailable"]
    postgis: Literal["ok", "unavailable"]


@app.get(
    "/api/v1/health",
    tags=["System"],
    summary="檢查 PostgreSQL 連線與 PostGIS 擴充功能",
    responses={503: {"model": Health, "description": "資料庫或 PostGIS 無法使用"}},
)
def health(response: Response) -> Health:
    try:
        database.check_postgis()
    except SQLAlchemyError as exc:
        logger.warning("PostGIS check failed (%s)", type(exc).__name__)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return Health(status="unavailable", postgis="unavailable")
    return Health(status="ok", postgis="ok")
