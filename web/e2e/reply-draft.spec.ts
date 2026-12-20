import { test, expect, type Page } from "@playwright/test";
const button = (p: Page, name: string) => p.getByRole("button", { name, exact: true });
async function openReady(p: Page) {
  await p.goto("/m");
  await p.locator("article .record").filter({ hasText: "SS2-K7QM" }).click();
  await button(p, "열람 확인").click();
  await button(p, "조치 완료").click();
  await button(p, "정리함").click();
  await expect(p.getByRole("dialog")).toHaveCount(0);
  await button(p, "초안 만들기").click();
  await expect(p.getByLabel("회신 글")).not.toHaveValue("");
}

test("QF-06 쓰던 회신 글은 로그인 화면에 다녀와도, 새로고침해도 남고 보낸 뒤에 지워진다", async ({ page: p }) => {
  await openReady(p);
  const box = p.getByLabel("회신 글");
  await box.fill("직접 쓰던 회신입니다. 확인 중이에요.");
  const url = p.url();
  // 세션이 끊기면 앱은 /login?next=…로 보낸다. 같은 탭 안의 이동이므로 sessionStorage는 남는다.
  await p.goto("/login?next=" + encodeURIComponent(new URL(url).pathname + new URL(url).search));
  await p.goto(url);
  await expect(p.getByLabel("회신 글")).toHaveValue("직접 쓰던 회신입니다. 확인 중이에요.");
  await expect(p.getByText("쓰던 회신 글을 이어서 불러왔어요")).toBeVisible();
  expect(await p.evaluate(() => localStorage.length === 0 || ![...Object.keys(localStorage)].some((k) => k.includes("reply-draft")))).toBe(true);

  await button(p, "회신 승인").click();
  await p.getByRole("dialog").getByRole("button", { name: "회신 승인" }).click();
  await expect(p.getByRole("dialog")).toHaveCount(0);
  expect(await p.evaluate(() => Object.keys(sessionStorage).filter((k) => k.includes("reply-draft")))).toEqual([]);
});

test("QF-06 글은 민원마다 따로 보관되고, 다른 탭(새 세션)에는 보이지 않는다", async ({ page: p, browser }) => {
  await openReady(p);
  await p.getByLabel("회신 글").fill("이 민원에만 쓴 글입니다.");
  expect(await p.evaluate(() => Object.keys(sessionStorage).filter((k) => k.includes("reply-draft")).length)).toBe(1);
  const other = await (await browser.newContext()).newPage();
  await other.goto("/m");
  expect(await other.evaluate(() => Object.keys(sessionStorage).filter((k) => k.includes("reply-draft")))).toEqual([]);
});

test("B-04 외국어 민원: 한국어 회신만 고쳐도 서버 초안의 회신 글이 남는다", async ({ page: p }) => {
  await p.goto("/m?mock=foreign");
  const first = p.locator("article .record").filter({ hasText: "SS2-K7QM" });
  await first.click();
  await expect(p.getByLabel("회신 글")).toHaveValue("Hello, we are checking.");
  await p.getByLabel("한국어 회신").fill("고쳐 쓴 한국어 회신");
  // 다른 민원을 보고 돌아오면 상세가 다시 마운트된다.
  await button(p, "목록으로").click();
  await first.click();
  await expect(p.getByLabel("한국어 회신")).toHaveValue("고쳐 쓴 한국어 회신");
  await expect(p.getByLabel("회신 글")).toHaveValue("Hello, we are checking.");
});

test("B-13 닫은 창의 오류는 회신 글 칸 아래에 남지 않는다", async ({ page: p }) => {
  await p.goto("/m?mock=error_send");
  await p.locator("article .record").filter({ hasText: "SS2-K7QM" }).click();
  await button(p, "민원 숨기기").click();
  const dialog = p.getByRole("dialog");
  await dialog.getByRole("button", { name: "저장", exact: true }).click();
  await expect(dialog.getByRole("alert")).toBeVisible();
  await p.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(p.locator(".problem")).toHaveCount(0);
});
