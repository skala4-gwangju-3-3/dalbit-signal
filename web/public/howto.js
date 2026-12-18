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
