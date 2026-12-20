# 목 응답(mock) 사용 규칙

- 모든 JSON은 `../openapi.yaml`의 스키마를 통과한다. 검사(저장소 루트에서): `.venv/bin/python tools/validate_contract.py` 와 `.venv/bin/python tools/check_mocks.py`(manifest의 operationId·status로 openapi의 실제 응답 스키마를 찾아 검사, date-time 형식 포함). 계약 1.0.0 시점(2026-12-16) 결과는 62개 시나리오 실패 0, 고아 파일 0이었다. 이후 계약에 작업이 추가되어, 2026-12-18에 다시 돌린 `check_mocks.py`는 문제 10건으로 끝난다(2xx 목이 없는 작업 7개: `guestLogin`·`getPushConfig`·`sendTestPush`·`getDutyNow`·`getDutyRoster`·`putDutyRoster`·`getOpsBrief`, `notifications.json`이 알림 스키마와 어긋남). 이 목은 갱신하지 않았다.
- 기준 시각은 2026-12-18(금) 21:40 KST다(시연 밤). 숫자는 화면 모양을 보기 위한 가짜 값이다. 실제 통계처럼 쓰지 않는다.
- `manifest.json`이 `operationId × status × scenario → file`을 정한다. `file: null`은 본문 없는 204다.

## MSW 규칙 (web/src/mocks/)

1. `NEXT_PUBLIC_API_MOCKING=on`일 때만 켠다. 브라우저는 `setupWorker`, 서버 컴포넌트·Vitest·Playwright는 `setupServer`.
2. 핸들러는 손으로 쓰지 않고 `manifest.json`을 읽어 만든다. 경로·메서드는 `openapi.yaml`의 `operationId`로 찾는다.
3. 시나리오 고르기: 주소 `?mock=<scenario>`가 먼저, 없으면 `localStorage['dalbit.mock']`, 없으면 `default`.
   - 화면 상태 시험용 공통 시나리오(모든 경로에 적용, manifest에 없어도 된다):
     - `slow`: 기본 응답을 3초 늦게
     - `error`: `error_500.json`(500)
     - `offline`: 네트워크 오류(`HttpResponse.error()`)
     - `empty`: 목록류는 `*_empty.json`이 있으면 그것
     - `ratelimit`: POST는 `error_429.json`(429, `Retry-After: 120`)
     - `unauth`: 직원 경로는 `error_401.json`(401)
   - `cron_401`: `getOpsStatus` 전용. 예약 호출 6건 중 0건 성공(`cron_http`)과 `purge_failed`로 운영 화면의 경고 줄을 본다.
   - `closed_send`: `createReport` 전용. 접수 중지 구역의 409(`error_409_closed.json`)로 접수 폼의 안내·번역 문구를 본다.
   - `mail`: 회신 메일 켜짐. 새 파일 없이 핸들러가 기본 응답을 고친다(공개 설정 `features.reply_email=true`, 이메일을 실은 접수는 `reply_mail=true`, 직원 상세 `reply_mail={sent:1,pending:0,failed:0}`). 기본 목은 그대로 꺼짐이다.
4. 메모리 상태: 변경 API(`ackReport`, `resolveReport`, `undoReportAction`, `reassignReport`, `maskReportText`, `approveReply`, `escalateReport`, `hideReport`, `demoAgeReport`)는 메모리의 민원을 바꾸고 `report_detail.json` 모양으로 돌려준다. 이어지는 `listReports`·`getReport`·`getPublicReport`가 바뀐 상태를 보여 준다. 그래서 목만으로 접수 → 열람 → 조치 → 회신 → 내 민원 화면 회신 도착까지 한 번에 돈다.
   - `createReport` 뒤 `getPublicReport`는 `public_report_received.json`, `approveReply` 뒤에는 `public_report_replied.json` 모양.
   - `demoAgeReport`: minutes=1441이면 그 건만 `status=escalated`, 0이면 처음 상태로.
5. 지연: 기본 응답에 80\~200ms 무작위 지연(실제 배포 p95 목표 300ms 안쪽을 흉내).
6. 쿠키·헤더: 목은 `X-Requested-With: dalbit-web`이 없는 직원 POST에 403을 돌려준다(실서버와 같은 규칙을 목에서 먼저 지킨다). `Idempotency-Key`가 같으면 같은 접수번호를 돌려준다.
7. 목이 켜져 있으면 화면 위에 작은 띠 "목 자료"를 보인다(운영 빌드에서는 목 코드가 번들에 들어가지 않게 동적 import).

## 파일 목록
| 파일 | 스키마 | 쓰는 곳 |
|---|---|---|
| health.json | Health | 상태 |
| public_config.json | PublicConfig | 민원인 화면 공통 |
| public_zone.json / error_404_qr.json | PublicZone / Error | `/r/[token]` |
| create_report_201.json / create_report_201_emergency.json | CreateReportResponse | 접수증(긴급 안내 포함) |
| error_422_text.json / error_429.json | Error | 입력 오류, 속도 제한 |
| public_report_received.json / _replied.json / _escalated.json | PublicReportStatus | `/s/[code]` |
| error_404.json | Error | 없는 민원·틀린 토큰 |
| public_signal.json | PublicSignal | 공개 신호(18\~02시 9칸) |
| public_signal_noforecast.json | PublicSignal | 공개 신호, 01\~02시 인구 예측 없음(회색 칸 시험용)(`?mock=noforecast`) |
| data_sources.json | DataSourceList | `/about/data` |
| me_merchant.json / me_duty.json / me_ops.json | Me | 역할별 화면 |
| error_401.json / error_403.json / error_409.json / error_500.json | Error | 공통 오류 |
| reports_list.json / reports_list_empty.json | ReportList | `/m`, `/ops` |
| report_detail.json | ReportDetail | 상세 |
| reply_draft.json / reply_draft_template.json | ReplyDraft | 초안(AI / 기본 문안) |
| error_422_reply.json | Error | 회신 검사 걸림 |
| notifications.json | NotificationList | 알림 |
| areas.json | AreaList | 지도(성수카페거리 경계는 실제 영역 파일 좌표) |
| signals_board.json / signals_whatif.json | SignalBoard | 신호(15시 고정 / 가정값) |
| signals_compare.json | SignalCompare | 예보 대 실제 |
| actions_empty.json / actions_preview.json / action_done.json | ActionList / Action | 오늘 할 일 |
| metrics_summary.json | MetricsSummary | 운영 지표(합성 120건 포함 표시) |
| ops_status.json | OpsStatus | 시스템 상태 |
| demo_reset.json / demo_device.json | DemoResetResult / DemoDeviceResult | 시연 단추 |
| period_report.json | PeriodReport | 기간 리포트(`?mock=enabled`, 기본은 404 = 스위치 꺼짐) |
| sandbox_start.json / sandbox_replied.json | SandboxState | `/try` 체험(`?mock=enabled`, 기본은 404) |
