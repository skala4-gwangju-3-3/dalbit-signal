import type { ReactNode } from "react";

// 직원 화면 오른쪽 위 알림창의 저장소. 화면(React) 없이도 시험할 수 있게 타이머를 여기서 다룬다.
export const MAX_VISIBLE = 3;
export const LIFETIME_MS = 5000;

export type ToastItem = {
  id: string;
  text: ReactNode;
  /** 빨강 점을 붙인다(긴급·기한 지남). */
  urgent?: boolean;
  /** 눌렀을 때 할 일(민원 열기 등). 없으면 눌러도 닫히기만 한다. */
  onOpen?: () => void;
};

type Slot = { item: ToastItem; left: number; started: number | null; timer?: ReturnType<typeof setTimeout> };

let slots: Slot[] = [];
let snapshot: { items: ToastItem[]; more: number } = { items: [], more: 0 };
const listeners = new Set<() => void>();
let seq = 0;

function publish() {
  snapshot = {
    items: slots.slice(0, MAX_VISIBLE).map((s) => s.item),
    more: Math.max(0, slots.length - MAX_VISIBLE),
  };
  listeners.forEach((l) => l());
}
function run(slot: Slot) {
  if (slot.started !== null) return;
  slot.started = Date.now();
  slot.timer = setTimeout(() => dismiss(slot.item.id), slot.left);
}
// 화면에 보이는 칸만 시간이 간다. 자리가 나면 대기 중이던 것이 올라와 5초를 새로 시작한다.
function sync() {
  slots.slice(0, MAX_VISIBLE).forEach((s) => {
    if (!paused.has(s.item.id)) run(s);
  });
  publish();
}
const paused = new Set<string>();

export function toast(text: ReactNode, options: Partial<Omit<ToastItem, "text">> = {}) {
  const id = options.id ?? `t${++seq}`;
  const item: ToastItem = { ...options, id, text };
  const at = slots.findIndex((s) => s.item.id === id);
  if (at >= 0) {
    // 같은 id는 새로 만들지 않고 내용만 바꾼다(같은 알림을 두 번 읽지 않게).
    slots[at].item = item;
  } else slots.push({ item, left: LIFETIME_MS, started: null });
  sync();
  return id;
}
export function dismiss(id: string) {
  const slot = slots.find((s) => s.item.id === id);
  if (slot) clearTimeout(slot.timer);
  paused.delete(id);
  slots = slots.filter((s) => s.item.id !== id);
  sync();
}
/** 마우스를 올리거나 포커스가 있는 동안 멈춘다. */
export function pause(id: string) {
  const slot = slots.find((s) => s.item.id === id);
  if (!slot) return;
  paused.add(id);
  if (slot.started !== null) {
    clearTimeout(slot.timer);
    slot.left = Math.max(1000, slot.left - (Date.now() - slot.started));
    slot.started = null;
  }
}
export function resume(id: string) {
  paused.delete(id);
  sync();
}
export function clearToasts() {
  slots.forEach((s) => clearTimeout(s.timer));
  slots = [];
  paused.clear();
  publish();
}
export function subscribe(l: () => void) {
  listeners.add(l);
  return () => void listeners.delete(l);
}
export const getSnapshot = () => snapshot;
