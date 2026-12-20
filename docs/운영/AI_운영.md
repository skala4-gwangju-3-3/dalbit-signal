# AI 운영 (짧게)

## 흐름
접수(AI 없음: 정규화 → 정규식 가림 → 안전 낱말 → 규칙 분류) → `POST …/classify`가 `pipeline.refine_report`를 부른다.
`refine_report`: 원자적 claim(`ai_attempted_at`, 한 건에 한 번) → 캐시(7일) → 비용 상한 → 회로 차단기 → Jev 1회(1.5초) → 응답 검사 → 사람 확인 조건 → 저장·기한 재계산·묶기·알림.
외국어는 같은 작업에서 luna 한국어 요약(3초, 1회 재시도). 회신 초안은 `pipeline.draft_reply`(luna 2.5초 → 검사기 → 실패하면 기본 문안).
1분 작업 `classify_pending`: 20초 지난 미시도 건과, 시도했지만 요약·분류가 없이 2분 넘게 굳은 건(건당 최대 2번 다시, `ai_failed` 이벤트 수로 센다) 최대 20건, 동시 4개, 429·5xx는 2초 뒤 1회 재시도. live에서 manipulation·spam ≥ 0.5인 건은 luna로 다시 보고 판정 코드만 `report_events`에 남긴다(분류는 안 바꿈).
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
- 단가: Jev 입력 $0.042/100만 토큰(건당 약 $0.00007), luna 입력 $0.10·출력 $0.50(회신 초안 건당 약 $0.0001).
- 서버가 쓴 유료 호출을 장부에 반영: `cd api && uv run python ../scripts/sync_ai_ledger.py --load-env` (멱등, `server_<env>` 단계). 같은 서버에서 `AI_COST_LEDGER`도 쓰면 두 번 세니 하나만 쓴다.
- 평가: `cd api && uv run python ../qa/ai/eval.py --mode recorded`(0원) / `--mode live --budget 0.05 --load-env`(장부+DB 누적이 $4.5 넘으면 거부).

## 장애 때 (운영 화면 `ai.mode`로 확인)
| 증상 | 일어나는 일 | 할 일 |
|---|---|---|
| Jev 시간 초과·5xx·429 | 그 민원은 규칙 분류 유지 + `ai_unavailable`(상생지원단 확인), `ai_failed` 이벤트 | 보통 둔다. 60초 안 5회 연속이면 60초 동안 AI 건너뜀(자동 복구) |
| 계속 실패 | 모든 민원이 규칙 분류 + 상생지원단 확인 | 설정에서 `ai.mode`를 `off`로(또는 `AI_MODE=off`), 원인 해결 뒤 `live` |
| 비용 상한 | 호출 없이 규칙·기본 문안 | 운영자 승인 없이 상한을 올리지 않는다 |
| luna 초안 늦음·검사 실패 | 기본 문안(`source=template`) | 정상 동작. 2.5초 넘는 비율이 높으면 기본 문안을 그냥 쓴다 |
| 요청 경로에서 취소(5초 대기 초과) | 취소돼도 규칙 결과로 대체 저장(`ai_failed` code=cancelled, 요약·`ai_unavailable`)한다. 프로세스가 죽어 claim만 남은 건은 2분 뒤 `classify_pending`이 다시 집는다(최대 2번) | 상생지원단이 확인. 수동으로 다시 시도하려면 `ai_attempted_at`을 null로 되돌린다 |
| 접수 직후 `…/classify` 반복 호출 | 이미 시도한 건은 즉시 204(AI·예산 호출 없음), 아직 안 한 건은 접수번호당 10분 5회(DB 한도) | 정상 동작 |
