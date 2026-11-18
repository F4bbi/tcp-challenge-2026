/* Pagina studente: ricorda la matricola sul dispositivo e impedisce i doppi invii. */
(function () {
  "use strict";
  var KEY = "tcp2026.matricola";

  function load() { try { return window.localStorage.getItem(KEY); } catch (e) { return null; } }
  function save(v) { try { window.localStorage.setItem(KEY, v); } catch (e) { /* storage non disponibile */ } }
  function forget() { try { window.localStorage.removeItem(KEY); } catch (e) { /* idem */ } }

  // Precompila la matricola (se non si è chiesto esplicitamente di cambiarla).
  var input = document.querySelector("[data-matricola-input]");
  if (input) {
    if (input.hasAttribute("data-forget")) {
      forget();
    } else if (!input.value) {
      var saved = load();
      if (saved) {
        input.value = saved;
        var hint = document.querySelector("[data-saved-hint]");
        if (hint) hint.hidden = false;
      }
    }
  }

  document.querySelectorAll("[data-remember]").forEach(function (el) {
    el.addEventListener("click", function () { save(el.getAttribute("data-remember")); });
  });
  document.querySelectorAll("[data-forget-click]").forEach(function (el) {
    el.addEventListener("click", forget);
  });

  // Conferma prima di azioni delicate (testo nell'attributo, niente JS inline).
  document.querySelectorAll("[data-confirm]").forEach(function (el) {
    el.addEventListener("click", function (ev) {
      if (!window.confirm(el.getAttribute("data-confirm"))) ev.preventDefault();
    });
  });

  // "SYN inviato…": un solo invio per form.
  document.querySelectorAll("form[data-syn]").forEach(function (form) {
    form.addEventListener("submit", function (ev) {
      if (form.dataset.sent) { ev.preventDefault(); return; }
      form.dataset.sent = "1";
      var btn = ev.submitter || form.querySelector("button[type=submit], button:not([type])");
      // i dati del form (compreso il pulsante premuto) sono già stati raccolti:
      // disabilitare i pulsanti subito dopo non li toglie dall'invio
      window.setTimeout(function () {
        form.querySelectorAll("button").forEach(function (b) { b.disabled = true; });
        if (btn && !btn.classList.contains("choice")) {
          btn.setAttribute("data-label", btn.textContent);
          btn.textContent = "SYN inviato…";
        }
        if (btn && btn.classList.contains("choice")) btn.classList.add("is-selected");
      }, 0);
    });
  });

  // Tornando indietro (cache del browser) i form devono essere di nuovo utilizzabili.
  window.addEventListener("pageshow", function (ev) {
    if (!ev.persisted) return;
    document.querySelectorAll("form[data-syn]").forEach(function (form) {
      delete form.dataset.sent;
      form.querySelectorAll("button").forEach(function (b) {
        b.disabled = false;
        if (b.hasAttribute("data-label")) { b.textContent = b.getAttribute("data-label"); b.removeAttribute("data-label"); }
      });
    });
  });
})();
