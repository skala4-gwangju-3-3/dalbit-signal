// 접수 화면과 접수 중지 화면이 같이 쓰는 '위급하면 112·119' 안내. 한국어가 아니면 번역 사전의 낱말로 짠다.
export function safety(prefix = "위급하면", suffix = "에 먼저 전화하세요") {
  return (
    <p className="safety">
      {prefix}{" "}
      <span className="calls">
        <a href="tel:112">112</a> <a href="tel:119">119</a>
        {suffix}
      </span>
    </p>
  );
}
// Public이 이미 고른 언어의 번역 함수(t)로 짠다. 번역 사전이 오기 전이나 한국어에서는 한국어 안내다.
export const wordsNotice = (t: (s: string) => string) =>
  t("위급하면") === "위급하면" ? safety() : safety(t("위급하면"), `\u00a0${t("먼저 신고하세요")}`);
export const notice = (language: string, t: (s: string) => string) =>
  language === "ko"
    ? safety()
    : safety(t("위급하면"), `\u00a0${t("먼저 신고하세요")}`);
