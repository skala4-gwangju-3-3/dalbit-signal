import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { expect, test, vi } from "vitest";

const source = readFileSync("public/sw.js", "utf8");
test("푸시 표시·열린 탭 이동·새 창·외부 주소 차단, fetch 처리기 없음", async () => {
  const origin = "https://example.org";
  const url = "/m?report=example";
  const showNotification = vi.fn(),
    openWindow = vi.fn(),
    focus = vi.fn();
  const navigate = vi.fn(async () => ({ focus }));
  const tab = { url: origin + "/m", frameType: "top-level", navigate };
  const matchAll = vi.fn(async () => [tab]);
  const handlers: Record<string, (event: object) => void> = {};
  runInNewContext(source, {
    URL,
    self: {
      location: { origin },
      registration: { showNotification },
      clients: { openWindow, matchAll },
      addEventListener(name: string, handler: (event: object) => void) {
        handlers[name] = handler;
      },
    },
  });
  expect(Object.keys(handlers).sort()).toEqual(["notificationclick", "push"]);
  const waitUntil = vi.fn();
  handlers.push({
    data: { json: () => ({ title: "새 민원", body: "소음", url, tag: "n" }) },
    waitUntil,
  });
  expect(showNotification).toHaveBeenCalledWith("새 민원", {
    body: "소음",
    tag: "n",
    data: { url },
    icon: "/icon-192.png",
    badge: "/badge.png",
  });
  const click = async (url: string) => {
    handlers.notificationclick({
      notification: { close: vi.fn(), data: { url } },
      waitUntil,
    });
    await waitUntil.mock.lastCall?.[0];
  };
  await click(url);
  expect(navigate).toHaveBeenCalledWith(origin + url);
  expect(focus).toHaveBeenCalledOnce();
  matchAll.mockResolvedValue([]);
  await click("/s/ABC?t=test");
  await click("//example.net/");
  expect(openWindow).toHaveBeenCalledExactlyOnceWith(origin + "/s/ABC?t=test");
});
