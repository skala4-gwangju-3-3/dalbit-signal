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
  <title>달빛신호등 · 오늘 밤 신호와 주민 신고 회신</title>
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
            <p><span>서울 열린데이터로 오늘 밤 상권별 불편 위험을 미리 알리고,</span> <span>주민 신고는 가게와 상인회 당번이 받아 조치하고 답합니다.</span></p>
            <small lang="en">Tonight's nuisance-risk signal for Seoul night streets, and resident reports answered by shops and the merchants' duty team.</small>
            <ol>
              <li><span class="unit">오후 3시,</span> 오늘 밤 <span class="unit">신호 예보를 고정합니다</span></li>
              <li><span class="unit">예보가 노랑·빨강이면</span> 가게에 <span class="unit">장사 전 할 일이 갑니다</span></li>
              <li>주민 신고는 AI가 분류하고, 당번이 확인해 답합니다</li>
            </ol>
            <nav>
              <a class="start" href="/signal">오늘 밤 신호 보기 <span aria-hidden="true">→</span></a>
              <a class="try" href="/try">신고부터 회신까지 체험 <span aria-hidden="true">→</span></a>
              <a class="try guest" style="flex-wrap:wrap;row-gap:2px" href="/guest"><span>역할 골라 둘러보기 <span aria-hidden="true">→</span></span> <small>주민·가게·당번·운영·자치구 · 로그인 없이</small></a>
              <a href="/about/data">데이터 출처</a>
            </nav>
          </div>
          <figure>
            <img class="phone" src="/report.webp" width="780" height="1040" loading="lazy" alt="성수카페거리 2구역 주민 신고 화면과 24시간 이내 회신 안내">
            <img class="board" src="/signal.webp" width="712" height="344" loading="lazy" alt="5개 상권의 저녁 6시부터 새벽 2시까지 시간별 신호, 12월 17일 밤 실제 계산값">
            <figcaption>화면 예시 · 주민 신고와 <span class="unit">12월 17일 밤 실제 신호</span></figcaption>
          </figure>
        </div>
      </div>
    </header>
  </main>
</body>
</html>`,
    { headers: { "Content-Type": "text/html; charset=utf-8" } },
  );
}
