import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from app.core import db, timing
from app.routers import health, public


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.open_pool()
    yield
    await db.close_pool()


app = FastAPI(title="달빛신호등 API (0단계 뼈대)", version="0.0.1", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def server_timing(request: Request, call_next):
    timing.reset()
    request.state.request_id = uuid.uuid4().hex[:16]
    t0 = time.perf_counter()
    response = await call_next(request)
    response.headers["Server-Timing"] = timing.header((time.perf_counter() - t0) * 1000)
    response.headers["X-Request-Id"] = request.state.request_id
    return response


app.include_router(health.router)
app.include_router(public.router)
