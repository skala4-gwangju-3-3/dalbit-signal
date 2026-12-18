import { Problem } from "@/lib/api/client";
import { Button } from "@/components/ui";

// 막다른 길이 되지 않게: 오류 안내 + 처음 화면 링크. 문의 번호는 작은 회색 글씨로만.
export function DeadEnd({
  error,
  children,
  retry,
}: {
  error: unknown;
  children: string;
  retry?: () => void;
}) {
  const id = error instanceof Problem ? error.info?.request_id : undefined;
  return (
    <div className="stack">
      <div role="alert" className="problem stack">
        <strong>{children}</strong>
        {retry && <Button onClick={retry}>다시 시도</Button>}
      </div>
      {/* / serves a standalone HTML document, not an App Router page. */}
      {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
      <a className="foot" href="/">← 처음 화면으로</a>
      {id && <small style={{ color: "var(--muted)" }}>문의 시 알려 주세요: {id}</small>}
    </div>
  );
}
