/* Tabellone: aggiorna i dati ogni 5 s e mostra la vista scelta con le linguette.
   Nessuna rotazione automatica. */
(function () {
  "use strict";
  var root = document.getElementById("board");
  if (!root) return;
  var url = root.getAttribute("data-src");
  var chosen = root.getAttribute("data-vista") || "";   // "abbinamenti" | "indice" | "classifica" | ""
  var POLL_MS = 5000;

  function views() { return Array.prototype.slice.call(root.querySelectorAll(".vista")); }
  function has(g) { return views().some(function (v) { return v.getAttribute("data-group") === g; }); }

  function render() {
    var group = chosen && has(chosen) ? chosen : (has("abbinamenti") ? "abbinamenti" : "classifica");
    views().forEach(function (v) { v.classList.toggle("is-active", v.getAttribute("data-group") === group); });
    root.querySelectorAll("[data-tab]").forEach(function (t) {
      var on = t.getAttribute("data-tab") === group;
      t.classList.toggle("on", on);
      if (on) t.setAttribute("aria-current", "true"); else t.removeAttribute("aria-current");
    });
  }

  // Linguette: delega sul contenitore, perché l'header viene rimpiazzato a ogni aggiornamento.
  root.addEventListener("click", function (ev) {
    var tab = ev.target.closest ? ev.target.closest("[data-tab]") : null;
    if (!tab) return;
    ev.preventDefault();
    chosen = tab.getAttribute("data-tab");
    try { window.history.replaceState(null, "", "?vista=" + chosen); } catch (e) { /* non essenziale */ }
    render();
    window.scrollTo(0, 0);
  });

  function setOffline(off) {
    var el = document.getElementById("board-offline");
    if (el) el.hidden = !off;
  }

  function poll() {
    fetch(url, { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) {
        document.getElementById("board-data").innerHTML = html;
        render();
        setOffline(false);
      })
      .catch(function () { setOffline(true); })
      .then(function () { window.setTimeout(poll, POLL_MS); });
  }

  render();
  window.setTimeout(poll, POLL_MS);
})();
