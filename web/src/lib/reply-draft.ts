// 직원이 쓰던 회신 글을 민원별로 이 탭의 sessionStorage에 둔다.
// 세션이 끊겨(401) 로그인 화면으로 갔다가 돌아오거나 다른 민원을 보고 와도 글이 남게 하려는 것이다.
// 회신 글에는 민원인 개인정보가 섞일 수 있어 localStorage(브라우저를 닫아도 남음)는 쓰지 않는다.
// sessionStorage는 탭을 닫으면 사라지고, 로그인 화면 이동처럼 같은 탭 안의 이동에서는 유지된다.
// 서버로는 보내지 않는다. 보낸 뒤와 로그아웃 때 지운다.
const prefix = "dalbit.reply-draft.";
export type ReplyDraft = { text: string; text_ko: string };

function store() {
  try {
    return typeof sessionStorage === "undefined" ? undefined : sessionStorage;
  } catch {
    return undefined;
  }
}

export function rememberReplyDraft(id: string, draft: ReplyDraft) {
  try {
    if (!draft.text && !draft.text_ko) store()?.removeItem(prefix + id);
    else store()?.setItem(prefix + id, JSON.stringify(draft));
  } catch {
    // 저장 공간이 없거나 막혀 있어도 글쓰기는 계속된다.
  }
}

export function restoreReplyDraft(id: string): ReplyDraft | undefined {
  try {
    const value = JSON.parse(store()?.getItem(prefix + id) ?? "null");
    return typeof value?.text === "string" && typeof value?.text_ko === "string"
      ? { text: value.text, text_ko: value.text_ko }
      : undefined;
  } catch {
    return undefined;
  }
}

export function forgetReplyDraft(id: string) {
  try {
    store()?.removeItem(prefix + id);
  } catch {
    // 지우지 못해도 보내기는 끝났다.
  }
}

export function clearReplyDrafts() {
  try {
    const s = store();
    if (!s) return;
    const keys = Array.from({ length: s.length }, (_, i) => s.key(i) ?? "");
    keys.filter((k) => k.startsWith(prefix)).forEach((k) => s.removeItem(k));
  } catch {
    // 위와 같다.
  }
}
