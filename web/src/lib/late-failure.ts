import { Problem } from "@/lib/api/client";

// 창을 닫은 뒤 난 실패를 알리는 토스트 문구. 브라우저 원문(예: "Failed to fetch")은 붙이지 않고,
// 서버·네트워크 오류(Problem)면 그 문구를, 그 밖이면 연결 확인 문구를 쓴다.
export const lateFailureToast = (what: string, e: unknown) =>
  `${what || "저장"}: 저장하지 못했어요. ${e instanceof Problem ? e.message : "인터넷 연결을 확인해 주세요"}`;
