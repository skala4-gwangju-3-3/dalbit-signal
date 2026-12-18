(() => {
  const figure = document.querySelector(".shots");
  const images = [...figure.querySelectorAll(".phone-screen img")];
  const buttons = [...figure.querySelectorAll(".device-steps button")];
  const motion = matchMedia("(prefers-reduced-motion: reduce)");
  let current = 0;
  let visible = false;
  let timer;

  function schedule() {
    clearTimeout(timer);
    if (!visible || document.hidden || motion.matches || figure.matches(":hover, :focus-within")) return;
    timer = setTimeout(() => show((current + 1) % images.length), 5200);
  }

  function show(index) {
    images[current].setAttribute("aria-hidden", "true");
    buttons[current].removeAttribute("aria-current");
    current = index;
    images[current].removeAttribute("aria-hidden");
    buttons[current].setAttribute("aria-current", "step");
    schedule();
  }

  async function start() {
    for (const image of images.slice(1)) image.src = image.dataset.src;
    try {
      await Promise.all(images.map((image) => image.decode()));
    } catch {
      // A missing frame must not replace the static preview.
      return;
    }
    buttons.forEach((button, index) => button.addEventListener("click", () => show(index)));
    figure.dataset.ready = "";
    figure.addEventListener("mouseenter", schedule);
    figure.addEventListener("mouseleave", schedule);
    figure.addEventListener("focusin", schedule);
    figure.addEventListener("focusout", () => queueMicrotask(schedule));
    document.addEventListener("visibilitychange", schedule);
    motion.addEventListener("change", () => motion.matches ? show(0) : schedule());
    new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      schedule();
    }).observe(figure);
  }

  window.addEventListener("load", () => requestAnimationFrame(() => requestAnimationFrame(start)));
})();
