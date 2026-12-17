// Runs in the page. Return geometry and selectors only, never report text or URLs.
export function measure() {
  const issues = [];
  const css = (e) => getComputedStyle(e);
  const rect = (e) => e.getBoundingClientRect();
  const mid = (r) => r.top + r.height / 2;
  const root =
    [...document.querySelectorAll("dialog[open]")].at(-1) || document.body;
  const visible = (e) =>
    e.getClientRects().length &&
    css(e).visibility === "visible" &&
    !e.closest(
      ".sr-only, [hidden], option, script, style, noscript, details:not([open]) > :not(summary)",
    ) &&
    !e.closest("thead[hidden]") &&
    css(e).clipPath !== "inset(50%)";
  const all = (selector) =>
    [...root.querySelectorAll(selector)].filter(visible);
  const path = (e) => {
    const parts = [];
    while (e && e !== root && parts.length < 5) {
      parts.unshift(
        e.localName +
          (e.classList.length ? "." + e.classList[0] : "") +
          ":" +
          ([...e.parentElement.children].indexOf(e) + 1),
      );
      e = e.parentElement;
    }
    return parts.join(">");
  };
  const add = (type, e, value) => issues.push({ type, at: path(e), value });
  const doc = document.documentElement;
  if (doc.scrollWidth > doc.clientWidth)
    add("overflow", root, doc.scrollWidth - doc.clientWidth);
  const glyphs = new Map();
  const tableText = new Map();
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const range = new Range();
  for (let n; (n = walker.nextNode());) {
    const el = n.parentElement;
    if (
      !visible(el) ||
      el.closest("select,textarea,svg") ||
      (el.closest("thead") && !visible(el.closest("thead")))
    )
      continue;
    const chars = [];
    for (let i = 0; i < n.length; i++) {
      range.setStart(n, i);
      range.setEnd(n, i + 1);
      const r = range.getClientRects()[0];
      if (r?.height)
        chars.push({
          c: n.data[i],
          y: mid(r),
          left: r.left,
          right: r.right,
          top: r.top,
          bottom: r.bottom,
        });
    }
    const cell = el.closest("td,th");
    if (cell) {
      if (!tableText.has(cell)) tableText.set(cell, []);
      tableText.get(cell).push(...chars.filter((g) => g.c.trim()));
    }
    // Include adjacent React text nodes and nested inline spans (e.g. counts and units).
    for (let e = el; e && e !== root; e = e.parentElement) {
      if (!glyphs.has(e)) glyphs.set(e, []);
      if (n.previousSibling?.nodeName === "BR") glyphs.get(e).push({ c: " " });
      glyphs.get(e).push(...chars);
      if (
        e.matches("td,th,button,label,summary") ||
        !["inline", "contents"].includes(css(e).display)
      )
        break;
    }
    const box = el.closest(
      "button, .badge, .light, td, th, .ratio, .card, .panel, .problem, dialog",
    );
    if (box) {
      const r = rect(box);
      if (
        chars.some(
          (g) => g.c.trim() && (g.left < r.left - 1 || g.right > r.right + 1),
        )
      )
        add("outside", el);
    }
  }
  const lines = (chars) => {
    const rows = [];
    for (const g of chars) {
      if (!g.c.trim()) continue;
      if (!rows.length || Math.abs(rows.at(-1).y - g.y) > 5)
        rows.push({ y: g.y, text: "" });
      rows.at(-1).text += g.c;
    }
    return rows;
  };
  for (const [el, chars] of glyphs) {
    const rows = lines(chars);
    if (rows.length < 2) continue;
    const single = el.matches(
      "button:not(.record,.cell), .btn, .badge, .light, .tabs button, [role=tab], [role=status], nav a, th, time, .ratio > *, .health, .steps b, .steps small, .deadline span, .record small, .record .between > span, .bars span, summary",
    );
    if (single) add("wrap", el, rows.length);
    if (
      el.matches(
        "h1,h2,h3,label,legend,button:not(.record,.cell),.btn,summary",
      ) &&
      rows.at(-1).text.length <= 2
    )
      add("orphan", el);
    if (
      el.parentElement &&
      glyphs.has(el.parentElement) &&
      css(el).display === "inline"
    )
      continue;
    const text = chars.map((g) => g.c).join("");
    const tokens =
      /\d+월\s*\d+일(?:\(.\))?(?:\s*\d+:\d+)?|\d{4}-\d\d-\d\d|\d+:\d+|\d+건 중 \d+건|(?:\d+시간\s*)?\d+분\s*(?:지남|남음)|\d+(?:[,.]\d+)*\s*(?:시간|분|초|건|개|회|명|곳|점|대|월|일|시|자|배|칸|%|dB|℃|m\b)|[가-힣]{2,}/g;
    for (const match of text.matchAll(tokens)) {
      const s = match[0];
      if (lines(chars.slice(match.index, match.index + s.length)).length > 1)
        add(
          /^[가-힣]/.test(s)
            ? "word"
            : /월|:|^\d{4}-/.test(s)
              ? "date"
              : "unit",
          el,
          match.index,
        );
    }
  }
  for (const el of all("*")) {
    if (
      !el.clientWidth ||
      el.matches("textarea,input,select,svg *,canvas,img") ||
      el.closest("thead")?.clientWidth === 1
    )
      continue;
    const s = css(el);
    // Tile layers intentionally pan beyond the viewport. Check the actual map labels instead.
    if (el.matches("button.pin")) {
      const map = rect(el.closest(".map")),
        box = rect(el);
      if (
        box.left < map.left ||
        box.right > map.right ||
        box.top < map.top ||
        box.bottom > map.bottom
      )
        add("outside", el);
    }
    if (
      el.scrollWidth > el.clientWidth + 1 &&
      ((glyphs.has(el) && ["hidden", "clip"].includes(s.overflowX)) ||
        s.textOverflow === "ellipsis" ||
        el.matches("button,td,th,.badge,.light,.ratio,nav a"))
    )
      add("clipped", el, el.scrollWidth - el.clientWidth);
    if (
      el.scrollHeight > el.clientHeight + 1 &&
      (el.matches(".tabs") ||
        (["hidden", "clip"].includes(s.overflowY) && glyphs.has(el)))
    )
      add("clipped-y", el);
  }
  for (const table of all("table")) {
    const parent = table.parentElement;
    if (
      rect(table).width > parent.clientWidth + 1 &&
      !["scroll", "auto"].includes(css(parent).overflowX)
    )
      add("table-width", table);
    const heads = [...table.querySelectorAll("thead th")];
    for (const row of [
      ...table.tBodies[0].rows,
      ...(table.tFoot?.rows ?? []),
    ]) {
      const centers = [];
      for (const cell of row.cells) {
        const head = heads[cell.cellIndex];
        const isRow = css(row).display === "table-row";
        const align = (e) =>
          css(e)
            .textAlign.replace(/^start$/, "left")
            .replace(/^end$/, "right");
        if (isRow && head && align(head) !== align(cell))
          add("align", cell, [align(head), align(cell)]);
        const boxes = tableText.get(cell) || [];
        if (!boxes.length) continue;
        // Baseline-aligned rows share their first line, not the center of
        // the whole cell (which can also contain a secondary source note).
        const top = Math.min(...boxes.map((b) => b.top)),
          bottom = Math.max(...boxes.map((b) => b.bottom));
        const button = cell.querySelector("button.cell");
        if (isRow) {
          if (button) centers.push(mid(rect(button)));
          else if (css(cell).verticalAlign === "baseline") centers.push(lines(boxes)[0].y);
          else centers.push((top + bottom) / 2);
        }
        // Check each independent line in a metric card or collection period.
        const fields = cell.querySelectorAll(
          isRow ? ":scope > .period > *" : ":scope > :is(.ratio-value,.period) > *",
        );
        if (fields.length) {
          for (const field of fields)
            if (lines(glyphs.get(field) ?? []).length > 1) add("short-cell", field);
        } else if (cell.matches(".basis td") && cell.querySelector("small")) {
          const noteTop = rect(cell.querySelector("small")).top;
          const primary = boxes.filter((b) => b.y < noteTop);
          if (lines(primary).length > 1 && primary.length <= 20) add("short-cell", cell);
        } else if (cell.innerText.trim().length <= 20 && lines(boxes).length > 1)
          add("short-cell", cell);
      }
      const delta = Math.max(...centers) - Math.min(...centers);
      if (delta > 2) add("cell-center", row, delta);
    }
  }
  const controls = all(
    "select,input:not([type=checkbox],[type=hidden]),button,.btn",
  );
  const styles = [];
  for (const el of controls) {
    const s = css(el),
      r = rect(el);
    if (el.matches("select")) add("native-select", el);
    if (el.matches(".proof .enlarge")) {
      // The entire poster is the preview trigger, not just its label.
      const proof = el.closest(".proof");
      if (
        Math.abs(r.width - proof.clientWidth) > 1 ||
        Math.abs(r.height - proof.clientHeight) > 1
      )
        add("control-size", el, [r.width, r.height]);
    } else if (el.matches(".matrix .cell")) {
      // Heatmap buttons fill the available row. Check minimum target size
      // and uniform height within a row rather than a toolbar preset.
      const first = el.closest("tr").querySelector("button.cell");
      if (r.height < 44 || Math.abs(r.height - rect(first).height) > 1)
        add("control-size", el, r.height);
    } else if (
      !el.matches(".record:not(.zone), [data-sonner-toast] button") &&
      ![32, 36, 44, 48].includes(r.height)
    )
      add("control-size", el, r.height);
    if (el.matches(".select")) {
      styles.push(
        [
          s.height,
          s.padding,
          s.fontFamily,
          s.fontSize,
          s.borderRadius,
          s.backgroundPosition,
        ].join("|"),
      );
      if (parseFloat(s.fontSize) !== 14 || r.height !== 32)
        add("select-size", el);
      const ctx = document.createElement("canvas").getContext("2d");
      ctx.font = `${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
      if (
        ctx.measureText(el.innerText).width >
        el.clientWidth -
          parseFloat(s.paddingLeft) -
          parseFloat(s.paddingRight) -
          24 +
          1
      )
        add("select-clip", el);
    }
    for (const peer of controls) {
      if (
        el === peer ||
        !(el.compareDocumentPosition(peer) & Node.DOCUMENT_POSITION_FOLLOWING)
      )
        continue;
      const b = rect(peer);
      if (
        r.bottom <= b.top ||
        b.bottom <= r.top ||
        el.closest(".map") ||
        peer.closest(".map")
      )
        continue;
      let group = el.parentElement;
      while (group && !group.contains(peer)) group = group.parentElement;
      if (
        !group ||
        !/grid|flex/.test(css(group).display) ||
        css(group).flexDirection === "column" ||
        el.closest("article") !== peer.closest("article") ||
        el.closest(".panel, .card") !== peer.closest(".panel, .card") ||
        el.closest(".inbox > div") !== peer.closest(".inbox > div")
      )
        continue;
      if (Math.abs(r.height - b.height) > 1 || Math.abs(mid(r) - mid(b)) > 1)
        add("control", el, [path(peer), r.height - b.height, mid(r) - mid(b)]);
    }
  }
  const sizes = [
    ...new Set(
      controls
        .filter(
          (e) => !e.matches(".record:not(.zone),[data-sonner-toast] button"),
        )
        .map((e) => rect(e).height),
    ),
  ];
  for (const title of all(".row > h1,.row > h2,.row > h3")) {
    const a = rect(title);
    for (const control of title.parentElement.querySelectorAll(
      "button,.health,label:has(input[type=checkbox]),.more summary,.local-date",
    )) {
      const b = rect(control);
      if (
        !visible(control) ||
        control.closest("dialog") !== title.closest("dialog") ||
        a.bottom <= b.top ||
        a.top >= b.bottom
      )
        continue;
      if (Math.abs(mid(a) - mid(b)) > 1 || Math.abs(a.height - b.height) > 1)
        add("title-align", title, [
          path(control),
          a.height - b.height,
          mid(a) - mid(b),
        ]);
    }
  }
  const nav = root.querySelector('nav[aria-label="직원 메뉴"]');
  for (const tab of all(".inbox .tabs button")) {
    const pane = rect(tab.closest(".inbox > div"));
    if (rect(tab).top < pane.top - 1 || rect(tab).bottom > pane.bottom + 1)
      add("clipped-y", tab);
  }
  let offset;
  if (nav) {
    const a = rect(nav.firstElementChild),
      b = rect(nav.lastElementChild);
    offset = (a.left + b.right - innerWidth) / 2;
    if (innerWidth >= 1024 && Math.abs(offset) > 4) add("menu", nav, offset);
    if (Math.abs(a.top - b.top) > 1) add("menu-row", nav);
  }
  for (const selector of [".nav > *", "button.pin"]) {
    const boxes = all(selector).map(rect);
    boxes.forEach((a, i) => {
      if (
        boxes
          .slice(i + 1)
          .some(
            (b) =>
              a.left < b.right &&
              a.right > b.left &&
              a.bottom > b.top &&
              a.top < b.bottom,
          )
      )
        add("overlap", root, selector);
    });
  }
  return {
    issues,
    sizes,
    styles: [...new Set(styles)],
    offset,
    elements: glyphs.size,
  };
}
