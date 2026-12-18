(() => {
  const figure = document.querySelector(".shots");
  const devices = figure.querySelector(".devices");
  const screens = figure.querySelectorAll(".screen");
  const buttons = Array.from(figure.querySelectorAll(".device-steps button"));
  const captions = figure.querySelectorAll("figcaption span");
  const pairs = buttons.map((_, i) => Array.from(screens, (screen) => screen.children[i]));
  const toggle = figure.querySelector(".device-toggle");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let current = 0;
  let paused = false;
  let hovering = false;
  let timer, started, remaining;

  function advance() {
    let next = (current + 1) % buttons.length;
    while (buttons[next].disabled) next = (next + 1) % buttons.length;
    show(next);
  }

  // 여러 정지 사유가 겹쳐도 마지막 사유가 사라질 때 남은 시간부터 이어 간다.
  function sync() {
    if (toggle.disabled) return;
    const stopped = paused || hovering || document.hidden || figure.matches(":has(.device-steps :focus-visible)");
    figure.toggleAttribute("data-stopped", stopped);
    figure.querySelector("figcaption").setAttribute("aria-live", stopped ? "polite" : "off");
    if (stopped && timer !== undefined) {
      clearTimeout(timer);
      timer = undefined;
      remaining = Math.max(0, remaining - (performance.now() - started));
    } else if (!stopped && timer === undefined) {
      started = performance.now();
      timer = setTimeout(advance, remaining);
    }
  }

  function restart() {
    clearTimeout(timer);
    timer = undefined;
    remaining = reduced.matches ? 8000 : 5500;
    figure.style.setProperty("--interval", `${remaining}ms`);
    // 같은 단계를 다시 눌러도 진행 막대가 처음부터 시작한다.
    for (const bar of buttons[current].getAnimations({ subtree: true })) bar.currentTime = 0;
    sync();
  }

  function fade(item, from, to, caption = false) {
    for (const animation of item.getAnimations()) animation.cancel();
    if (to) item.removeAttribute("aria-hidden");
    else item.setAttribute("aria-hidden", "true");
    if (reduced.matches || from === to) return;
    // 글은 같은 600ms 안에서 앞 문장이 사라진 다음 새 문장을 보여 준다.
    const opacity = caption ? [from, 0, to] : [from, to];
    item.animate({ opacity }, { duration: 600, easing: "ease-in-out" });
  }

  function show(index) {
    // 연타해도 두 기기는 현재 섞인 비율에서 같은 박자로 다시 시작한다.
    const opacity = (item) => Number(getComputedStyle(item).opacity);
    const starts = pairs.map(([image], i) => [opacity(image), opacity(captions[i])]);
    current = index;
    buttons.forEach((button, i) => {
      if (i === index) button.setAttribute("aria-current", "step");
      else button.removeAttribute("aria-current");
      const target = i === index ? 1 : 0;
      for (const image of pairs[i]) fade(image, starts[i][0], target);
      fade(captions[i], starts[i][1], target, true);
    });
    restart();
  }

  devices.addEventListener("pointerenter", (event) => {
    hovering = event.pointerType === "mouse";
    sync();
  });
  devices.addEventListener("pointerleave", () => {
    hovering = false;
    sync();
  });
  figure.addEventListener("focusin", sync);
  figure.addEventListener("focusout", sync);
  document.addEventListener("visibilitychange", sync);
  reduced.addEventListener("change", () => show(current));
  toggle.addEventListener("click", () => {
    paused = !paused;
    toggle.toggleAttribute("data-paused", paused);
    toggle.title = paused ? "미리보기 재생" : "미리보기 일시정지";
    toggle.setAttribute("aria-label", toggle.title);
    sync();
  });

  // Decode each pair independently. A missing frame only disables its own step.
  async function start() {
    await Promise.all(pairs.map(async (pair, index) => {
      for (const image of pair) {
        if (image.dataset.src) image.src = image.dataset.src;
      }
      try {
        await Promise.all(pair.map((image) => image.decode()));
      } catch {
        return;
      }
      buttons[index].addEventListener("click", () => index === current ? restart() : show(index));
      buttons[index].disabled = false;
    }));
    const ready = buttons.filter((button) => !button.disabled);
    if (buttons[current].disabled && ready.length) show(buttons.indexOf(ready[0]));
    if (ready.length < 2) return;
    toggle.disabled = false;
    figure.dataset.ready = "";
    restart();
  }

  window.addEventListener("load", () => requestAnimationFrame(() => requestAnimationFrame(start)));
})();
