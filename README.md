# 달빛신호등 (dalbit-app)

야간 상권 주민이 골목 QR로 민원을 남기면 AI가 분류하고, 가게·상인회 당번이 처리해 24시간 안에 신고자 휴대폰으로 회신한다. 운영 화면에는 구역×시간대 '오늘 밤 신호'가 있다. 2026 서울 야간경제 활성화 해커톤 본선 출품작.

- 운영 주소: https://dalbit-signal.vercel.app (Vercel Hobby, 함수 리전 icn1 목표)
- DB: Supabase `dalbit-signal`(서울 ap-northeast-2, PostgreSQL 17 + PostGIS), 업무 표는 `app` 스키마
- 명세: `../본선준비/개발명세서/SPEC.md`(0절 먼저) · 작업 규칙: `../본선준비/야간개발/COMMON.md` · 리드 검토: `../본선준비/개발명세서/REVIEW_LEAD.md`
- 계약 검사·DB 접속 도구는 `tools/`(아래). 커밋은 운전 스크립트만 한다.

## 폴더
| 폴더 | 내용 | 주인 |
|---|---|---|
| `contracts/` | `openapi.yaml`(API 계약 1.0.0), `schema.sql`(DB), `mock/`(목 응답 + manifest) | 리드 |
| `web/` | Next.js 16.5(App Router, TS) — P2가 최소 뼈대, 이후 Astra가 구현 | Astra |
| `api/` | FastAPI(Python 3.12, uv) — `/api/*` 전부 | 백엔드 |
| `supabase/` | `migrations/`(schema.sql을 구획별로), `tests/` | 백엔드 |
| `collector/` `qa/ai/` `loadtest/` `scripts/` | 적재·AI 평가·성능 측정·운영 스크립트 | 백엔드 |
| `tools/` | 계약·DB 검사 도구 | 리드 |
| `docs/` | `사전개발_기록.md`(공지 260), `0단계_실측.md`, `작업로그/`, `인계/`, `운영/` | 모두 |

## 빠른 시작
```
uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python -r tools/requirements.txt
.venv/bin/python tools/validate_contract.py && .venv/bin/python tools/check_mocks.py   # 계약 검사
.venv/bin/python tools/schema_dryrun.py contracts/schema.sql tools/pg_smoke.sql        # 실제 DB에 임시 적용 후 롤백
python3 scripts/dev_log.py                                                             # 사전 개발 기록 갱신
```
비밀값은 저장소 밖 `../본선준비/비밀/`에만 있다. 이름은 `.env.example`.
