import { expect, test, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import Push from "./push";

const state = vi.hoisted(() => ({ value: "inapp", calls: 0 }));
vi.mock("@/lib/resource", () => ({
  // Push는 설정 → 상태 순서로 두 번 부른다
  useResource: () => ({
    data:
      state.calls++ % 2
        ? state.value
        : { enabled: true, vapid_public_key: "key" },
    refetch: () => {},
  }),
}));
vi.mock("@/lib/api/client", () => ({
  api: {},
  csrf: {},
  result: () => Promise.resolve(),
}));
vi.mock("react", async (orig) => ({
  ...(await orig<typeof import("react")>()),
  useEffect: () => {},
}));

const ua = (value: string) => vi.stubGlobal("navigator", { userAgent: value });
vi.stubGlobal("location", { origin: "https://dalbit.example" });

test("앱 안 브라우저면 안내를 보이고 카톡은 내 민원 주소로 바깥 열기를 건다", () => {
  state.calls = 0;
  ua("Mozilla/5.0 (Linux; Android 14) KAKAOTALK 10.0");
  const html = renderToStaticMarkup(
    <Push target={{ code: "A1B2", token: "tok" }} />,
  );
  expect(html).toContain("앱 안에서는 알림을 받을 수 없어요");
  expect(html).toContain(
    "kakaotalk://web/openExternal?url=" +
      encodeURIComponent("https://dalbit.example/s/A1B2?t=tok"),
  );
});

test("네이버 앱은 안내만 보이고 바깥 열기 단추는 없다", () => {
  state.calls = 0;
  ua("Mozilla/5.0 NAVER(inapp; search; 1000; 12.0)");
  const html = renderToStaticMarkup(
    <Push target={{ code: "A1B2", token: "tok" }} t={(s) => s} />,
  );
  expect(html).toContain("앱 안에서는 알림을 받을 수 없어요");
  expect(html).not.toContain("kakaotalk://");
});
