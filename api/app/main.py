import importlib
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from app.core import db, errors, security, timing


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.open_pool()
    yield
    await db.close_pool()


app = FastAPI(title="달빛신호등 API", version="1.0.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
errors.install(app)
logging.getLogger("dalbit").setLevel(logging.INFO)


@app.middleware("http")
async def base_middleware(request: Request, call_next):
    timing.reset()
    request.state.request_id = uuid.uuid4().hex[:16]
    t0 = time.perf_counter()
    response = await call_next(request)
    response.headers["Server-Timing"] = timing.header((time.perf_counter() - t0) * 1000)
    response.headers["X-Request-Id"] = request.state.request_id
    security.apply_headers(request, response)
    return response


# 라우터 모듈 목록(각 모듈은 `router`를 가진다). 없는 모듈은 건너뛴다(개발 중 병렬 작업용).
ROUTER_MODULES = [
    "health",
    "public",  # config, zones, data-sources
    "public_reports",  # reports 접수·조회·classify·feedback
    "auth_me",  # login, logout, me
    "staff_reports",  # reports 목록·상세·전이·회신
    "notifications",
    "areas",
    "signals",
    "actions",
    "metrics",
    "ops",  # ops/status, ops/brief
    "push",  # 웹 푸시 설정·기기 등록·시험·민원인 회신 알림
    "duty",  # 당번표·지금 당번
    "demo",
    "internal",  # classify-pending
    "internal_data",  # collect, signals/recompute
]
for _name in ROUTER_MODULES:
    try:
        _mod = importlib.import_module(f"app.routers.{_name}")
    except ModuleNotFoundError as e:  # pragma: no cover
        if e.name != f"app.routers.{_name}":
            raise
        continue
    app.include_router(_mod.router)
