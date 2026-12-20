import { api, csrf, Problem, result } from "./api/client";
import { load, store } from "./time";

export type Target = { code: string; token: string } | { user: string };
// One root registration and one endpoint per browser. Never persist a receipt token.
const key = "dalbit.push.targets";
export const owner = (target: Target) =>
  "code" in target ? `report:${target.code}` : `staff:${target.user}`;
const targets = () => load<string[]>(key, []);
const residentPath = "/api/v1/public/reports/{public_code}/push";
const staffPath = "/api/v1/push/subscriptions";
const params = ({ code, token }: { code: string; token: string }) => ({
  path: { public_code: code },
  query: { t: token },
});

async function subscription() {
  const registration = await navigator.serviceWorker?.getRegistration("/");
  return registration?.pushManager?.getSubscription();
}

// 카카오톡·네이버 등 앱 안 브라우저(WebView)는 웹 푸시를 못 쓴다.
export const inApp = (ua: string) =>
  /KAKAOTALK|NAVER\(inapp|DaumApps|\bLine\/|Instagram|FBAN|FBAV/i.test(ua);
export const kakaoOpenExternal = (ua: string, url: string) =>
  /KAKAOTALK/i.test(ua)
    ? "kakaotalk://web/openExternal?url=" + encodeURIComponent(url)
    : "";

export async function pushState(id: string) {
  if (id.startsWith("report:") && inApp(navigator.userAgent)) return "inapp";
  const ios =
    /iPad|iPhone|iPod/.test(navigator.userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  if (
    ios &&
    !matchMedia("(display-mode: standalone)").matches &&
    !("standalone" in navigator && navigator.standalone)
  )
    return "install";
  if (!navigator.serviceWorker || !window.PushManager || !window.Notification)
    return "unsupported";
  if (Notification.permission === "denied") return "denied";
  const sub = await subscription();
  if (!sub) return "off";
  const saved = targets();
  if (saved.includes(id)) return "on";
  if (id.startsWith("report:")) return "off";
  if (saved.some((id) => id.startsWith("staff:"))) return "switch";
  return saved.length ? "off" : "on";
}

export async function enable(target: Target, publicKey: string) {
  // Ask in the original tap, before awaiting worker installation (notably iOS).
  if (
    Notification.permission !== "granted" &&
    (await Notification.requestPermission()) !== "granted"
  )
    return false;
  await navigator.serviceWorker.register("/sw.js", { scope: "/" });
  const registration = await navigator.serviceWorker.ready;
  const existing = await registration.pushManager.getSubscription();
  const create = () =>
    registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: Uint8Array.from(
        atob(publicKey.replace(/-/g, "+").replace(/_/g, "/")),
        (c) => c.charCodeAt(0),
      ),
    });
  let sub = existing ?? (await create());
  let created = !existing;
  const send = async (s: PushSubscription) => {
    const { keys } = s.toJSON();
    if (!keys?.auth || !keys.p256dh) throw Error("알림 키 없음");
    const body = {
      endpoint: s.endpoint,
      keys: { auth: keys.auth, p256dh: keys.p256dh },
    };
    if ("code" in target) {
      await result(
        api.POST(residentPath, {
          params: params(target),
          body: {
            ...body,
            open_path: `/s/${encodeURIComponent(target.code)}?t=${encodeURIComponent(target.token)}`,
          },
        }),
      );
    } else {
      await result(api.POST(staffPath, { params: { header: csrf }, body }));
    }
  };
  try {
    try {
      await send(sub);
    } catch (error) {
      // 서버는 다른 활성 계정이 쓰는 endpoint를 가로채지 못하게 409로 거부한다(L36).
      // 같은 endpoint를 다시 보내 봐야 계속 거부되므로, 이 기기의 구독을 새로 만들어(새 endpoint) 한 번만 다시 등록한다.
      if (!(existing && "user" in target && error instanceof Problem && error.status === 409))
        throw error;
      await existing.unsubscribe();
      sub = await create();
      created = true;
      await send(sub);
    }
    // A single endpoint can receive several receipt replies, but only one staff account.
    // 구독을 새로 만들었다면 앞 endpoint의 등록은 모두 끊겼으므로 목록도 새로 시작한다.
    const keep = !created
      ? targets().filter((id) => "code" in target || !id.startsWith("staff:"))
      : [];
    store(key, [...new Set([...keep, owner(target)])]);
    return true;
  } catch (error) {
    if (created) await sub.unsubscribe();
    throw error;
  }
}

export async function disable(target: Target, logout = false) {
  const sub = await subscription();
  const saved = targets();
  // 로그아웃은 소유자 목록과 무관하게 이 기기의 endpoint를 서버에서 지운다.
  if (!sub || (!(logout && "user" in target) && saved.length && !saved.includes(owner(target)))) return;
  const remaining = saved.filter((id) => id !== owner(target));
  const body = { endpoint: sub.endpoint };
  try {
    if ("code" in target) {
      await result(api.DELETE(residentPath, { params: params(target), body }));
    } else {
      await result(
        api.DELETE(staffPath, {
          params: { header: csrf },
          body,
          signal: AbortSignal.timeout(5000),
        }),
      );
    }
  } catch (error) {
    // A failed staff DELETE must not leave a signed-out device receiving alerts.
    if ("user" in target) {
      await sub.unsubscribe();
      store(key);
    }
    throw error;
  }
  if (!logout && remaining.length) store(key, remaining);
  else {
    await sub.unsubscribe();
    store(key);
  }
}

export const pushConfig = () => result(api.GET("/api/v1/public/push/config"));
