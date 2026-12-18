# 달빛신호등 웹

Node 22, npm, Next.js 16.5.2 App Router, React 19, TypeScript 5.9.3. 명령은 `dalbit-app/web/`에서 실행합니다. 계약 원본은 `../contracts/`입니다.

## 처음 실행

1. `npm ci` — 로컬 Pretendard 가변 글꼴과 타입 검사에 필요한 목 자료를 준비합니다.
2. `npm run dev` — 브라우저 MSW를 켜고 `http://localhost:3000`에서 개발합니다. 화면 위에 ‘목 자료’가 표시됩니다. 실제 계정 정보나 실제 신고를 입력하지 마세요.
3. `http://localhost:3000/r/h3Nc8sYd1QeK6uWa`에서 신고 → 접수증 → 내 신고를 엽니다. 같은 브라우저의 다른 탭에서 `/m` → 첫 신고 → 열람 → 조치 완료 → 정리함 → 초안 만들기 → 수정 → 승인 → 확인합니다. 내 신고 탭으로 돌아가 회신을 봅니다. 목의 변경 상태는 같은 출처 브라우저 저장소에서만 공유됩니다. 새 브라우저 컨텍스트에서 초기 상태로 시작합니다.
4. 가게 `/m?mock=merchant`, 운영(지자체 이관 포함) `/ops`, 지자체 이관 목록 `/ops?status=escalated`, 신호 `/ops/signal`, 시스템 `/ops/system`, QR `/ops/print/qr`, 출처 `/about/data`, 체험 `/try?mock=enabled`, 개발용 부품 `/_dev/components`.

## 실제 API와 빌드

- 전환 변수는 `NEXT_PUBLIC_API_MOCKING` 하나입니다. `on`만 목, 미설정 또는 `off`는 실제 API입니다. 브라우저 번들에 빌드할 때 고정되므로 바꾸면 서버를 다시 시작하거나 다시 빌드합니다.
- `npm run dev:api`는 목을 끄고 `/api/*`를 `http://127.0.0.1:8000/api/*`로 전달합니다. 별도 FastAPI가 필요합니다. 로그인은 HttpOnly 쿠키를 씁니다. 모드 전환 시 기존 목 탭은 닫고 새로 여세요.
- `npm run build && npm start`는 기본적으로 목 없는 웹 빌드입니다. 실제 서비스에서는 같은 출처 `/api/*`를 FastAPI에 연결합니다. `next start`만으로는 API를 제공하지 않습니다. 개발용 rewrite는 운영에 적용하지 않습니다.
- `NEXT_PUBLIC_API_MOCKING=on npm run build && npm start`는 로컬 시연용 목 빌드입니다. **배포하지 마세요.** `npm run e2e`도 이 빌드를 만드므로 끝난 뒤 실제 연동 전에 반드시 목 없이 다시 빌드하세요.
- 카카오맵은 `NEXT_PUBLIC_KAKAO_MAP_JS_KEY`를 빌드 전에 설정합니다. 등록된 출처는 `http://localhost:3000`, `https://dalbit-signal.vercel.app`입니다. 키 없음·스위치 꺼짐·다른 출처·SDK 오류·5초 지연이면 구역 목록을 사용합니다. CSP는 강제 적용합니다(`src/proxy.ts`가 요청마다 nonce를 만들어 `Content-Security-Policy` 헤더에 넣습니다). 서버 비밀값은 웹에 넣지 마세요.
- `public/fonts`, `public/mockServiceWorker.js`, `src/mocks/fixtures.json`은 생성물입니다. 목을 끈 빌드는 워커와 예시 데이터를 제거합니다.

## 목 상태 확인

주소 `?mock=` → `localStorage`의 `dalbit.mock` → 기본값 순서입니다. 이미 쿼리가 있는 내 신고 주소는 `&mock=`을 씁니다. `scripts/mock.mjs`는 OpenAPI operationId, 메서드, 경로, 허용 역할과 `mock/manifest.json`을 연결합니다. 공통 `slow`, `error`, `offline`, `empty`, `denied`, 직원 `unauth`, POST `ratelimit`을 지원합니다. 목록이 없는 화면은 빈 상태 대신 해당 입력·중단 안내를 씁니다.

- 신고: `invalid_qr`, `closed`, `too_long`, `emergency`, `offline_send`, `error_send`. 전송만 실패시키는 두 상태에서는 같은 글을 유지하고 시나리오를 해제해 재시도합니다.
- 내 신고: `not_found`, `replied`, `escalated`. 로그인: `wrong_password`.
- 처리: `merchant`, `duty`, `conflict`, `ai_fallback`, `rejected`, `forbidden`. 운영: `ops`, `gu`, `large`(200건), `many`(1,001건), `long`(긴 이름·글). 신호: `stale`, `replay`, `disabled`.
- 목의 시각·신고·인증·AI·수치는 계약 예시이며 실제 통계가 아닙니다. 모의 서비스 워커는 오프라인 서비스나 푸시용이 아닙니다.

## 검증

- `npm run gen:api` — `src/lib/api/schema.d.ts` 갱신. postgen은 브라우저 타입과 무관한 내부 서명 설명 주석만 제거합니다.
- `npm run lint && npm run typecheck && npm run test && npm run build && npm run analyze` — Vitest와 실제 번들 검사. Next의 route-bundle-stats에 나오는 첫 로드 청크를 개별 gzip(레벨 9)하여 합산합니다.
- `npx playwright install chromium` 후 3000번을 비우고 `npm run e2e` — E01\~E20, 화면 상태, axe, 느린 4G, 긴 글 등. `test-results/screens/`에 390·1440 캡처를 남깁니다. 키 없이 시험합니다.
- `npm run check:dev` — 개발용 부품 및 브라우저 컨텍스트에서 SDK 요청을 가로채는 오류·시간 초과 시험입니다. 실제 지도 성공 시험은 아닙니다.
- `npm run perf` — 3123번에서 목 코드 없는 웹 + Playwright가 로컬 API만 Node MSW로 연결한 시험입니다. 외부 API 또는 운영 측정이 아닙니다. 느린 4G(지연 150ms, 수신 1.6Mbps, 송신 0.75Mbps), 캐시 끔, 너비 390·1440, Layout Instability / LCP 관찰값을 출력합니다.
- 세 브라우저 명령은 빌드 폴더를 공유하므로 한 번에 하나씩 실행합니다.
- `BASE_URL=<통합 시험 주소> npm run e2e:deployed`는 로컬 서버를 띄우지 않는 E01\~E12 진입점입니다. 현재 시나리오는 목의 고정 번호·날짜·역할·상태에 의존합니다. 실서버에서는 테스트 계정 세션, 격리된 시연 데이터, 실제 응답에서 번호를 얻는 단언과 오류 유도 절차가 필요합니다. 운영 주소를 대상으로 그대로 실행하지 마세요. 배포·실기기·Lighthouse 검증은 별도로 진행합니다.
