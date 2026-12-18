import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, expect, test } from "vitest";
import { Toasts } from "./toasts";
import { clearToasts, toast } from "@/lib/toast";

afterEach(clearToasts);

test("알림창 상자는 항상 있고 aria-live=polite 하나만 둔다", () => {
  const empty = renderToStaticMarkup(<Toasts />);
  expect(empty).toContain('aria-live="polite"');
  expect(empty.match(/aria-live/g)).toHaveLength(1);
});

test("긴급만 빨강 점, 4개째부터는 '외 N건'", () => {
  toast("가", { id: "a", urgent: true });
  toast("나", { id: "b" });
  toast("다", { id: "c" });
  toast("라", { id: "d" });
  toast("마", { id: "e" });
  const html = renderToStaticMarkup(<Toasts />);
  expect(html.match(/toast-dot/g)).toHaveLength(1);
  expect(html).toContain("외 2건");
  expect(html).not.toContain("마</");
  expect(html).toContain('aria-label="알림 닫기"');
});
