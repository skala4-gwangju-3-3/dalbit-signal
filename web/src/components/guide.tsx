"use client";
import "../../public/guide.css";
import { useEffect, useId, useRef, useState } from "react";
import type { GuideText } from "./guide-text";

export default function Guide({ text }: { text: GuideText }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const fab = useRef<HTMLButtonElement>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    box.current?.querySelector<HTMLElement>("a")?.focus();
    const close = () => {
      setOpen(false);
      fab.current?.focus();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") return close();
      if (e.key !== "Tab" || !box.current) return;
      const items = [...box.current.querySelectorAll<HTMLElement>("a,button")];
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    const down = (e: Event) => {
      const t = e.target as Node;
      if (!box.current?.contains(t) && !fab.current?.contains(t))
        setOpen(false);
    };
    document.addEventListener("keydown", key);
    document.addEventListener("pointerdown", down);
    return () => {
      document.removeEventListener("keydown", key);
      document.removeEventListener("pointerdown", down);
    };
  }, [open]);
  return (
    <div className="noPrint">
      {open && (
        <div ref={box} className="guide-box" role="dialog" aria-labelledby={id}>
          <h2 id={id}>이 화면은 무엇인가요</h2>
          {text.lines.map((line) => (
            <p key={line}>{line}</p>
          ))}
          <div className="guide-actions">
            {/* eslint-disable-next-line @next/next/no-html-link-for-pages */}
            <a href="/#howto">사용법 영상 보기 →</a>
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                fab.current?.focus();
              }}
            >
              닫기
            </button>
          </div>
        </div>
      )}
      <button
        ref={fab}
        type="button"
        className="guide-fab"
        aria-label="둘러보기 안내"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span aria-hidden="true">?</span>
      </button>
    </div>
  );
}
