(() => {
  const figure = document.querySelector(".shots");
  const screens = figure.querySelectorAll(".screen");
  const buttons = figure.querySelectorAll(".device-steps button");
  const captions = figure.querySelectorAll("figcaption span");

  function show(index) {
    buttons.forEach((button, i) => {
      if (i === index) button.setAttribute("aria-current", "step");
      else button.removeAttribute("aria-current");
      captions[i].hidden = i !== index;
      for (const screen of screens) {
        const image = screen.children[i];
        if (i === index) image.removeAttribute("aria-hidden");
        else image.setAttribute("aria-hidden", "true");
      }
    });
  }

  // Decode each pair independently. A missing frame only disables its own step.
  async function start() {
    await Promise.all(Array.from(buttons, async (button, index) => {
      const pair = Array.from(screens, (screen) => screen.children[index]);
      for (const image of pair) {
        if (image.dataset.src) image.src = image.dataset.src;
      }
      try {
        await Promise.all(pair.map((image) => image.decode()));
      } catch {
        return;
      }
      button.addEventListener("click", () => show(index));
      button.disabled = false;
    }));
    figure.dataset.ready = "";
  }

  window.addEventListener("load", () => requestAnimationFrame(() => requestAnimationFrame(start)));
})();
