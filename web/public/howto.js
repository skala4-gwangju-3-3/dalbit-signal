// 사용법 영상: 화면에 보일 때만 소리 끈 채로 재생하고, 움직임 줄이기 설정이면 저절로 재생하지 않는다.
(function () {
  var v = document.getElementById("howto-video");
  if (!v || !("IntersectionObserver" in window)) return;
  var calm = window.matchMedia("(prefers-reduced-motion: reduce)");
  var started = false;
  new IntersectionObserver(function (items) {
    items.forEach(function (it) {
      if (calm.matches) return;
      if (it.isIntersecting) {
        var p = v.play();
        if (p && p.catch) p.catch(function () {});
        started = true;
      } else if (started && !v.paused) {
        v.pause();
      }
    });
  }, { threshold: 0.5 }).observe(v);
})();

// 민원인용·관리자용 영상 고르기
(function () {
  var v = document.getElementById("howto-video");
  var tabs = document.querySelectorAll(".howto-tabs button");
  if (!v || !tabs.length) return;
  tabs.forEach(function (b) {
    b.addEventListener("click", function () {
      if (b.classList.contains("on")) return;
      tabs.forEach(function (o) { o.classList.toggle("on", o === b); o.setAttribute("aria-pressed", o === b ? "true" : "false"); });
      var t = v.querySelector("track");
      v.pause();
      v.poster = b.dataset.poster;
      v.src = b.dataset.src;
      if (t) t.src = b.dataset.vtt;
      v.load();
      var p = v.play();
      if (p && p.catch) p.catch(function () {});
    });
  });
})();
