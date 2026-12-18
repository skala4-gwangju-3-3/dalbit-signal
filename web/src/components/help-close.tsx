"use client";

import { useEffect } from "react";

// 앱 전체의 ⓘ 말풍선(details.help)·더 보기(details.more)·알림 패널(details.notifications) 공통 닫기.
// 바깥 누르기(pointerdown: 마우스·터치 모두)와 Esc로 닫고, 하나를 열면 나머지는 닫는다.
const SEL = "details.help, details.more, details.notifications";

function openOnes() {
  return Array.from(document.querySelectorAll<HTMLDetailsElement>(SEL)).filter(
    (d) => d.open,
  );
}

export default function HelpClose() {
  useEffect(() => {
    const sync = (d: HTMLDetailsElement) => {
      const s = d.querySelector("summary");
      if (!s) return;
      s.setAttribute("aria-expanded", String(d.open));
      const body = Array.from(d.children).find((c) => c !== s);
      if (body && !s.hasAttribute("aria-controls")) {
        if (!body.id) body.id = `${d.className.split(" ")[0]}-${Math.random().toString(36).slice(2, 8)}`;
        s.setAttribute("aria-controls", body.id);
      }
    };
    const onToggle = (e: Event) => {
      const d = e.target;
      if (!(d instanceof HTMLDetailsElement) || !d.matches(SEL)) return;
      sync(d);
      if (!d.open) return;
      for (const o of openOnes()) {
        if (o !== d && !o.contains(d)) {
          o.open = false;
          sync(o);
        }
      }
    };
    const onDown = (e: PointerEvent) => {
      const t = e.target;
      if (!(t instanceof Node)) return;
      for (const o of openOnes()) if (!o.contains(t)) o.open = false;
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const modal = document.querySelector("dialog[open]");
      const list = openOnes().filter((o) => !modal || modal.contains(o));
      if (!list.length) return;
      list.forEach((o) => (o.open = false));
      list[list.length - 1].querySelector("summary")?.focus();
    };
    document.addEventListener("toggle", onToggle, true);
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("toggle", onToggle, true);
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, []);
  return null;
}
