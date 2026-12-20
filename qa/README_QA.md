# QA 시험 돌리는 법

기본 대상 주소는 운영(https://dalbit-signal.vercel.app)이지만, **운영 주소는 지금 Vercel 로그인 보호가 걸려 있어** 이 도구로는 통과할 수 없다(302로 끝난다). 그대로 돌리려면 로컬 DB + 로컬 API(`docs/로컬_실행.md`)를 띄우고 `BASE_URL=http://127.0.0.1:8000`을 준다. 보호를 풀거나 우회한 주소에서만 운영 주소로 돌린다. 비밀값은 저장소 밖 .env(경로는 `DALBIT_SECRETS`)에서 읽고 화면·로그에 찍지 않는다.
운영에는 1초 1건 수준으로만 보낸다. 그래서 Playwright는 workers 1, API 시험은 요청 사이 0.6초(`QA_GAP_S`)를 둔다.

## 폴더

| 폴더 | 무엇 | 도구 |
|---|---|---|
| `qa/api_full/` | openapi 작업 전수(작성 당시 41개. 이후 추가된 푸시·당번표 작업은 `test_push_duty.py`가 다룬다. 정상·권한 거부·422·409·429), 데이터 정합성(DATA), 실시간(RT) | pytest + httpx + jsonschema(`api/tests/contract.py`) |
| `qa/e2e_full/` | 역할별 종단, 시연 9단계, 화면 동작(대화 상자·키보드·새로고침·뒤로 가기), 화면 숫자 대조, 390·1440 | Playwright 1.66(`web/node_modules` 심볼릭 링크) |
| `qa/trace_coverage.py` | 기능 추적표(저장소에 없는 팀 문서)의 시험 칸을 실제 시험 이름·결과로 채운다 | python |
| `qa/e2e_prod/` | 예전 운영 종단 시험. 참고용 | Playwright |

## 시험 신고 정리 방식

- 시험이 만드는 신고 글은 모두 `[QA시험]`으로 시작한다. 이 글 머리말만으로는 푸시·목록에서 빠지지 않는다(시민도 달 수 있다). 서버 표식 `is_test`는 접수 요청에 `X-Internal-Secret`(내부 비밀)을 함께 보낸 시험 접수만 켜지고, 그러면 직원 목록에서도 빠진다(0104).
- API 시험: 세션 끝에 만든 번호를 DB에서 `is_test = true` + `archived_at` 처리한다(삭제하지 않음). 지표(metrics)는 `is_test`를 빼고 센다.
- 화면 시험: `track(code)`로 번호를 `QA_STATE` 폴더의 `created-<실행번호>.txt`에 모으고, globalTeardown이 같은 처리를 한다.
- 마지막에 시연 초기화(`-m reset`)는 **시연이 만든 신고만** 보관(시연 모드가 켜진 동안 접수된 신고·시연 신고·시험·체험 신고, `api/app/routers/demo.py`)하고 시연 신고 3건을 새로 만든다. 시연이 꺼져 있을 때 접수된 실제 민원은 보관하지 않는다.

## 다시 돌리기

- 로컬 `qa/api_full`: 로컬 DB와 로컬 서버를 쓴다. `scripts/run_api_local.sh`만 쓰면 **운영 DB에 붙으니** `AI_MODE=mock MAIL_DRY_RUN=1 PUSH_DRY_RUN=1 DALBIT_SECRETS=<test_db_local.sh statedir>/.env DATABASE_URL=postgresql://postgres:pw@127.0.0.1:<PORT>/postgres APP_ENV=local TRUST_PROXY_HEADERS=1`를 앞에 주고(`run_api_local.sh`는 셸의 AI 키·`AI_MODE`를 지우지 않으니 `AI_MODE=mock`을 빼면 유료 호출이 나갈 수 있다. DB 준비는 `docs/로컬_실행.md` 4-1절), 같은 값과 `BASE_URL=http://127.0.0.1:8000`으로 시험을 돌린다. 서버가 `TRUST_PROXY_HEADERS=1`이어야 도구가 로컬 주소(127.0.0.1·localhost)에만 신고마다 다르게 보내는 `X-Real-IP`가 읽혀 '같은 IP 10분 20대' 한도에 걸리지 않는다.
- 로컬 서버로 돌렸을 때 `qa/api_full`은 72 통과·**13 실패**다(429는 없음, 원인은 아직 분류 전): `test_auth`·`test_common`·`test_staff_reports` 각 1건, `test_data`·`test_misc` 각 2건, `test_demo`·`test_internal` 각 3건. 로컬 환경(수집기·내부 호출 비밀·시연 데이터·운영 헤더 가정)이나 앱 동작 차이로 보이며, 수정 전 기준선과는 비교하지 않았다.
- 보안 점검 `sec_check.py --ratelimit`(3-11)은 반대로 **`TRUST_PROXY_HEADERS` 없이** 띄운 서버에 돌린다. 켜져 있으면 '위조 헤더로 우회 안 됨' 항목이 `X-Real-IP`를 진짜 IP로 읽어 429가 아닌 401이 나와 실패한다. 반드시 `--base http://127.0.0.1:8000`을 준다(기본값은 운영 주소다).
- k6(`loadtest/run_k6.sh`)는 위 서버를 쓰지 않는다. 스스로 로컬 uvicorn(8765)을 `TRUST_PROXY_HEADERS=1`로 띄워 VU마다 `X-Real-IP`를 보내고, 그 서버는 **운영 DB**에 붙는다(`ALLOW_PROD_DB_TESTS=1` 필요). 로컬 DB로는 돌리지 않는다.
- 운영 주소: 기본으로 보호가 걸려 있어 302로 막힌다. 일부러 시험할 때만 `QA_TEAM_DEVICE=1`을 주면 ops 로그인 뒤 `/api/v1/demo/device`로 받은 팀 기기 쿠키를 재사용해 같은 IP 한도를 피한다(운영 한도는 바꾸지 않는다).

## 태그와 순서

운영 상태 전체를 바꾸는 시험은 태그를 붙여 따로, 맨 끝에 돌린다.

- `reset`(pytest 마커) / `@reset`(Playwright 제목): 시연 초기화·시연 시간 이동(+20h/+24h/되돌리기). 다른 사람이 시연 중이면 돌리지 않는다.
- `lockout` / `@lockout`: 잠금·한도 시험(같은 이메일 로그인 5회 실패 → 그 이메일 10분 잠금, 한 IP 로그인 실패 10분 50회, 셀프 체험 IP 10분 200회, 초안 1분 10회). 시연 초기화는 접수·체험 한도 키(`ip:`·`dev:`·`devday:`·`sbx:`·`newdev:`·`newdevc:`)만 지우고 **로그인 잠금(`login:`)과 메일 한도는 지우지 않는다**(`demo.py`). 이메일 잠금은 10분이 지나야 풀리니, 잠금 시험 뒤 로그인 시험은 10분 뒤에 돌린다.

### 운영 DB 보호 스위치 `ALLOW_PROD_DB_TESTS=1`

`qa/api_full`(DB 대조·정리), `qa/ai/eval.py --mode live`(누적 비용 확인), `loadtest/run_k6.sh`, `loadtest/lighthouse.py`는 운영 DB에 직접 붙는다. 셸·비밀 파일에 원격 DB 정보(`DATABASE_URL` 또는 `SUPABASE_POOLER_HOST`+`SUPABASE_DB_PASSWORD`)가 있으면 **`ALLOW_PROD_DB_TESTS=1` 없이는 시작하지 않는다**(`scripts/prod_guard.py`, 종료 코드 2). 운영을 일부러 시험할 때만 앞에 붙인다. 아래 실행 순서의 `qa/api_full` 명령은 모두 앞에 이 값이 필요하다.

### 운영 보호 스위치 `ALLOW_PROD_RESET=1`

시연 초기화는 시연이 만든 신고를 보관하고 시연 신고를 새로 만든다. 시연 중에 돌면 시연판이 날아간다. 그래서:

- `qa/api_full`의 `reset`·`lockout` 표식 시험과 `qa/e2e_full`의 `@reset`·`@lockout` 시험은 **운영(localhost가 아닌 주소 또는 원격 DB)을 가리키면 기본으로 건너뛴다.** `ALLOW_PROD_RESET=1`을 붙였을 때만 돈다.
- 백엔드 단위·통합 시험 `api/tests` 전체 pytest도 같다. 운영 DB에서 시연 초기화를 하는 시험 2개(`test_flow.py::test_demo_reset_*`)는 `ALLOW_PROD_RESET=1`일 때만 돈다. 평소 `pytest -q`는 시연판을 건드리지 않는다(2개 skipped로 보임).
- 시연 시간(본선 발표·리허설)에는 `ALLOW_PROD_RESET=1`을 쓰지 않는다.

전체 실행 순서(이 순서를 지킨다):

```bash
cd <저장소 루트>
S=$(mktemp -d)   # 시험 결과 파일을 둘 폴더

# 1) API 보통 시험(약 5분)
(cd qa/api_full && ../../api/.venv/bin/python -m pytest -c pytest.ini -m "not reset and not lockout" --junitxml=$S/api_normal.xml)

# 2) 화면 보통 시험(두 폭 m390·d1440)
(cd qa/e2e_full && QA_JSON=$S/e2e_normal.json ./node_modules/.bin/playwright test --grep-invert "@reset|@lockout")

# 3) IP 잠금 시험 → 4) 시연 초기화·시간 이동(로그인 잠금은 풀리지 않는다) — 운영이면 ALLOW_PROD_RESET=1 필요
(cd qa/api_full && ALLOW_PROD_RESET=1 ../../api/.venv/bin/python -m pytest -c pytest.ini -m lockout --junitxml=$S/api_lockout.xml)
(cd qa/api_full && ALLOW_PROD_RESET=1 ../../api/.venv/bin/python -m pytest -c pytest.ini -m reset --junitxml=$S/api_reset.xml)

# 5) 시연 9단계 전체(끝에 시연 초기화까지 한다) — 운영이면 ALLOW_PROD_RESET=1 필요
(cd qa/e2e_full && ALLOW_PROD_RESET=1 QA_JSON=$S/e2e_reset.json ./node_modules/.bin/playwright test --grep "@reset")

# 6) 추적표 칸 채우기(추적표는 저장소에 없는 팀 문서다. 있을 때만 돌린다)
api/.venv/bin/python qa/trace_coverage.py --table <기능_추적표.md 경로> \
  --junit $S/api_normal.xml $S/api_lockout.xml $S/api_reset.xml --pw $S/e2e_normal.json $S/e2e_reset.json --write
```

백엔드 시험: `cd api && .venv/bin/ruff check . && .venv/bin/mypy app && .venv/bin/python -m pytest -q` (운영 초기화 없음). 초기화 시험까지: 앞에 `ALLOW_PROD_RESET=1`.

한 파일만: `cd qa/e2e_full && ./node_modules/.bin/playwright test 10_roles.spec.ts --project d1440`
다른 주소(예: 미리보기)는 `BASE_URL=...`로 바꾼다. 단, 카카오 지도는 운영 주소와 localhost:3000에서만 뜬다.

## 유료 AI

신고 하나는 Jev 분류 1번(약 $0.00007), '초안 만들기' 하나는 gpt-6-luna 1번(약 $0.0002)이다. 전체 한 바퀴는 신고 약 90건·초안 약 20번으로 약 $0.01이다.
서버가 `app.ai_calls`에 남긴 호출은 `cd api && uv run python ../scripts/sync_ai_ledger.py --load-env`로 비용 장부(`AI_COST_LEDGER`가 가리키는 jsonl)에 옮긴다.

## 결과 문서

실행 결과는 junit XML과 Playwright JSON(위 `$S`)으로 남는다. 기능 추적표·실행 결과 요약·프론트 버그 기록·스크린샷은 팀 문서이며 저장소에 넣지 않았다.
