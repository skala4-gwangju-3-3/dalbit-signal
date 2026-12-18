"use client";
import { useSyncExternalStore } from "react";
import { dismiss, getSnapshot, pause, resume, subscribe } from "@/lib/toast";

/** 알림창 자리. 화면 읽기 프로그램이 새로 생긴 것만 한 번 읽도록 aria-live는 이 상자 하나에만 둔다. */
export function Toasts() {
  const { items, more } = useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
  return (
    <section
      className="toasts"
      aria-label="알림창"
      aria-live="polite"
      aria-relevant="additions"
    >
      {items.map((t) => (
        <div
          key={t.id}
          className="toast"
          onMouseEnter={() => pause(t.id)}
          onMouseLeave={() => resume(t.id)}
          onFocus={() => pause(t.id)}
          onBlur={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget)) resume(t.id);
          }}
        >
          {t.urgent && <i className="toast-dot" aria-hidden="true" />}
          {t.onOpen ? (
            <button
              type="button"
              className="toast-body"
              onClick={() => {
                t.onOpen?.();
                dismiss(t.id);
              }}
            >
              {t.text}
            </button>
          ) : (
            <p className="toast-body">{t.text}</p>
          )}
          <button
            type="button"
            className="toast-x"
            aria-label="알림 닫기"
            onClick={() => dismiss(t.id)}
          >
            ✕
          </button>
        </div>
      ))}
      {more > 0 && (
        <button
          type="button"
          className="toast-more"
          onClick={() => window.dispatchEvent(new Event("dalbit:open-alerts"))}
        >
          외 {more}건
        </button>
      )}
    </section>
  );
}
