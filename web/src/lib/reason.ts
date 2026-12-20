export const reason = {
  required: "필수 항목입니다",
  too_long: "500자 안으로 써 주세요",
  too_short: "조금 더 길게 써 주세요",
  empty: "내용을 써 주세요",
  invalid_value: "입력한 값을 확인해 주세요",
  contains_phone: "전화번호가 들어 있습니다",
  contains_address: "주소가 들어 있습니다",
  contains_money: "금액이 들어 있습니다",
  contains_promise: "보상 약속이 들어 있습니다",
  contains_link: "링크가 들어 있습니다",
  contains_pii: "개인정보가 들어 있습니다",
};

// 글자 수 한도 안내. 한도(500)는 서버 설정(cfg.text_max)이라 문구의 500을 설정값으로 바꿔 쓴다.
// 번역 사전(messages.ts)의 모든 언어 문구가 500을 담고 있어 같은 방식으로 바뀐다.
export function tooLong(t: (key: string) => string, max: number) {
  return t("500자 안으로 써 주세요").replace("500", String(max));
}
