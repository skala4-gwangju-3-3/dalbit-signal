"use client";
import {
  Fragment,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";

type Props<T extends string> = {
  label: string;
  below?: boolean;
  name?: string;
  options: readonly T[];
  labels?: Record<T, string>;
  // 묶음 제목: 값마다 묶음 이름을 돌려주면 이름이 바뀌는 곳에 제목(빈 문자열이면 구분선)을 그린다.
  groups?: (v: T) => string;
  groupNotes?: Record<string, string>;
  // 묶음별 배경(data-tone), 항목 옆 작은 설명, 닫힌 버튼의 꼬리표.
  tones?: (v: T) => string | undefined;
  hints?: (v: T) => string | undefined;
  tags?: (v: T) => string | undefined;
  value?: T;
  defaultValue?: T;
  onChange?: (value: T) => void;
};

// A manual popover stays in the dialog's accessibility tree and escapes scroll clips.
export function Select<T extends string>({
  label,
  below = false,
  name,
  options,
  labels,
  groups,
  groupNotes,
  tones,
  hints,
  tags,
  value,
  defaultValue,
  onChange,
}: Props<T>) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const search = useRef({ text: "", at: 0 });
  const [local, setLocal] = useState(defaultValue ?? options[0]);
  const selected = value ?? local;
  const text = (v: T) => labels?.[v] ?? v;
  const [active, move] = useState<number | null>(null);
  const open = active !== null;
  const tall = !!groups;
  const current = Math.max(0, options.indexOf(selected));
  function close() {
    search.current.text = "";
    move(null);
    trigger.current?.focus({ preventScroll: true });
  }
  function choose(i: number) {
    setLocal(options[i]);
    close();
    if (selected !== options[i]) onChange?.(options[i]);
  }
  useLayoutEffect(() => {
    if (!open) return;
    const button = trigger.current!,
      box = list.current!;
    // A long filter menu should open below its trigger, even halfway down a phone page.
    const maxHeight = tall ? Math.min(innerHeight - 24, 640) : 380;
    if (
      below &&
      innerHeight - button.getBoundingClientRect().bottom < maxHeight + 12
    )
      button.scrollIntoView({ block: "start", behavior: "instant" });
    const r = button.getBoundingClientRect();
    const room = innerHeight - r.bottom - 12;
    const above = r.top - 12;
    const mobile = matchMedia("(max-width: 640px)").matches;
    Object.assign(box.style, {
      left: `${r.left}px`,
      minWidth: `${r.width}px`,
      width: mobile && !tall ? `${r.width}px` : "max-content",
      maxWidth: `${document.documentElement.clientWidth - r.left - 4}px`,
      maxHeight: `${maxHeight}px`,
    });
    box.showPopover();
    const flip = !below && box.offsetHeight > room && above > room;
    box.style.maxHeight = `${Math.min(maxHeight, flip ? above : room)}px`;
    box.style.top = `${flip ? r.top - 6 - box.offsetHeight : r.bottom + 6}px`;
    function outside(e: Event) {
      if (e.type === "scroll" && button.getBoundingClientRect().top === r.top)
        return;
      if (
        e.target instanceof Node &&
        !box.contains(e.target) &&
        !button.contains(e.target)
      )
        close();
    }
    button.focus({ preventScroll: true });
    document.addEventListener("click", outside, true);
    window.addEventListener("scroll", outside, true);
    window.addEventListener("resize", close);
    return () => {
      if (box.matches(":popover-open")) box.hidePopover();
      document.removeEventListener("click", outside, true);
      window.removeEventListener("scroll", outside, true);
      window.removeEventListener("resize", close);
    };
  }, [open, below, tall]);
  useLayoutEffect(() => {
    if (active === null) return;
    const box = list.current!;
    const item = box.querySelectorAll<HTMLElement>('[role="option"]')[active];
    if (item.offsetTop < box.scrollTop) box.scrollTop = item.offsetTop;
    if (item.offsetTop + item.offsetHeight > box.scrollTop + box.clientHeight)
      box.scrollTop = item.offsetTop + item.offsetHeight - box.clientHeight;
  }, [active]);
  function type(prefix: string) {
    const now = Date.now();
    const query =
      (now - search.current.at < 700 ? search.current.text : "") +
      prefix.toLowerCase();
    search.current = { text: query, at: now };
    const index = options.findIndex((v) =>
      text(v).toLowerCase().startsWith(query),
    );
    if (index >= 0) move(index);
  }
  function key(e: KeyboardEvent) {
    if (e.altKey || e.metaKey || e.ctrlKey || e.nativeEvent.isComposing) return;
    switch (e.key) {
      case "ArrowDown":
        move(Math.min(options.length - 1, (active ?? current) + 1));
        break;
      case "ArrowUp":
        move(Math.max(0, (active ?? current) - 1));
        break;
      case "End":
        move(options.length - 1);
        break;
      case "Home":
        move(0);
        break;
      case " ":
      case "Enter":
        if (open) choose(active);
        else move(current);
        break;
      case "Escape":
        if (!open) return;
        close();
        break;
      case "Tab":
        move(null);
        return;
      default:
        if (e.key.length !== 1) return;
        type(e.key);
    }
    e.preventDefault();
    e.stopPropagation();
  }
  return (
    <>
      {name && <input type="hidden" name={name} value={selected ?? ""} />}
      <button
        ref={trigger}
        type="button"
        role="combobox"
        data-value={selected}
        className="select"
        aria-label={label}
        aria-expanded={open}
        aria-haspopup="listbox"
        aria-controls={id}
        aria-activedescendant={open ? `${id}-${active}` : undefined}
        disabled={!options.length}
        onClick={() => (open ? close() : move(current))}
        onKeyDown={key}
        onCompositionEnd={(e) => type(e.data)}
      >
        {selected ? text(selected) : "선택 없음"}
        {selected && tags?.(selected) && (
          <span className="tag" data-tone={tones?.(selected)}>
            {tags(selected)}
          </span>
        )}
        <svg
          width="14"
          height="14"
          viewBox="0 0 16 16"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.7"
          aria-hidden="true"
        >
          <path d="m3 6 5 5 5-5" />
        </svg>
      </button>
      <div
        ref={list}
        id={id}
        popover="manual"
        role="listbox"
        aria-label={label}
        className="options"
        onMouseDown={(e) => e.preventDefault()}
      >
        {options.map((v, i) => (
          <Fragment key={v}>
            {groups &&
              (i === 0
                ? !!groups(v)
                : groups(v) !== groups(options[i - 1])) && (
                <div
                  role="presentation"
                  className="group"
                  data-bare={!groups(v) || undefined}
                  data-tone={tones?.(v)}
                >
                  {groups(v)}
                  {groupNotes?.[groups(v)] && (
                    <small>{groupNotes[groups(v)]}</small>
                  )}
                </div>
              )}
            <div
              role="option"
              id={`${id}-${i}`}
              data-value={v}
              data-tone={tones?.(v)}
              aria-selected={v === selected}
              data-active={i === active}
              onPointerMove={(e) => {
                if (e.pointerType === "mouse") move(i);
              }}
              onClick={() => choose(i)}
            >
              <span className="opt-text">
                {text(v)}
                {hints?.(v) && <small className="hint">{hints(v)}</small>}
              </span>
              {selected === v && (
                <svg
                  width="14"
                  height="14"
                  viewBox="0 0 16 16"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  aria-hidden="true"
                >
                  <path d="m2 8 4 4 8-8" />
                </svg>
              )}
            </div>
          </Fragment>
        ))}
      </div>
    </>
  );
}
