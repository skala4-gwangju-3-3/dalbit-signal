"use client";
import { useCallback, useEffect, useState } from "react";
import { api, csrf, result } from "@/lib/api/client";
import {
  enable,
  disable,
  pushState,
  owner,
  kakaoOpenExternal,
  type Target,
} from "@/lib/push";
import { useResource } from "@/lib/resource";
import { formatNumber } from "@/lib/number";
import { load, store } from "@/lib/time";
import { Button } from "./ui";

const config = () => result(api.GET("/api/v1/public/push/config"));
const dismissedKey = "dalbit.push.staffDeniedDismissed";
const deniedNotice = "알림이 꺼졌어요. 브라우저 설정에서 허용하세요.";
type PushProps = {
  target: Target;
  onBusy?: (busy: boolean) => void;
  onNotice?: (message: string) => void;
  /** 알림 영역을 그릴지 정해졌을 때 한 번 알린다(상단 자리 확보용). */
  onSettle?: (shown: boolean) => void;
  locked?: boolean;
  /** 알림 켜기를 주 버튼으로 보인다. */
  primary?: boolean;
  t?: (s: string) => string;
};
export default function Push({
  target,
  onBusy,
  onNotice,
  onSettle,
  locked,
  primary,
  t = (s) => s,
}: PushProps) {
  const user = "user" in target;
  const id = owner(target);
  const { data } = useResource(config);
  const read = useCallback(() => pushState(id), [id]);
  const { data: state, refetch } = useResource(
    data?.enabled ? read : undefined,
  );
  const [busy, set] = useState(false);
  const [message, say] = useState("");
  const [dismissed, dismiss] = useState(() => user && load<boolean>(dismissedKey, false));
  const denied = data?.enabled && data.vapid_public_key && state === "denied";
  useEffect(() => {
    onNotice?.(denied ? deniedNotice : "");
  }, [denied, onNotice]);
  useEffect(() => {
    function sync(event: StorageEvent) {
      if (user && (!event.key || event.key === dismissedKey))
        dismiss(load(dismissedKey, false));
      refetch();
    }
    window.addEventListener("focus", refetch);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener("focus", refetch);
      window.removeEventListener("storage", sync);
    };
  }, [refetch, user]);
  const hidden =
    !data?.enabled ||
    !data.vapid_public_key ||
    !state ||
    (user && denied && dismissed) ||
    (!user && state === "unsupported");
  const settled = !!data && (!data.enabled || state !== undefined);
  useEffect(() => {
    if (settled) onSettle?.(!hidden);
  }, [settled, hidden, onSettle]);
  if (hidden || !data?.vapid_public_key) return null;
  const publicKey = data.vapid_public_key;
  async function change(action: "test" | "off" | "on") {
    set(true);
    onBusy?.(true);
    say("");
    try {
      if (action === "test") {
        const { sent, devices } = await result(
          api.POST("/api/v1/push/test", { params: { header: csrf } }),
        );
        say(
          sent
            ? `기기 ${formatNumber(devices)}대 중 ${formatNumber(sent)}대에 보냈어요`
            : "보내지 못했어요. 알림을 껐다가 다시 켜 주세요.",
        );
      } else if (action === "off") await disable(target);
      else if (
        !(await enable(target, publicKey)) &&
        Notification.permission === "default"
      )
        say("알림을 받으려면 권한을 허용해 주세요.");
    } catch {
      say(
        "알림을 설정하지 못했어요. 연결과 권한을 확인한 뒤 다시 시도해 주세요.",
      );
    } finally {
      refetch();
      set(false);
      onBusy?.(false);
    }
  }
  const disabled = busy || locked;
  return (
    <div
      className="push-control"
      data-denied={denied || undefined}
      aria-live="polite"
      aria-busy={busy}
    >
      {state === "inapp" ? (
        <>
          <span>
            {t(
              "앱 안에서는 알림을 받을 수 없어요. '다른 브라우저로 열기'로 연 뒤 알림을 켜세요. 이 화면에서도 회신은 보여요.",
            )}
          </span>
          {"code" in target &&
            (() => {
              const href = kakaoOpenExternal(
                navigator.userAgent,
                `${location.origin}/s/${target.code}?t=${target.token}`,
              );
              return href ? (
                <a className="btn" href={href}>
                  {t("다른 브라우저로 열기")}
                </a>
              ) : null;
            })()}
        </>
      ) : state === "install" ? (
        <span>
          {user
            ? "아이폰은 공유 → 홈 화면에 추가를 누른 뒤 그 아이콘으로 열고 알림을 켜세요. (iOS 16.4 이상)"
            : "아이폰은 홈 화면에 추가하면 알림을 받을 수 있어요. 이 화면에서도 회신이 바로 보여요."}
        </span>
      ) : state === "unsupported" ? (
        <span>이 브라우저는 알림을 지원하지 않아요.</span>
      ) : state === "denied" ? (
        <>
          <span>{deniedNotice}</span>
          {user && (
            <Button
              aria-label="알림 안내 닫기"
              onClick={() => {
                store(dismissedKey, true);
                dismiss(true);
              }}
            >
              닫기
            </Button>
          )}
        </>
      ) : state === "on" ? (
        <>
          <strong>{user ? "알림 켜짐" : "회신이 오면 알려 드릴게요"}</strong>
          {user && (
            <Button disabled={disabled} onClick={() => change("test")}>
              시험 알림
            </Button>
          )}
          <Button disabled={disabled} onClick={() => change("off")}>
            끄기
          </Button>
        </>
      ) : (
        <>
          {state === "switch" && (
            <span>이 기기의 직원 알림을 지금 계정으로 바꿔요.</span>
          )}
          <Button
            className={primary ? "primary big" : undefined}
            disabled={disabled}
            onClick={() => change("on")}
          >
            {user ? "알림 켜기" : "회신 오면 알림 받기"}
          </Button>
        </>
      )}
      {!denied && message && <span>{message}</span>}
    </div>
  );
}
