# AI 운영 (짧게)

## 흐름
접수(AI 없음: 정규화 → 정규식 가림 → 안전 낱말 → 규칙 분류) → `POST …/classify`가 `pipeline.refine_report`를 부른다.
`refine_report`: 원자적 claim(`ai_attempted_at`, 한 건에 한 번) → 캐시(7일) → 비용 상한 → 회로 차단기 → Jev 1.5초(접수 직후 요청은 1회, 1분 작업은 429·5xx일 때 1회 더) → 응답 검사 → 사람 확인 조건 → 저장·기한 재계산·묶기·알림.
외국어는 같은 작업에서 luna 한국어 요약(3초, 1회 재시도). 회신 초안은 `pipeline.draft_reply`(luna 2.5초 → 검사기 → 실패하면 기본 문안).
1분 작업 `classify_pending`: 20초 지난 미시도 건, 시도했지만 요약·분류가 없이 2분 넘게 굳은 건(건당 최대 2번, `ai_failed` 이벤트 수로 센다), AI 쪽 일시 실패(`timeout`·`http_5xx`·`http_429`·`network`·`pool_wait`·`breaker`·`budget`·`cancelled`·`internal`)로 규칙 요약만 저장되고 판정(`ai_flags`)이 없는 건(2분 뒤부터 건당 최대 2번, 해당 코드의 `ai_failed` 이벤트 수로 센다)을 합쳐 최대 20건, 동시 4개, 429·5xx는 2초 뒤 1회 재시도. `off`·`no_key`·스키마 검증 실패처럼 계속되는 원인은 다시 집지 않는다. live에서 manipulation·spam ≥ 0.5인 건은 luna로 다시 보고 판정 코드만 `report_events`에 남긴다(분류는 안 바꿈).
AI에는 DB의 `text_masked`만 나간다. `ai_calls`·`report_events`·로그에는 본문이 없다.

## 모드·환경 (환경 변수)
| 이름 | 값 | 설명 |
|---|---|---|
| `AI_MODE` | `mock`(기본)·`recorded`·`live`·`fail`·`off` | 없으면 `settings.ai.mode`. mock=규칙 기반 결정적 가짜, recorded=`qa/ai/recorded/*.jsonl` 재생(없으면 mock), fail=항상 시간 초과, off=호출 안 함 |
| `AI_ENV` | `dev`(기본)·`eval`·`ci`·`staging`·`prod` | 비용 집계 구분. 운영은 `prod` |
| `AI_DAILY_CAP_USD` | 기본 0.50 | prod에서 `settings.ai_budget.prod_daily_cap_usd`보다 작으면 이 값 |
| `JEV_API_KEY`·`OPENAI_API_KEY` | 비밀 | live에서만 필요. 없으면 `no_key`로 규칙 대체 |
| `JEV_API_URL`·`JEV_MODEL`·`OPENAI_WRITER_MODEL` | 기본 api.typesafe.ai/v1/systemone · jev-1.14.0 · gpt-6-luna | |
| `AI_COST_LEDGER`·`AI_STAGE` | 파일 경로·단계 이름 | 있을 때만 유료 호출마다 장부(ai_cost.jsonl)에 한 줄. Vercel엔 파일이 없어 쓰지 않는다 |

## 비용·상한
- 호출 직전 `select app.ai_budget_ok(env, 예상액)`이 false면 호출하지 않는다(규칙·기본 문안, `ai_calls.error_code='budget'`). 개발류(`≠prod`) 누적 $5, prod 하루 $0.50(설정) · 전체 $3 · 하루 2,000회.
- 하루 호출 수는 provider를 실제로 부른 행만 센다. 캐시 적중(`cache_hit`)과 예산·차단기 거절(`error_code` `budget`·`breaker`) 행은 뺀다(0106, `budget.py`도 같은 조건). 검증에 걸린 유료 응답은 부른 호출이라 센다.
- 응답이 왔지만 스키마·길이 검사에 걸린 호출도 usage 토큰·비용을 `ai_calls`와 장부에 남긴다(`PaidCallError`).
- 리포트 문장(`narrative`)은 새 호출이 필요할 때 최근 1시간 안 문장 호출이 20회 이상이면 호출하지 않고 기본 문장을 쓴다(날짜 키를 바꿔 가며 유료 호출을 끌어내는 것 방지). 지표 기간은 최대 31일(넘으면 422).
- 단가: Jev 입력 $0.042/100만 토큰(건당 약 $0.00007), luna 입력 $0.10·출력 $0.50(회신 초안 건당 약 $0.0001).
- 서버가 쓴 유료 호출을 장부에 반영: `cd api && uv run python ../scripts/sync_ai_ledger.py --load-env` (멱등, `server_<env>` 단계). 같은 서버에서 `AI_COST_LEDGER`도 쓰면 두 번 세니 하나만 쓴다.
- 평가: `cd api && uv run python ../qa/ai/eval.py --mode recorded`(0원) / `--mode live --budget 0.05 --load-env`(장부+DB 누적이 $4.5 넘으면 거부).

## 늦게 끝난 결과·입력 방어
- 처리 중에 직원이 재배정(`reassigned` 이벤트)·숨김·종결한 신고는 AI 결과(분류·요약·묶기·규칙 대체 저장)로 덮지 않는다. 유형·긴급도·기한·검토 표시·담당은 직원 값을 지킨다. 다만 늦게 도착한 AI 판정(`ai_flags`·확률·모델)과 비어 있던 요약은 저장한다(개인정보 판정이 없으면 가게·둘러보기에 그 민원이 계속 가려지기 때문이다). 늦게 도착한 판정이 욕설·조작·스팸이면 직원이 먼저 열람했어도 가림 표시(`is_flagged`)를 올려 가게·둘러보기에 내지 않는다(직원이 쓴 표시·사유는 덮지 않는다). 숨긴 신고는 결과를 모두 버린다. 어느 쪽이든 `ai_classified` 이벤트(`discarded: true`, `verdict_kept`)를 남기고 이미 쓴 호출 비용·캐시는 기록한다. 숨긴 신고의 회신 초안은 409.
- 시민 글의 `<report>`·`</report>` 표지는 `‹ ›`로 바꿔 구분자를 닫지 못하게 한다. 외국어 요약 결과는 120자·마크업·URL·전화·표식 낱말 검사를 통과해야 저장·캐시한다.
- 전화번호 가림은 NFKC·다른 문자 체계 숫자를 먼저 편 뒤, 공백·점·가운뎃점·괄호·대시 변형을 허용한다.

## 장애 때 (운영 화면 `ai.mode`로 확인)
| 증상 | 일어나는 일 | 할 일 |
|---|---|---|
| Jev 시간 초과·5xx·429 | 그 민원은 일단 규칙 분류 + `ai_unavailable`(상생지원단 확인), `ai_failed` 이벤트. 2분 뒤부터 건당 최대 2번(재시도가 어떤 코드로 끝나든 `ai_failed` 전체 수 2번까지) `classify_pending`이 다시 분류한다. 재시도가 성공하면 `ai_unavailable` 사유와 '확인 필요'를 지운다 | 보통 둔다(두 번 다 실패하면 규칙 분류로 남는다). 60초 안 5회 연속이면 60초 동안 AI 건너뜀(자동 복구). 차단기는 provider 5xx·시간 초과만 센다. 스키마·검증 실패·4xx·429와 로컬 연결 풀 대기(`pool_wait`)는 세지 않는다 |
| 계속 실패 | 모든 민원이 규칙 분류 + 상생지원단 확인 | 설정에서 `ai.mode`를 `off`로(또는 `AI_MODE=off`), 원인 해결 뒤 `live` |
| 비용 상한 | 호출 없이 규칙·기본 문안 | 운영자 승인 없이 상한을 올리지 않는다 |
| luna 초안 늦음·검사 실패 | 기본 문안(`source=template`) | 정상 동작. 2.5초 넘는 비율이 높으면 기본 문안을 그냥 쓴다 |
| 요청 경로에서 취소(5초 대기 초과) | 취소돼도 규칙 결과로 대체 저장(`ai_failed` code=cancelled, 요약·`ai_unavailable`)한다. 프로세스가 죽어 claim만 남은 건은 2분 뒤 `classify_pending`이 다시 집는다(최대 2번) | 상생지원단이 확인. 수동으로 다시 시도하려면 `ai_attempted_at`을 null로 되돌린다 |
| 접수 직후 `…/classify` 반복 호출 | 이미 시도한 건은 즉시 204(AI·예산 호출 없음), 아직 안 한 건은 접수번호당 10분 5회(DB 한도) | 정상 동작 |
