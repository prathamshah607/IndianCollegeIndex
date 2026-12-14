// College page tabs. Without this script every section shows, one under another, and the tab bar
// works as a list of jump links. With it, one section shows at a time; the address bar keeps #placements
// etc. so links and the back button land on the right tab.
(function () {
  "use strict";
  var bar = document.querySelector(".tabs");
  if (!bar) return;
  var tabs = [].slice.call(bar.querySelectorAll("[role=tab]"));
  var panels = tabs.map(function (t) { return document.getElementById(t.getAttribute("aria-controls")); });
  document.documentElement.classList.add("tabs-on");

  function show(i, focus) {
    tabs.forEach(function (t, j) {
      var on = i === j;
      t.setAttribute("aria-selected", on ? "true" : "false");
      t.tabIndex = on ? 0 : -1;
      if (panels[j]) panels[j].hidden = !on;
    });
    tabs[i].scrollIntoView({ block: "nearest", inline: "nearest" });
    if (focus) tabs[i].focus();
  }
  function fromHash() {
    var id = location.hash.slice(1), el = id && document.getElementById(id);
    for (var i = 0; i < panels.length; i++) if (panels[i] && el && panels[i].contains(el)) return i;
    return -1;
  }
  tabs.forEach(function (t, i) {
    t.addEventListener("click", function (e) {
      e.preventDefault();
      show(i);
      history.replaceState(null, "", "#" + panels[i].id);
      // if the bar is stuck to the top of the screen, start the new section at its top
      var top = bar.parentNode.getBoundingClientRect().top + window.scrollY;
      if (window.scrollY > top) window.scrollTo(0, top);
    });
    t.addEventListener("keydown", function (e) {
      var k = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (k) { e.preventDefault(); show((i + k + tabs.length) % tabs.length, true); }
    });
  });
  window.addEventListener("hashchange", function () { var i = fromHash(); if (i >= 0) show(i); });
  var start = fromHash();
  show(start >= 0 ? start : 0);
  // opened on a tab (#spending): put the tab bar at the top of the screen, the tab's figures under it.
  // The browser jumps to the anchor once the page has loaded, so do it again after that.
  function land() {
    if (start < 0 || panels[start].id !== location.hash.slice(1)) return;
    window.scrollTo(0, bar.parentNode.getBoundingClientRect().top + window.scrollY);
  }
  land();
  window.addEventListener("load", function () { setTimeout(land, 0); });
})();
