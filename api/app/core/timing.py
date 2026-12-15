"""요청마다 DB 시간을 모아 Server-Timing 헤더(app, db)로 낸다."""
import contextvars
import time

# 값을 바꿔 넣지 않고 같은 dict를 고친다: BaseHTTPMiddleware 는 다른 task 에서 경로 함수를 부르므로
# ContextVar.set() 의 결과는 미들웨어에 보이지 않지만, 같은 dict 객체는 보인다.
_acc: contextvars.ContextVar[dict] = contextvars.ContextVar("timing_acc")


def reset() -> None:
    _acc.set({"ms": 0.0, "calls": 0})


def add_db(ms: float) -> None:
    acc = _acc.get(None)
    if acc is not None:
        acc["ms"] += ms
        acc["calls"] += 1


def header(total_ms: float) -> str:
    acc = _acc.get({"ms": 0.0, "calls": 0})
    db = acc["ms"]
    return f"app;dur={max(total_ms - db, 0):.1f}, db;dur={db:.1f};desc=\"calls={acc['calls']}\", total;dur={total_ms:.1f}"


class Stopwatch:
    def __enter__(self):
        self.t0 = time.perf_counter()
        return self

    def __exit__(self, *exc):
        add_db((time.perf_counter() - self.t0) * 1000)
