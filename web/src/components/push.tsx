"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "@/lib/toast";
import { api, csrf, Problem, result } from "@/lib/api/client";
import {
  enable,
  disable,
  pushState,
  owner,
  kakaoOpenExternal,
  pushConfig,
  type Target,
} from "@/lib/push";
import { useResource } from "@/lib/resource";
import { formatNumber } from "@/lib/number";
import { load, store } from "@/lib/time";
import { Button } from "./ui";

const config = pushConfig;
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
  const [doing, doingSet] = useState<"test" | "off" | "on" | "">("");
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
    (!user && state === "unsupported");
  const settled = !!data && (!data.enabled || state !== undefined);
  useEffect(() => {
    if (settled) onSettle?.(!hidden);
  }, [settled, hidden, onSettle]);
  if (hidden || !data?.vapid_public_key) return null;
  const publicKey = data.vapid_public_key;
  async function change(action: "test" | "off" | "on") {
    set(true);
    doingSet(action);
    onBusy?.(true);
    say("");
    // 직원 화면은 머리줄 높이가 변하지 않게, 결과 문구를 오른쪽 위 알림창으로 보낸다.
    const tell = (text: string) => (user ? void toast(text) : say(text));
    try {
      if (action === "test") {
        const { sent, devices } = await result(
          api.POST("/api/v1/push/test", { params: { header: csrf } }),
        );
        tell(
          sent
            ? `기기 ${formatNumber(devices)}대 중 ${formatNumber(sent)}대에 보냈어요`
            : "보내지 못했어요. 알림을 껐다가 다시 켜 주세요.",
        );
      } else if (action === "off") await disable(target);
      else if (
        !(await enable(target, publicKey)) &&
        Notification.permission === "default"
      )
        tell("알림을 받으려면 권한을 허용해 주세요.");
    } catch (error) {
      // 서버가 이유를 준 거절(다른 계정이 쓰는 기기 등)은 그 문구를 그대로 보여 준다.
      tell(
        error instanceof Problem && error.status === 409 && error.info?.message
          ? error.info.message
          : "알림을 설정하지 못했어요. 연결과 권한을 확인한 뒤 다시 시도해 주세요.",
      );
    } finally {
      refetch();
      set(false);
      doingSet("");
      onBusy?.(false);
    }
  }
  const disabled = busy || locked;
  if (user)
    return (
      <StaffPush
        state={state}
        busy={busy}
        doing={doing}
        dismissed={!!dismissed}
        disabled={!!disabled}
        change={change}
        dismissNotice={() => {
          store(dismissedKey, true);
          dismiss(true);
        }}
      />
    );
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
              "앱 안에서는 알림을 받을 수 없어요. '다른 브라우저로 열기'로 연 뒤 알림을 켜세요.",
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
          아이폰은 공유 → 홈 화면에 추가를 누른 뒤 그 아이콘으로 열고 알림을 켜세요. (iOS 16.4 이상)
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
          <strong>알림 켜짐</strong>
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
            알림 켜기
          </Button>
        </>
      )}
      {!denied && message && <span>{message}</span>}
    </div>
  );
}

// 직원 머리줄의 알림 설정: 항상 같은 크기의 단추 하나. 상태와 조작은 눌러서 여는 작은 메뉴에 넣는다.
function StaffPush({
  state,
  busy,
  doing,
  dismissed,
  disabled,
  change,
  dismissNotice,
}: {
  state: string;
  busy: boolean;
  doing: string;
  dismissed: boolean;
  disabled: boolean;
  change: (action: "test" | "off" | "on") => void;
  dismissNotice: () => void;
}) {
  const panel = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    function away(event: Event) {
      const el = panel.current;
      if (el?.open && event.target instanceof Node && !el.contains(event.target))
        el.open = false;
    }
    document.addEventListener("click", away);
    document.addEventListener("focusin", away);
    return () => {
      document.removeEventListener("click", away);
      document.removeEventListener("focusin", away);
    };
  }, []);
  const on = state === "on";
  return (
    <div className="push-control push-menu" aria-busy={busy}>
      <details
        ref={panel}
        className="push-pop"
        onKeyDown={(e) => {
          if (e.key === "Escape" && e.currentTarget.open) {
            e.currentTarget.open = false;
            e.currentTarget.querySelector("summary")?.focus();
          }
        }}
      >
        <summary className="btn" aria-label={on ? "알림 설정, 켜짐" : "알림 설정, 꺼짐"}>
          <i className="push-dot" data-on={on || undefined} aria-hidden="true" />
          {busy ? (doing === "on" ? "켜는 중…" : doing === "off" ? "끄는 중…" : "보내는 중…") : "알림 설정"}
        </summary>
        <div className="push-panel">
          {on ? (
            <>
              <strong>알림 켜짐</strong>
              <div className="push-actions">
                <Button disabled={disabled} onClick={() => change("test")}>
                  시험 알림
                </Button>
                <Button disabled={disabled} onClick={() => change("off")}>
                  끄기
                </Button>
              </div>
            </>
          ) : state === "denied" ? (
            <>
              <p>{deniedNotice}</p>
              {!dismissed && (
                <div className="push-actions">
                  <Button
                    aria-label="알림 안내 닫기"
                    onClick={() => {
                      dismissNotice();
                      if (panel.current) panel.current.open = false;
                    }}
                  >
                    닫기
                  </Button>
                </div>
              )}
            </>
          ) : state === "install" ? (
            <p>아이폰은 공유 → 홈 화면에 추가를 누른 뒤 그 아이콘으로 열고 알림을 켜세요. (iOS 16.4 이상)</p>
          ) : state === "unsupported" ? (
            <p>이 브라우저는 알림을 지원하지 않아요.</p>
          ) : state === "inapp" ? (
            <p>앱 안에서는 알림을 받을 수 없어요. 다른 브라우저로 연 뒤 알림을 켜세요.</p>
          ) : (
            <>
              <p>
                {state === "switch"
                  ? "이 기기의 직원 알림을 지금 계정으로 바꿔요."
                  : "이 기기는 알림이 꺼져 있어요."}
              </p>
              <div className="push-actions">
                <Button disabled={disabled} onClick={() => change("on")}>
                  알림 켜기
                </Button>
              </div>
            </>
          )}
        </div>
      </details>
    </div>
  );
}
