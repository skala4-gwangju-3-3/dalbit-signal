// 카카오 지도 JS 키는 등록한 도메인에서만 동작한다. 지도를 열어도 되는 출처를 화면에서도 같이 막아,
// 등록되지 않은 주소에서 SDK 오류를 겪지 않게 한다.
// 기본값은 로컬 3000번과 운영 주소이고, NEXT_PUBLIC_KAKAO_ORIGINS(쉼표 구분)로 출처를 더할 수 있다.
// 시험을 3000이 아닌 포트로 돌릴 때 쓴다. 카카오 개발자 콘솔의 등록 도메인은 별개이므로 그쪽도 맞춰야 실제 지도가 뜬다.
const defaults = ["http://localhost:3000", "https://dalbit-signal.vercel.app"];

export function kakaoOrigins(extra: string | undefined) {
  const added = (extra ?? "").split(",").flatMap((item) => {
    try {
      const url = new URL(item.trim());
      return url.protocol === "http:" || url.protocol === "https:" ? [url.origin] : [];
    } catch {
      return [];
    }
  });
  return [...new Set([...defaults, ...added])];
}

export function kakaoOriginAllowed(origin: string, extra: string | undefined) {
  return kakaoOrigins(extra).includes(origin);
}
