// 첫 화면(정적 HTML)용 둘러보기 안내. 저절로 열리지 않고, 버튼을 누른 사람에게만 창이 열린다.
(function () {
  var lines = [
    "‘3분 체험 시작’을 누르고 예시 문장을 넣어 보세요. 가상 민원 접수부터 가게 조치, 처리반 회신 승인까지 직접 해 볼 수 있어요.",
    "‘화면별로 둘러보기’에서 가게·처리반·운영(지자체 이관 포함) 화면을 골라 볼 수 있어요. 직원 화면은 보기 전용이고, 민원인을 고르면 3분 체험으로 이어져요. 둘 다 회원가입이나 로그인은 필요 없어요."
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
    var h = el("h2", "", "어떻게 체험하나요?");
    h.id = "guide-title";
    box.appendChild(h);
    lines.forEach(function (t) { box.appendChild(el("p", "", t)); });
    var row = el("div", "guide-actions");
    var a = el("a", "", "3분 체험 시작 →");
    a.href = "/try";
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
