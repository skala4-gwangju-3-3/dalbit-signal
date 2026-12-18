// Read unshifted anchors before writing any styles. A leader connects displaced
// pins to their actual location, even when several features share coordinates.
export function placeLabels(map: HTMLElement) {
  const view = map.getBoundingClientRect();
  const pins = Array.from(
    map.querySelectorAll<HTMLElement>(".pin-anchor"),
    (node) => ({
      node,
      box: node.getBoundingClientRect(),
      label: !!node.querySelector("button"),
    }),
  );
  // At city scale a centered caption would hide the entire boundary.
  const dots = map.classList.contains("city-map")
    ? pins.map(({ box: b }) =>
        new DOMRect(b.x + b.width / 2 - 10, b.y + b.height / 2 - 10, 20, 20),
      )
    : [];
  const placed: DOMRect[] = [];
  pins.sort((a, b) => Number(a.label) - Number(b.label));
  for (const { node, box, label } of pins) {
    const { x, y, width, height } = box;
    node.removeAttribute("data-hidden");
    if (!width || !height) continue;
    if (
      box.right < view.left ||
      box.left > view.right ||
      box.bottom < view.top ||
      box.top > view.bottom
    ) {
      node.style.removeProperty("--offset");
      node.style.removeProperty("--length");
      continue;
    }
    // The closest free position touches either the anchor axis or an obstacle edge.
    const gap = label ? 4 : 1;
    const xs = [x, view.left + 4, view.right - width - 4];
    const ys = [y, view.top + 4, view.bottom - height - 24]; // Kakao attribution
    for (const r of [...placed, ...dots]) {
      xs.push(r.left - width - gap, r.right + gap);
      ys.push(r.top - height - gap, r.bottom + gap);
    }
    let best = Infinity;
    let target = box;
    for (const left of xs) {
      if (best === 0) break;
      if (left < view.left + 4 || left + width > view.right - 4) continue;
      for (const top of ys) {
        if (best === 0) break;
        if (top < view.top + 4 || top + height > view.bottom - 24) continue;
        const distance = Math.hypot(left - x, top - y);
        if (distance >= best) continue;
        const overlaps = (r: DOMRect) =>
          left < r.right + gap &&
          left + width > r.left - gap &&
          top < r.bottom + gap &&
          top + height > r.top - gap;
        if (placed.some(overlaps)) continue;
        // In a dense cluster, keep labels readable even if a dot must sit behind one.
        const score =
          distance + (dots.some(overlaps) ? view.width + view.height : 0);
        if (score < best) {
          best = score;
          target = new DOMRect(left, top, width, height);
        }
      }
    }
    // 빈자리가 없으면 겹쳐 그리지 않고 이름표를 숨긴다(표에서 같은 상권을 고를 수 있다).
    if (label && best === Infinity && map.classList.contains("city-map")) {
      node.dataset.hidden = "";
      node.style.removeProperty("--offset");
      node.style.removeProperty("--length");
      continue;
    }
    (label ? placed : dots).push(target);
    const dx = target.x - x;
    const dy = target.y - y;
    node.style.setProperty("--offset", `${dx}px ${dy}px`);
    node.style.setProperty("--length", `${Math.hypot(dx, dy)}px`);
    node.style.setProperty("--angle", `${Math.atan2(dy, dx)}rad`);
  }
}
