// Runs in the page. Join adjacent text nodes (including React interpolations)
// in the same inline flow, not separate grid/flex items in a compound card.
export function measureLines() {
  const issues = [];
  const scope =
    [...document.querySelectorAll("dialog[open]")].at(-1) ?? document.body;
  const groups = new Map();
  const range = document.createRange();
  const control =
    "button:not(.record,.cell), .btn, .badge, .tabs button, th, .health, .nav a, .brand, .steps li > *, .bars span, summary, .light, time, [role=tab], [role=status]:not(.skeleton), .countdown";
  const label = "label,h1,h2,h3,h4,dt,.ratio small,.record b,.zone strong";
  const tag = (el) =>
    el.localName + [...el.classList].map((x) => "." + x).join("");
  const report = (el, kind, text = "") =>
    issues.push({ kind, element: tag(el), text: text.slice(0, 90) });
  const root = document.documentElement;
  const overflow = root.scrollWidth - root.clientWidth;
  if (overflow > 0) report(root, "e", `가로 +${overflow}px`);
  const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
  const boxes = new Set();
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const el = node.parentElement;
    if (
      !node.data ||
      el.closest("script,style,option,textarea,.sr-only,[hidden]") ||
      !el.checkVisibility({ visibilityProperty: true, opacityProperty: true })
    )
      continue;
    let owner = el;
    while (getComputedStyle(owner).display === "inline" && owner.parentElement)
      owner = owner.parentElement;
    const ancestors = [];
    let hidden = false;
    for (let p = el; p; p = p.parentElement) {
      const css = getComputedStyle(p);
      if (css.clipPath === "inset(50%)") {
        hidden = true;
        break;
      }
      if (css.display !== "inline" && p.clientWidth) ancestors.push(p);
      if (p === scope) break;
    }
    if (hidden) continue;
    ancestors.forEach((p) => boxes.add(p));
    // A compact signal has separate hour, colour and point fields by design.
    const key = el.closest(".cell strong") ?? el.closest(control) ?? owner;
    const chars = groups.get(key) ?? [];
    groups.set(key, chars);
    if (node.previousSibling?.nodeName === "BR") chars.push({ ch: " " });
    for (let i = 0; i < node.length;) {
      const ch = String.fromCodePoint(node.data.codePointAt(i));
      range.setStart(node, i);
      i += ch.length;
      range.setEnd(node, i);
      const r = [...range.getClientRects()].find((r) => r.width && r.height);
      if (r || /\s/.test(ch)) chars.push({ ch, r });
    }
  }
  for (const box of boxes) {
    const css = getComputedStyle(box);
    // Tile layers extend beyond a pannable map. Its actual labels are measured below.
    const tiles = box.closest(".map") && !box.closest(".pin");
    if (
      !tiles &&
      (box.scrollWidth > box.clientWidth + 1 ||
        ((box.matches(".tabs") || ["hidden", "clip"].includes(css.overflowY)) &&
          box.scrollHeight > box.clientHeight + 1))
    ) {
      report(
        box,
        "e",
        `${css.textOverflow} ${box.scrollWidth}/${box.clientWidth} × ${box.scrollHeight}/${box.clientHeight}`,
      );
    }
  }
  for (const [el, chars] of groups) {
    const lines = [];
    let bounds = el.getBoundingClientRect();
    let outside = false;
    for (const { ch, r } of chars) {
      if (!r || /\s/.test(ch)) {
        if (lines.length) lines.at(-1).text += " ";
        continue;
      }
      if (
        r.left < bounds.left - 1 ||
        r.right > bounds.right + 1 ||
        r.left < -1 ||
        r.right > root.clientWidth + 1
      )
        outside = true;
      const prev = lines.at(-1);
      if (
        !prev ||
        Math.abs(prev.mid - (r.top + r.bottom) / 2) > r.height * 0.55
      )
        lines.push({ mid: (r.top + r.bottom) / 2, text: ch });
      else prev.text += ch;
    }
    if (!lines.length) continue;
    const text = lines.map((l) => l.text.trim()).join("↵");
    if (outside) report(el, "e", text);
    if (lines.length < 2) continue;
    const split = new Set();
    for (let i = 1; i < lines.length; i++) {
      const left = lines[i - 1].text,
        right = lines[i].text;
      if (/[가-힣]$/.test(left) && /^[가-힣]/.test(right)) split.add("a");
      const pair = left.trimEnd() + "|" + right;
      if (
        /\d\|(?:시간|분|초|시|건|회|명|대|곳|점|배|칸|일|월|년|자|%|℃|dB|m)|\d+건\s*(?:중\s*)?\|(?:중\s*)?\d+건|\d+건\|중|\d+시간\|\d+분|\d+분\|(?:지남|남음|전)/.test(
          pair,
        )
      )
        split.add("b");
      if (
        /\d+월\|\d+일|\d+일(?:\(.\))?\|\d+:|\d\|:|:\|\d|\d{4}-\|\d|\d{4}-\d\d-\|\d/.test(
          pair,
        )
      )
        split.add("f");
    }
    if (el.matches(control)) split.add("c");
    if (
      el.matches(`${label},${control}`) &&
      [...lines.at(-1).text.replace(/\s/g, "")].length <= 2
    )
      split.add("d");
    for (const kind of split) report(el, kind, text);
  }
  return { groups: groups.size, overflow, issues };
}
