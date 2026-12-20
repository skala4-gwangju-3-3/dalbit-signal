// 홈(/)은 src/app/route.ts가 만드는 정적 HTML이다. 요청마다 달라지는 nonce가 없으므로
// 인라인 스크립트와 Next 번들(hydration)은 둘 수 없고, public/의 같은 출처 정적 파일만 쓴다.
export function homeScriptIssues(html) {
  const issues = [];
  for (const [, attrs, body] of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)) {
    const src = /\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))/i.exec(attrs);
    const url = src && (src[1] ?? src[2] ?? src[3]);
    if (!url) issues.push("인라인 스크립트 " + body.trim().slice(0, 40));
    else if (!/^\/(?!\/)/.test(url)) issues.push("외부 스크립트 " + url);
    else if (url.startsWith("/_next/")) issues.push("Next 번들 " + url);
  }
  return issues;
}
