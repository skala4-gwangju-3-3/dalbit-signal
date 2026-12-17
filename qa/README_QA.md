# QA 시험 돌리는 법 (P7-QA-A)

운영 주소(https://dalbit-signal.vercel.app)를 대상으로 한다. 비밀값은 `본선준비/비밀/`의 파일에서 읽고 화면·로그에 찍지 않는다.
운영에는 1초 1건 수준으로만 보낸다(SPEC 0-5). 그래서 Playwright는 workers 1, API 시험은 요청 사이 0.6초(`QA_GAP_S`)를 둔다.

## 폴더

| 폴더 | 무엇 | 도구 |
|---|---|---|
| `qa/api_full/` | openapi 작업 41개 전수(정상·권한 거부·422·409·429), 데이터 정합성(DATA), 실시간(RT) | pytest + httpx + jsonschema(`api/tests/contract.py`) |
| `qa/e2e_full/` | 역할별 종단, 시연 9단계, 화면 동작(대화 상자·키보드·새로고침·뒤로 가기), 화면 숫자 대조, 390·1440 | Playwright 1.66(`web/node_modules` 심볼릭 링크) |
| `qa/trace_coverage.py` | 기능 추적표의 'QA-A 시험' 칸을 실제 시험 이름·결과로 채운다 | python |
| `qa/e2e_prod/` | 예전(P4~P5) 운영 종단 시험. 참고용 | Playwright |

## 시험 신고 정리 방식

- 시험이 만드는 신고 글은 모두 `[QA시험]`으로 시작한다.
- API 시험: 세션 끝에 만든 번호를 DB에서 `is_test = true` + `archived_at` 처리한다(삭제하지 않음). 지표(metrics)는 `is_test`를 빼고 센다.
- 화면 시험: `track(code)`로 번호를 `scratch/qa/state/created-<실행번호>.txt`에 모으고, globalTeardown이 같은 처리를 한다.
- 마지막에 시연 초기화(`-m reset`)가 합성 아닌 신고를 모두 보관하고 시연 신고 2건을 새로 만든다.

## 태그와 순서

운영 상태 전체를 바꾸는 시험은 태그를 붙여 따로, 맨 끝에 돌린다.

- `reset`(pytest 마커) / `@reset`(Playwright 제목): 시연 초기화·시연 시간 이동(+20h/+24h/되돌리기). 다른 사람이 시연 중이면 돌리지 않는다.
- `lockout` / `@lockout`: 잠금·한도 시험(같은 이메일 로그인 5회 실패 → 그 이메일 10분 잠금, 한 IP 로그인 실패 10분 50회, 셀프 체험 IP 10분 200회, 초안 1분 10회). 끝난 뒤 시연 초기화가 `app.rate_limits`를 비워 잠금을 푼다.

### 운영 보호 스위치 `ALLOW_PROD_RESET=1` (P7-QA-B)

시연 초기화는 합성 아닌 신고를 모두 보관하고 시연 신고를 새로 만든다. 시연 중에 돌면 시연판이 날아간다. 그래서:

- `qa/api_full`의 `reset`·`lockout` 표식 시험과 `qa/e2e_full`의 `@reset`·`@lockout` 시험은 **운영(localhost가 아닌 주소 또는 원격 DB)을 가리키면 기본으로 건너뛴다.** `ALLOW_PROD_RESET=1`을 붙였을 때만 돈다.
- 백엔드 단위·통합 시험 `api/tests` 전체 pytest도 같다. 운영 DB에서 시연 초기화를 하는 시험 2개(`test_flow.py::test_demo_reset_*`)는 `ALLOW_PROD_RESET=1`일 때만 돈다. 평소 `pytest -q`는 시연판을 건드리지 않는다(2개 skipped로 보임).
- 시연 시간(본선 발표·리허설)에는 `ALLOW_PROD_RESET=1`을 쓰지 않는다.

전체 실행 순서(이 순서를 지킨다):

```bash
cd "<repo>"
S=<scratch>/qa

# 1) API 보통 시험(약 5분)
(cd qa/api_full && ../../api/.venv/bin/python -m pytest -c pytest.ini -m "not reset and not lockout" --junitxml=$S/api_normal.xml)

# 2) 화면 보통 시험(두 폭 m390·d1440)
(cd qa/e2e_full && QA_JSON=$S/e2e_normal.json ./node_modules/.bin/playwright test --grep-invert "@reset|@lockout")

# 3) IP 잠금 시험 → 4) 시연 초기화·시간 이동(잠금도 풀린다) — 운영이면 ALLOW_PROD_RESET=1 필요
(cd qa/api_full && ALLOW_PROD_RESET=1 ../../api/.venv/bin/python -m pytest -c pytest.ini -m lockout --junitxml=$S/api_lockout.xml)
(cd qa/api_full && ALLOW_PROD_RESET=1 ../../api/.venv/bin/python -m pytest -c pytest.ini -m reset --junitxml=$S/api_reset.xml)

# 5) 시연 9단계 전체(끝에 시연 초기화까지 한다) — 운영이면 ALLOW_PROD_RESET=1 필요
(cd qa/e2e_full && ALLOW_PROD_RESET=1 QA_JSON=$S/e2e_reset.json ./node_modules/.bin/playwright test --grep "@reset")

# 6) 추적표 칸 채우기
api/.venv/bin/python qa/trace_coverage.py --table "../본선준비/QA/기능_추적표.md" \
  --junit $S/api_normal.xml $S/api_lockout.xml $S/api_reset.xml --pw $S/e2e_normal.json $S/e2e_reset.json --write
```

백엔드 시험: `cd api && .venv/bin/ruff check . && .venv/bin/mypy app && .venv/bin/python -m pytest -q` (운영 초기화 없음). 초기화 시험까지: 앞에 `ALLOW_PROD_RESET=1`.

한 파일만: `cd qa/e2e_full && ./node_modules/.bin/playwright test 10_roles.spec.ts --project d1440`
다른 주소(예: 미리보기)는 `BASE_URL=...`로 바꾼다. 단, 카카오 지도는 운영 주소와 localhost:3000에서만 뜬다.

## 유료 AI

신고 하나는 Jev 분류 1번(약 $0.00007), '초안 만들기' 하나는 gpt-6-luna 1번(약 $0.0002)이다. 전체 한 바퀴는 신고 약 90건·초안 약 20번으로 약 $0.01이다.
서버가 `app.ai_calls`에 남긴 호출은 `cd api && uv run python ../scripts/sync_ai_ledger.py --load-env`로 `본선준비/야간개발/ai_cost.jsonl`에 옮긴다.

## 결과 문서

- `본선준비/QA/기능_추적표.md` — 기능마다 기존 시험·빠진 시험·QA-A 시험(자동 채움)
- `본선준비/QA/RESULT_A.md` — 실행 결과·실패 분류·고친 백엔드 파일
- `본선준비/QA/FE_버그.md` — 프론트 버그(재현 순서·기대·실제·스크린샷)
- 스크린샷: `본선준비/QA/screens/`
