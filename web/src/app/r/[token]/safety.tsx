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
export const notice = (language: string, t: (s: string) => string) =>
  language === "ko"
    ? safety()
    : safety(t("위급하면"), `\u00a0${t("먼저 신고하세요")}`);
