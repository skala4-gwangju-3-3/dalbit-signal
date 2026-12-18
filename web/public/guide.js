// 첫 화면(정적 HTML)용 둘러보기 안내. 저절로 열리지 않고, 버튼을 누른 사람에게만 창이 열린다.
(function () {
  var lines = [
    "아래 ‘사용법 영상’에서 민원인·처리반·지자체가 어떻게 쓰는지 짧게 볼 수 있어요.",
    "‘화면별로 둘러보기’에서 가게·처리반·운영 화면(지자체 이관 목록은 운영 화면 안)을 골라 볼 수 있어요. 보기 전용이라 실제 민원은 바뀌지 않아요.",
    "‘민원 위험도’는 누구나 바로 볼 수 있어요. 회원가입이나 로그인은 필요 없어요."
  ];
  var fab = document.createElement("button");
  fab.type = "button";
  fab.className = "guide-fab";
  fab.setAttribute("aria-label", "둘러보기 안내");
  fab.setAttribute("aria-haspopup", "dialog");
  fab.setAttribute("aria-expanded", "false");
  fab.innerHTML = '<span aria-hidden="true">?</span>';
  var box = null;
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.textContent = text;
    return n;
  }
  function close() {
    if (!box) return;
    box.remove();
    box = null;
    fab.setAttribute("aria-expanded", "false");
    document.removeEventListener("keydown", key);
    document.removeEventListener("pointerdown", down);
  }
  function key(e) {
    if (e.key === "Escape") { close(); fab.focus(); return; }
    if (e.key !== "Tab" || !box) return;
    var items = box.querySelectorAll("a,button");
    var first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
  function down(e) {
    if (box && !box.contains(e.target) && !fab.contains(e.target)) close();
  }
  function open() {
    box = el("div", "guide-box");
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-labelledby", "guide-title");
    var h = el("h2", "", "어떻게 둘러보나요?");
    h.id = "guide-title";
    box.appendChild(h);
    lines.forEach(function (t) { box.appendChild(el("p", "", t)); });
    var row = el("div", "guide-actions");
    var a = el("a", "", "사용법 영상 보기 →");
    a.href = "#howto";
    a.addEventListener("click", function (e) {
      var t = document.getElementById("howto");
      if (!t) return;
      e.preventDefault();
      var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      close();
      t.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "start" });
      history.replaceState(null, "", "#howto");
    });
    var c = el("button", "", "닫기");
    c.type = "button";
    c.addEventListener("click", function () { close(); fab.focus(); });
    row.appendChild(a);
    row.appendChild(c);
    box.appendChild(row);
    document.body.insertBefore(box, fab);
    fab.setAttribute("aria-expanded", "true");
    document.addEventListener("keydown", key);
    document.addEventListener("pointerdown", down);
    a.focus();
  }
  fab.addEventListener("click", function () { if (box) { close(); } else { open(); } });
  document.body.appendChild(fab);
})();
