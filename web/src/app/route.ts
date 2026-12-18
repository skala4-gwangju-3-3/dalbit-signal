// A static document needs no hydration scripts or request-specific CSP nonce.
export const dynamic = "force-static";

const roles = [
  { cls: "ops", href: "/guest?role=ops", name: "운영", text: "상권 신호와 모든 민원을 한눈에 봐요." },
  { cls: "res", href: "/try", name: "주민", text: "불편한 점을 써서 보내고 회신을 받아요." },
  { cls: "shop", href: "/guest?role=merchant", name: "가게 사장", text: "받은 민원을 열람하고 오늘 조치를 확인해요." },
  { cls: "duty", href: "/guest?role=duty", name: "처리반", text: "야간 생활민원 처리반이 가게 회신을 승인하고 근무표를 봐요." },
  { cls: "gu", href: "/guest?role=gu", name: "지자체", text: "24시간 안에 회신이 없는 민원을 넘겨받아요." },
];

const flow = [
  { time: "15:00", title: "오늘 밤 신호 예보", text: "상권별 오늘 밤 불편 위험을 초록·노랑·빨강으로 정해 둡니다." },
  { time: "17:00", title: "장사 전 할 일", text: "예보가 노랑·빨강이면 가게에 장사 전 할 일이 갑니다." },
  { time: "18:00~06:00", title: "주민 QR 민원", text: "AI가 분류하고 처리반이 확인합니다." },
  { time: "24시간 안", title: "회신 또는 지자체 이관", text: "가게와 처리반이 회신합니다. 회신하지 못하면 지자체 이관 목록에 올라갑니다." },
];

const areas = [
  ["건대맛의거리", "건대입구역"],
  ["사당오락·사당1동", "사당역"],
  ["세로수길", "가로수길"],
  ["창동상점가", "창동 신경제 중심지"],
];

const dots = '<span class="dots" aria-hidden="true"><i class="g"></i><i class="y"></i><i class="r"></i></span>';

export function GET() {
  const mock = process.env.NEXT_PUBLIC_API_MOCKING === "on";
  return new Response(
    `<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="theme-color" content="#0f1320">
  <meta name="robots" content="noindex,nofollow">
  <title>달빛신호등 · 오늘 밤 신호와 주민 민원 회신</title>
  <link rel="icon" href="/icon.svg">
  <link rel="manifest" href="/manifest.webmanifest">
  <link rel="apple-touch-icon" href="/apple-touch-icon.png">
  <link rel="preload" as="image" href="/device/ops-small.webp" imagesrcset="/device/ops-small.webp 1x, /device/ops.webp 2x" type="image/webp" media="(min-width: 960px)" fetchpriority="high">
  <link rel="stylesheet" href="/tokens.css">
  <link rel="stylesheet" href="/fonts/pretendardvariable-dynamic-subset.css">
  <link rel="stylesheet" href="/home.css">
  <link rel="stylesheet" href="/guide.css">
  <link rel="stylesheet" href="/home-device.css">
  <script defer src="/home-device.js"></script>
</head>
<body>
  ${mock ? '<div class="mock" role="note">목 자료</div>' : ""}
  <header class="top">
    <div class="inner bar">
      <div class="sign"><img src="/mark.svg" width="20" height="32" alt=""><span><span class="moon">달빛</span>신호등</span></div>
      <nav aria-label="주요 링크">
        <a href="/signal">오늘 밤 신호</a>
        <a href="/about/data">데이터 출처</a>
      </nav>
      <a class="quiet" href="/login">직원 로그인</a>
    </div>
  </header>
  <main>
    <section class="hero">
      <div class="hero-grid">
        <div class="copy">
          <p class="eyebrow">2026 서울 야간경제 활성화 해커톤 · 불좀켜줄래 팀</p>
          <h1>오늘 밤 민원, <span class="unit">장사 전에</span> <span class="unit">먼저 봅니다</span></h1>
          <p class="lead">서울 열린데이터로 상권별 불편 위험을 오후 3시에 예보합니다. 주민 QR 민원은 가게와 야간 생활민원 처리반이 받아 24시간 안에 회신하는 것을 목표로 하며, 회신하지 못하면 지자체 이관 목록에 올라갑니다.</p>
          <div class="actions">
            <a class="btn primary" href="/try">3분 둘러보기 <span aria-hidden="true">→</span></a>
            <a class="btn" href="/guest">역할 골라 둘러보기</a>
          </div>
          <p class="note">민원부터 회신까지 직접 해 보기 · 로그인 없이 · 주민·가게·처리반·운영·지자체</p>
        </div>
        <figure class="shots" aria-label="성수카페거리 운영 현황과 주민 민원·회신 과정">
          <div class="devices">
            <picture class="tablet">
              <source media="(width < 960px)" srcset="/device/ops-small.webp">
              <img class="ops" src="/device/ops-small.webp" srcset="/device/ops.webp 2x" width="1400" height="875" loading="eager" fetchpriority="high" decoding="async" alt="운영 현황: 성수카페거리 민원 목록과 구역별 지도, 전체 상권 지표">
            </picture>
            <div class="phone">
              <div class="phone-screen">
                <img src="/device/report-small.webp" srcset="/device/report.webp 2x" width="390" height="844" loading="eager" fetchpriority="high" decoding="async" alt="주민 민원: 성수카페거리 2구역 민원 내용 입력란과 보내기 버튼">
                <img data-src="/device/duty.webp" width="780" height="1688" aria-hidden="true" alt="처리반 민원 처리: 소음 민원 내용과 회신 승인 버튼">
                <img data-src="/device/reply.webp" width="780" height="1688" aria-hidden="true" alt="주민의 내 민원: 처리 단계와 음악 소리를 줄였다는 회신">
              </div>
            </div>
          </div>
          <div class="device-steps" role="group" aria-label="휴대폰 화면 선택">
            <button type="button" aria-label="1단계: 주민 민원" aria-current="step">주민 민원</button>
            <button type="button" aria-label="2단계: 처리반 회신">처리반 회신</button>
            <button type="button" aria-label="3단계: 주민 확인">주민 확인</button>
          </div>
          <figcaption>운영 화면과 주민 민원 화면 · 둘러보기의 가상 민원 자료</figcaption>
        </figure>
      </div>
    </section>

    <section class="band" aria-labelledby="flow-h">
      <div class="inner">
        <h2 id="flow-h">하루 흐름</h2>
        <ol class="flow">
          ${flow
            .map(
              (f) => `<li><div class="when">${dots}<span class="time">${f.time}</span></div><h3>${f.title}</h3><p>${f.text}</p></li>`,
            )
            .join("\n          ")}
        </ol>
      </div>
    </section>

    <section class="band" aria-labelledby="role-h">
      <div class="inner">
        <h2 id="role-h">누가 쓰나요</h2>
        <p class="sub">모두 로그인 없이 바로 열어 볼 수 있습니다.</p>
        <ul class="roles">
          ${roles
            .map(
              (r) => `<li class="${r.cls}"><a href="${r.href}"><span class="name">${r.name}</span><span class="desc">${r.text}</span>${r.cls === "ops" ? '<img class="peek" src="/home-ops.webp" width="1400" height="884" loading="lazy" decoding="async" alt="">' : ""}<span class="open">열어 보기 <span aria-hidden="true">→</span></span></a></li>`,
            )
            .join("\n          ")}
        </ul>
      </div>
    </section>

    <section class="band" aria-labelledby="data-h">
      <div class="inner data">
        <div>
          <h2 id="data-h">상권과 데이터</h2>
          <p>서비스 대상은 서울 달빛야장입니다. 1기 6곳은 2026년 9월에 선정됐습니다.</p>
          <p>서울시 실시간 인구 자료는 주요 121장소에만 있고 1기 상권은 그 밖에 있습니다. 그래서 바로 옆 실시간 상권 5곳의 실제 자료로 신호를 계산합니다. 인구 자료는 5분마다 오고, 신호는 10분마다 다시 계산합니다.</p>
          <p>1기 상권은 아직 QR을 붙이기 전이라 실제 민원이 없습니다. 둘러보기의 민원은 모두 가상 민원(합성 자료)입니다.</p>
          <a class="more" href="/about/data">데이터 출처 자세히 <span aria-hidden="true">→</span></a>
        </div>
        <table>
          <caption>달빛야장 1기와 신호 계산에 쓰는 실시간 상권</caption>
          <thead><tr><th scope="col">달빛야장 1기</th><th scope="col">빌려 쓰는 실시간 상권</th></tr></thead>
          <tbody>
            ${areas.map(([a, b]) => `<tr><th scope="row">${a}</th><td>${b}</td></tr>`).join("\n            ")}
            <tr><th scope="row">상봉</th><td>가까운 곳 없음, 같은 요일 평소 패턴은 설명에만 씀</td></tr>
          </tbody>
        </table>
      </div>
    </section>
  </main>
  <footer>
    <div class="inner foot">
      <p>2026 서울 야간경제 활성화 해커톤 · 불좀켜줄래 팀</p>
      <nav aria-label="바닥 링크">
        <a href="https://github.com/skala4-gwangju-3-3/dalbit-signal" rel="noopener">공개 저장소</a>
        <a href="/about/data">데이터 출처·개인정보</a>
      </nav>
    </div>
  </footer>
  <script src="/guide.js" defer></script>
</body>
</html>`,
    { headers: { "Content-Type": "text/html; charset=utf-8" } },
  );
}
