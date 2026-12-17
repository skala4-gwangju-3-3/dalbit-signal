// A static document needs no hydration scripts or request-specific CSP nonce.
export const dynamic = "force-static";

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
  <title>달빛신호등 · 우리 동네 밤 불편 신고</title>
  <link rel="icon" href="/icon.svg">
  <link rel="manifest" href="/manifest.webmanifest">
  <link rel="apple-touch-icon" href="/apple-touch-icon.png">
  <link rel="stylesheet" href="/tokens.css">
  <link rel="stylesheet" href="/fonts/pretendardvariable-dynamic-subset.css">
  <link rel="stylesheet" href="/home.css">
</head>
<body>
  ${mock ? '<div class="mock" role="note">목 자료</div>' : ""}
  <main>
    <header>
      <div class="inner">
        <div class="mast">
          <div class="sign"><img src="/mark.svg" width="20" height="32" alt=""><span><span class="moon">달빛</span>신호등</span></div>
          <a href="/login">직원 로그인</a>
        </div>
        <div class="intro">
          <div>
            <h1><span class="moon">달빛</span>신호등</h1>
            <p>주민이 골목에서 겪은 불편을 신고하면<br>가게와 상인회 당번이 조치하고 답을 드립니다.</p>
            <a class="start" href="/try">셀프 체험 <span aria-hidden="true">→</span></a>
          </div>
          <figure>
            <img class="phone" src="/report.webp" width="780" height="1040" loading="lazy" alt="성수카페거리 2구역 주민 신고 화면과 24시간 이내 회신 안내">
            <img class="board" src="/signal.webp" width="712" height="337" loading="lazy" alt="성수카페거리 네 구역의 저녁 6시부터 새벽 2시까지 시간별 신호와 점수">
            <figcaption>화면 예시 · 주민 신고와 오늘 밤 신호</figcaption>
          </figure>
        </div>
      </div>
    </header>
    <div class="inner">
      <section class="flow">
        <h2>신고부터 회신까지</h2>
        <ol>
          <li><b>01</b>주민 QR 신고<small>안내판을 찍고 불편을 적어요.</small></li>
          <li><b>02</b>AI 분류<small>신고 유형과 긴급도를 나눠요.</small></li>
          <li><b>03</b>가게·당번 조치<small>현장을 확인하고 조치해요.</small></li>
          <li><b>04</b>24시간 안 회신<small>당번이 처리 결과를 알려요.</small></li>
        </ol>
        <small>회신 기한은 팀이 제안한 기준입니다.</small>
      </section>
      <section class="signal">
        <div>
          <h2>오늘 밤 신호</h2>
          <p>구역과 시간대별로 민원이 생길 가능성을 세 단계로 보여 줍니다.</p>
        </div>
        <ul aria-label="신호 단계">
          <li>빨강 · 높음</li><li>노랑 · 중간</li><li>초록 · 낮음</li>
        </ul>
      </section>
      <footer>
        <a href="/about/data">데이터 출처·개인정보</a>
      </footer>
    </div>
  </main>
</body>
</html>`,
    { headers: { "Content-Type": "text/html; charset=utf-8" } },
  );
}
