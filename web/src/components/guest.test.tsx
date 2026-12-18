import { expect, test, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import fixtures from "../mocks/fixtures.json";
import { api, Problem } from "../lib/api/client";
import type { S } from "../lib/labels";
import { Staff } from "./staff";
import { Detail } from "./detail";
import { markRead } from "./alerts";
import { ErrorState } from "./ui";

vi.mock("next/navigation", () => ({ usePathname: () => "/ops" }));
const push = vi.hoisted(() => vi.fn(() => null));
vi.mock("next/dynamic", () => ({ default: () => push }));

function render(readOnly: boolean, forbidden = false) {
  const client = new QueryClient();
  const files = fixtures.files as Record<string, unknown>;
  const me = files["me_ops.json"] as S["Me"];
  const report = files["report_detail.json"] as S["ReportDetail"];
  client.setQueryData(["me"], { ...me, read_only: readOnly });
  client.setQueryData(["detail", report.id], report);
  const html = renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <Staff allow={["ops"]}>
        {(user) =>
          forbidden ? (
            <ErrorState error={new Problem(403)} />
          ) : (
            <Detail id={report.id} me={user} />
          )
        }
      </Staff>
    </QueryClientProvider>,
  );
  client.clear();
  return html;
}

test("둘러보기 띠와 비활성 처리 버튼은 직원 화면에 영향을 주지 않는다", () => {
  push.mockClear();
  const guest = render(true);
  expect(guest).toContain("데모 체험");
  expect(guest).toContain("운영 화면");
  expect(guest).toContain("처리·회신은 직원만 할 수 있어요");
  expect(guest).toContain("역할 바꾸기");
  expect(guest).not.toContain("둘러보기(보기 전용)</span>");
  expect(guest).toContain("처음으로");
  expect(push).not.toHaveBeenCalled();
  for (const name of [
    "알림 켜기",
    "시험 알림",
    "열람 확인",
    "분류 고치기",
    "개인정보 가리기",
    "민원 숨기기",
    "지자체 이관하기",
    "초안 만들기",
    "회신 승인",
  ]) {
    const button = guest.match(
      new RegExp(`<button[^>]*>${name}</button>`),
    )?.[0];
    expect(button).toContain(' disabled=""');
    expect(button).toContain('aria-disabled="true"');
    expect(button).toContain('title="보기 전용"');
  }
  const staff = render(false);
  expect(push).toHaveBeenCalledOnce();
  expect(staff).not.toContain("데모 체험");
  expect(staff).toContain("로그아웃");
  expect(staff).toMatch(/<button(?![^>]*disabled)[^>]*>열람 확인<\/button>/);
});

test("알림을 열어도 둘러보기는 읽음 요청을 보내지 않는다", async () => {
  const post = vi.spyOn(api, "POST").mockRejectedValue(new Error("전송"));
  try {
    await markRead({ read_only: true }, 3);
    expect(post).not.toHaveBeenCalled();
    await expect(markRead({ read_only: false }, 3)).rejects.toThrow("전송");
    expect(post).toHaveBeenCalledOnce();
  } finally {
    post.mockRestore();
  }
});

test("403은 둘러보기에서만 오류 상자 대신 안내로 표시한다", () => {
  const guest = render(true, true);
  expect(guest.replace(/<[^>]*>/g, "")).toContain(
    "둘러보기는 보기만 할 수 있어요. 처리·회신 버튼은 직원 로그인 뒤 쓸 수 있어요.",
  );
  expect(guest).not.toContain('role="alert"');
  expect(render(false, true)).toContain("이 화면을 볼 권한이 없습니다");
});
