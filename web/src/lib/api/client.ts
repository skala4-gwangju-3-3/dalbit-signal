import createClient from "openapi-fetch";
import type { paths } from "./schema";
import type { S } from "../labels";
export class Problem extends Error {
  constructor(
    public status: number,
    public info?: S["Error"],
  ) {
    super(
      status >= 500
        ? "서버에 잠시 문제가 있어요. 잠시 뒤 다시 시도해 주세요"
        : status === 0
          ? "인터넷 연결을 확인해 주세요"
          : info?.message ||
            "요청을 처리하지 못했어요. 잠시 뒤 다시 시도해 주세요",
    );
  }
}
export const csrf = { "X-Requested-With": "dalbit-web" } as const;
let started: Promise<unknown> | undefined;
export const api = createClient<paths>({
  baseUrl: "",
  credentials: "include",
  cache: "no-store",
  fetch: async (request) => {
    if (
      process.env.NEXT_PUBLIC_API_MOCKING === "on" &&
      typeof window !== "undefined"
    )
      await (started ??= import("@/mocks/browser").then((m) => m.start()));
    if (typeof navigator !== "undefined" && !navigator.onLine)
      throw new Problem(0);
    const r = await fetch(request);
    if (
      r.status === 401 &&
      location.pathname !== "/login" &&
      !request.url.includes("/public/")
    )
      location.replace(
        "/login?next=" +
          encodeURIComponent(location.pathname + location.search),
      );
    return r;
  },
});
export async function result<T>(
  req: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await req;
  if (!response.ok) throw new Problem(response.status, error as S["Error"]);
  return data as T;
}
export const config = () => result(api.GET("/api/v1/public/config"));
export const getAreas = () => result(api.GET("/api/v1/areas"));
