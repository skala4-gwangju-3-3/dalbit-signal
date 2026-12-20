import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
// A static document needs no hydration scripts or request-specific CSP nonce.
export const dynamic = "force-static";

// /device/* 그림은 파일 이름이 그대로라 1일+7일 캐시가 걸린다(next.config.ts).
// 주소에 파일 내용 해시를 붙여, 그림을 바꾸면 이 정적 HTML을 다시 빌드할 때 주소도 함께 바뀌게 한다.
// 이 라우트는 빌드 때 한 번만 실행되므로 요청마다 파일을 읽지 않는다.
function versioned(path: string) {
  try {
    return `${path}?v=${createHash("sha256").update(readFileSync("public" + path)).digest("hex").slice(0, 8)}`;
  } catch {
    return path;
  }
}

const previews = [
  {
    label: "민원 위험도",
    tablet: "forecast",
    wideAlt: "성수카페거리 오후 3시 예보와 구역별 점수 계산 근거",
    phone: "signal",
    alt: "달빛야장 시간대별 신호표",
    caption: "오후 3시 예보로 오늘 밤 주의할 구역을 살펴요",
  },
  {
    label: "QR 민원 접수",
    tablet: "ops",
    wideAlt: "성수카페거리 운영 지도와 접수한 민원 목록",
    phone: "report",
    alt: "골목 QR로 연 소음 민원 입력 화면",
    caption: "QR로 접수한 가상 민원을 구역별로 모아 봐요",
  },
  {
    label: "상생지원단 회신",
    tablet: "detail",
    wideAlt: "상생지원단이 열어 본 소음 민원 상세 화면",
    phone: "duty",
    alt: "상생지원단의 회신 글과 회신 승인 버튼",
    caption: "직원 계정·전화번호 없이 ‘내 민원’ 주소로 회신을 볼 수 있고, 메일을 적으면 메일로도 받아요.",
  },
];

const areas = [
  ["건대맛의거리", "건대입구역"],
  ["사당오락달빛야장", "사당역"],
  ["사당1동먹자골목", "사당역"],
  ["세로수길", "가로수길"],
  ["창동역상점가", "창동"],
  ["상봉먹자골목", "평소 패턴만 표시"],
];

function frames(wide: boolean) {
  const size = wide ? 'width="1400" height="875"' : 'width="390" height="844"';
  // 태블릿 그림은 1400px 한 장, 휴대폰은 390px(1x)·585px(2x 이상)만 내려받는다. 화면에는 둘 다 그보다 작게 나온다.
  return previews.map((step, index) => {
    const path = `/device/${wide ? step.tablet : step.phone}`;
    const first = wide
      ? versioned(`${path}-small.webp`)
      : `${versioned(`${path}-small.webp`)}" srcset="${versioned(`${path}-med.webp`)} 2x`;
    const source = index === 0
      ? `src="${first}" loading="eager" fetchpriority="high"`
      : `data-src="${versioned(`${path}-${wide ? "small" : "med"}.webp`)}" aria-hidden="true"`;
    return `<img ${source} ${size} decoding="async" alt="${wide ? step.wideAlt : step.alt}">`;
  }).join("");
}

export function GET() {
  const mock = process.env.NEXT_PUBLIC_API_MOCKING === "on";
  return new Response(
    `<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="theme-color" content="#f7f8fa">
  <meta name="robots" content="noindex,nofollow">
  <meta name="description" content="서울 야장 주변의 불편 예보와 QR 민원 접수, 상생지원단 회신을 직접 체험하는 시연 서비스">
  <title>달빛신호등 · 서울 야장 주변의 불편 예보와 민원 회신</title>
  <link rel="icon" href="/icon.svg">
  <link rel="manifest" href="/manifest.webmanifest">
  <link rel="apple-touch-icon" href="/apple-touch-icon.png">
  <link rel="preload" as="image" href="${versioned("/device/forecast-small.webp")}" type="image/webp" fetchpriority="high">
  <link rel="stylesheet" href="/tokens.css?v=0619">
  <link rel="stylesheet" href="/fonts/pretendardvariable-dynamic-subset.css">
  <link rel="stylesheet" href="/home.css?v=0620">
  <link rel="stylesheet" href="/guide.css?v=0619">
  <link rel="stylesheet" href="/home-device.css?v=0619">
  <script defer src="/home-device.js?v=0619"></script>
  <style>.top .demo .short{display:none}@media (width < 720px){.top .demo .long{display:none}.top .demo .short{display:inline}}</style>
</head>
<body>
  ${mock ? '<div class="mock" role="note">목 자료</div>' : ""}
  <header class="top">
    <div class="inner bar">
      <div class="sign"><img src="/mark.svg" width="24" height="36" alt=""><span>달빛신호등</span></div>
      <nav aria-label="주요 링크">
        <a href="/signal">민원 위험도</a>
        <a class="demo" href="/guest"><span class="long">화면별로 둘러보기(데모 체험)</span><span class="short">데모 체험</span></a>
        <a class="quiet" href="/login" title="운영진·개발자 전용">직원용 로그인</a>
      </nav>
    </div>
  </header>
  <main>
    <section class="inner hero" aria-labelledby="headline">
      <div class="copy">
        <h1 id="headline">오늘 밤 야장,<br> 어느 골목을 살필까요?</h1>
        <p class="lead"><span>오후 3시, 서울 야장 주변의 불편 위험을 예보해요.</span><br> <span>골목 QR로 소음·쓰레기 민원을 보내면 상생지원단이</span><br> <span>가게와 함께 조치하고 회신해요.</span></p>
        <p class="note">회원가입·직원 계정 없이 바로 둘러보기</p>
        <p class="note-sub" id="note-sub">상생지원단·운영 화면을 골라 봐요 (보기 전용)</p>
        <div class="actions">
          <div>
            <a class="btn primary" href="#howto">사용법 영상 보기</a>
          </div>
          <div>
            <a class="btn" href="/guest" aria-describedby="note-sub">화면별로 둘러보기</a>
          </div>
        </div>
      </div>
      <figure class="shots" aria-label="태블릿과 휴대폰으로 보는 시연 화면">
        <div class="devices">
          <div class="tablet"><div class="screen">${frames(true)}</div></div>
          <div class="phone"><div class="screen">${frames(false)}</div></div>
        </div>
        <div class="device-controls">
          <div class="device-steps" role="group" aria-label="미리보기 단계 선택">
            ${previews.map(({ label }, i) => `<button type="button" disabled aria-label="${i + 1}단계: ${label}"${i === 0 ? ' aria-current="step"' : ""}>${label}</button>`).join("")}
          </div>
          <button type="button" class="device-toggle" disabled aria-label="미리보기 일시정지" title="미리보기 일시정지">
            <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
              <path class="pause" d="M3 2h3.5v12H3zM9.5 2H13v12H9.5z"/>
              <path class="play" d="M4 1.5 14 8 4 14.5z"/>
            </svg>
          </button>
        </div>
        <figcaption aria-live="off">${previews.map(({ caption }, i) => `<span${i === 0 ? "" : ' aria-hidden="true"'}>${caption}</span>`).join("")}</figcaption>
      </figure>
    </section>
    <section class="sources" aria-labelledby="data-h">
      <div class="inner data">
        <div>
          <h2 id="data-h">인구 자료는 어디서 오나요?</h2>
          <p>서울시 실시간 인구 자료를 받는 상권은 성수카페거리, 건대입구역, 사당역, 가로수길, 창동 5곳이에요.</p>
          <p>달빛야장 1기 6곳은 골목별 관측값이 없어 가까운 상권의 자료를 써요. 상봉먹자골목은 가까운 관측 장소가 없어 실시간 신호를 내지 않아요.</p>
          <a href="/about/data">계산 기준과 데이터 출처 보기</a>
        </div>
        <table aria-label="달빛야장 1기 상권별 인구 자료 출처">
          <thead><tr><th scope="col">달빛야장 1기 6곳</th><th scope="col">인구 자료 출처</th></tr></thead>
          <tbody>
            ${areas.map(([a, b]) => `<tr><th scope="row">${a}</th><td>${b}</td></tr>`).join("")}
          </tbody>
        </table>
      </div>
    </section>
    <section id="howto" class="howto" aria-labelledby="howto-h">
      <div class="inner">
        <h2 id="howto-h">사용법 영상</h2>
        <p><span>민원인과 관리자(상생지원단·운영)가</span> <span>쓰는 방법을 나눠 보여 드려요.</span></p>
        <div class="howto-tabs" role="group" aria-label="영상 고르기">
          <button type="button" class="on" aria-pressed="true" data-src="/media/howto-resident.mp4?v=0621" data-poster="/media/howto-resident-poster.jpg?v=0621" data-vtt="/media/howto-resident.vtt">민원인용</button>
          <button type="button" aria-pressed="false" data-src="/media/howto-staff.mp4?v=1219" data-poster="/media/howto-staff-poster.jpg?v=1219" data-vtt="/media/howto-staff.vtt?v=1219">관리자용 <span class="sub">상생지원단·운영</span></button>
        </div>
        <video id="howto-video" src="/media/howto-resident.mp4?v=0621" poster="/media/howto-resident-poster.jpg?v=0621" muted playsinline controls preload="metadata" width="1920" height="1080"><track kind="captions" src="/media/howto-resident.vtt" srclang="ko" label="한국어"></video>
      </div>
    </section>
  </main>
  <footer class="inner foot">
    <p>2026 서울 야간경제 활성화 해커톤 · 불좀켜줄래 팀</p>
    <p>시연용 가상 민원은 실제 가게로 전송되지 않아요.</p>
  </footer>
  <script src="/howto.js?v=0620" defer></script>
  <script src="/guide.js?v=1220" defer></script>
</body>
</html>`,
    { headers: { "Content-Type": "text/html; charset=utf-8" } },
  );
}
