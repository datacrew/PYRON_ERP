/* Formulare & fetch (UI-Modernisierung, Punkte 2 und 6)
 *
 * 1. Schutz vor Mehrfachabsendung für ALLE POST-Formulare (zentral, keine Änderung je Formular nötig):
 *    - zweites Absenden desselben Formulars wird im Browser verworfen, Schaltflächen werden gesperrt,
 *    - nach 600 ms erscheint ein Warte-Hinweis („Wird verarbeitet …"),
 *    - jedes Formular bekommt ein Einmal-Token (_erp_einmal); der Server führt denselben Token nie zweimal aus.
 *    Ausnahmen: data-erp-wiederholbar (kein Token, z. B. Terminal), data-erp-ohne-sperre (weder Sperre noch Token),
 *    Formulare mit target="_blank" werden nur kurz gesperrt.
 *    Downloads: Der Server setzt nach jeder Antwort das Cookie erp_einmal_fertig=<Token>; daran erkennt das Skript,
 *    dass ein Download fertig ist, und hebt Sperre und Hinweis auf. Zurück-Taste (bfcache) setzt alles zurück.
 * 2. ERP.senden(url, optionen): fetch mit CSRF-Token, Einmal-Token und optionaler Schaltflächensperre.
 * 3. AJAX-Formulare (data-erp-ajax="#ziel"): Absenden per fetch, der Bereich #ziel wird durch denselben Bereich
 *    der Antwortseite ersetzt (Filter, Statuswechsel). Ohne JavaScript bzw. bei Fehlern: normales Absenden.
 */
(function () {
  "use strict";
  var ERP = window.ERP = window.ERP || {};
  var FELD = "_erp_einmal", COOKIE = "erp_einmal_fertig";
  var HINWEIS_NACH_MS = 600, ABBRECHEN_NACH_MS = 20000;

  function neuesToken() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    var b = new Uint8Array(16);
    (window.crypto || window.msCrypto).getRandomValues(b);
    return Array.prototype.map.call(b, function (x) { return ("0" + x.toString(16)).slice(-2); }).join("");
  }
  ERP.neuesToken = neuesToken;

  function cookie(name) {
    var m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    return m ? decodeURIComponent(m[1]) : "";
  }
  function csrfToken() {
    var feld = document.querySelector("input[name=csrfmiddlewaretoken]");
    return (feld && feld.value) || cookie("csrftoken");
  }
  ERP.csrfToken = csrfToken;

  // ---------------------------------------------------------------- Warte-Hinweis (Overlay)
  var overlay = null, hinweisTimer = null, abbrechenTimer = null;
  function overlayHolen() {
    if (overlay) return overlay;
    overlay = document.createElement("div");
    overlay.className = "erp-warten";
    overlay.setAttribute("role", "status");
    overlay.setAttribute("aria-live", "assertive");
    overlay.hidden = true;
    overlay.innerHTML = '<div class="erp-warten-box"><div class="spinner-border text-primary" aria-hidden="true"></div>' +
      '<div class="erp-warten-text">Wird verarbeitet …<br><small>Bitte nicht erneut klicken.</small></div>' +
      '<button type="button" class="btn btn-sm btn-outline-secondary erp-warten-abbrechen" hidden>Hinweis schließen</button></div>';
    overlay.querySelector(".erp-warten-abbrechen").addEventListener("click", function () { allesFreigeben(false); });
    document.body.appendChild(overlay);
    return overlay;
  }
  function hinweisZeigen() {
    clearTimeout(hinweisTimer); clearTimeout(abbrechenTimer);
    hinweisTimer = setTimeout(function () {
      var o = overlayHolen();
      o.hidden = false;
      document.body.classList.add("erp-beschaeftigt");
    }, HINWEIS_NACH_MS);
    abbrechenTimer = setTimeout(function () {
      overlayHolen().querySelector(".erp-warten-abbrechen").hidden = false;
    }, ABBRECHEN_NACH_MS);
  }
  function hinweisAus() {
    clearTimeout(hinweisTimer); clearTimeout(abbrechenTimer);
    if (overlay) { overlay.hidden = true; overlay.querySelector(".erp-warten-abbrechen").hidden = true; }
    document.body.classList.remove("erp-beschaeftigt");
  }
  ERP.warten = {zeigen: hinweisZeigen, aus: hinweisAus};

  // ---------------------------------------------------------------- Schaltflächen sperren/freigeben
  function knoepfe(form) {
    var liste = Array.prototype.slice.call(form.querySelectorAll("button:not([type=button]):not([type=reset]), input[type=submit], input[type=image]"));
    if (form.id) liste = liste.concat(Array.prototype.slice.call(document.querySelectorAll('[form="' + form.id + '"][type=submit], button[form="' + form.id + '"]:not([type=button])')));
    return liste;
  }
  function sperren(form, submitter) {
    knoepfe(form).forEach(function (k) {
      if (k.disabled) return;
      k.disabled = true;
      k.dataset.erpGesperrt = "1";
    });
    if (submitter && submitter.tagName === "BUTTON" && !submitter.querySelector(".erp-knopf-spinner")) {
      var s = document.createElement("span");
      s.className = "spinner-border spinner-border-sm ms-1 erp-knopf-spinner";
      s.setAttribute("aria-hidden", "true");
      submitter.appendChild(s);
    }
    form.setAttribute("aria-busy", "true");
  }
  function freigeben(form, neuesTokenSetzen) {
    knoepfe(form).forEach(function (k) {
      if (k.dataset.erpGesperrt) { k.disabled = false; delete k.dataset.erpGesperrt; }
      var s = k.querySelector && k.querySelector(".erp-knopf-spinner");
      if (s) s.remove();
    });
    delete form.dataset.erpGesendet;
    form.removeAttribute("aria-busy");
    if (neuesTokenSetzen) {
      var t = form.querySelector('input[name="' + FELD + '"]');
      if (t) t.value = neuesToken();
    }
  }
  var downloadTimer = null;
  function allesFreigeben(neuesTokenSetzen) {
    clearInterval(downloadTimer);
    hinweisAus();
    document.querySelectorAll("form[data-erp-gesendet]").forEach(function (f) { freigeben(f, neuesTokenSetzen); });
  }
  ERP.formularFreigeben = freigeben;

  // ---------------------------------------------------------------- zentrale Absende-Behandlung
  document.addEventListener("submit", function (ev) {
    var form = ev.target;
    if (!(form instanceof HTMLFormElement) || ev.defaultPrevented) return;
    var methode = ((ev.submitter && ev.submitter.getAttribute("formmethod")) || form.getAttribute("method") || "get").toLowerCase();
    if (methode !== "post" || form.hasAttribute("data-erp-ohne-sperre")) return;

    if (form.dataset.erpGesendet) { ev.preventDefault(); return; }  // Doppelklick, Enter + Klick …
    form.dataset.erpGesendet = "1";

    var token = null;
    if (!form.hasAttribute("data-erp-wiederholbar")) {
      var feld = form.querySelector('input[name="' + FELD + '"]');
      if (!feld) {
        feld = document.createElement("input");
        feld.type = "hidden"; feld.name = FELD; feld.value = neuesToken();
        form.appendChild(feld);
      }
      token = feld.value;
    }
    // Wert der gedrückten Schaltfläche erhalten (gesperrte Schaltflächen werden nicht mitgesendet)
    form.querySelectorAll("input[data-erp-submitter]").forEach(function (x) { x.remove(); });
    var sub = ev.submitter;
    if (sub && sub.name) {
      var kopie = document.createElement("input");
      kopie.type = "hidden"; kopie.name = sub.name; kopie.value = sub.value; kopie.dataset.erpSubmitter = "1";
      form.appendChild(kopie);
    }
    if (form.hasAttribute("data-erp-ajax")) return;  // AJAX-Formulare sperren selbst (siehe unten)

    var neuesFenster = ((sub && sub.getAttribute("formtarget")) || form.target || "").toLowerCase() === "_blank";
    setTimeout(function () { sperren(form, sub); }, 0);
    if (neuesFenster) { setTimeout(function () { freigeben(form, true); }, 3000); return; }
    hinweisZeigen();
    if (token) {
      // Download erkennen: die Seite bleibt stehen, der Server meldet „fertig" per Cookie
      clearInterval(downloadTimer);
      downloadTimer = setInterval(function () {
        if (cookie(COOKIE) === token) { allesFreigeben(true); }
      }, 400);
    }
  }, false);

  // Zurück-Taste / bfcache: Seite kommt aus dem Zwischenspeicher – Sperre und Hinweis aufheben (Token bleibt,
  // damit ein erneutes Absenden derselben Seite serverseitig als Doppel erkannt wird)
  window.addEventListener("pageshow", function (ev) { if (ev.persisted) allesFreigeben(false); });

  // ---------------------------------------------------------------- fetch mit Schutz
  /* ERP.senden(url, {method, body, knopf, json, token, headers}) → Promise<Response>
   * - setzt X-CSRFToken, X-Requested-With und X-ERP-Einmal (neues Token je Aufruf, außer token: … wird übergeben)
   * - sperrt optional eine Schaltfläche, solange der Request läuft (zweiter Klick wird ignoriert) */
  ERP.senden = function (url, opt) {
    opt = opt || {};
    var knopf = opt.knopf;
    if (knopf && knopf.dataset.erpLaeuft) return Promise.reject(new Error("läuft bereits"));
    var kopf = new Headers(opt.headers || {});
    kopf.set("X-Requested-With", "XMLHttpRequest");
    var methode = (opt.method || (opt.body ? "POST" : "GET")).toUpperCase();
    if (methode !== "GET" && methode !== "HEAD") {
      kopf.set("X-CSRFToken", csrfToken());
      kopf.set("X-ERP-Einmal", opt.token || neuesToken());
    }
    var body = opt.body;
    if (opt.json !== undefined) { body = JSON.stringify(opt.json); kopf.set("Content-Type", "application/json"); }
    if (knopf) { knopf.dataset.erpLaeuft = "1"; knopf.disabled = true; knopf.setAttribute("aria-busy", "true"); }
    return fetch(url, {method: methode, body: body, headers: kopf, credentials: "same-origin"})
      .finally(function () {
        if (knopf) { delete knopf.dataset.erpLaeuft; knopf.disabled = false; knopf.removeAttribute("aria-busy"); }
      });
  };

  // ---------------------------------------------------------------- AJAX-Formulare (Bereich austauschen)
  function meldungenUebernehmen(doc) {
    var main = document.getElementById("inhalt");
    if (!main) return;
    main.querySelectorAll(":scope > .alert.erp-ajax-meldung").forEach(function (a) { a.remove(); });
    var neu = doc.getElementById("inhalt");
    if (!neu) return;
    Array.prototype.slice.call(neu.querySelectorAll(":scope > .alert")).reverse().forEach(function (a) {
      a.classList.add("erp-ajax-meldung");
      main.insertBefore(document.importNode(a, true), main.firstChild);
    });
  }
  function bereichErsetzen(selektor, html) {
    var doc = new DOMParser().parseFromString(html, "text/html");
    var alt = document.querySelector(selektor), neu = doc.querySelector(selektor);
    if (!alt || !neu) return false;
    alt.replaceWith(document.importNode(neu, true));
    meldungenUebernehmen(doc);
    document.dispatchEvent(new CustomEvent("erp:bereich-ersetzt", {detail: {selektor: selektor}}));
    return true;
  }
  ERP.bereichErsetzen = bereichErsetzen;

  document.addEventListener("submit", function (ev) {
    var form = ev.target;
    if (!(form instanceof HTMLFormElement) || !form.hasAttribute("data-erp-ajax") || !window.fetch || !window.DOMParser) return;
    if (ev.defaultPrevented && !form.dataset.erpGesendet) return;
    ev.preventDefault();
    var ziel = form.getAttribute("data-erp-ajax");
    var methode = (form.getAttribute("method") || "get").toUpperCase();
    var daten = new FormData(form);
    var url = form.getAttribute("action") || window.location.pathname;
    var anfrage;
    if (methode === "GET") {
      var q = new URLSearchParams(daten).toString();
      url = url.split("?")[0] + (q ? "?" + q : "");
      anfrage = fetch(url, {headers: {"X-Requested-With": "XMLHttpRequest"}, credentials: "same-origin"});
    } else {
      var t = daten.get(FELD);
      anfrage = ERP.senden(url, {method: methode, body: daten, token: t || undefined, knopf: ev.submitter || null});
    }
    form.setAttribute("aria-busy", "true");
    anfrage.then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.text().then(function (html) {
        if (!bereichErsetzen(ziel, html)) throw new Error("Bereich fehlt");
        if (methode === "GET") history.replaceState(null, "", url);
        else if (r.redirected && r.url) history.replaceState(null, "", r.url);
      });
    }).catch(function () {
      // Rückfall: normales Absenden (ohne erneute AJAX-Behandlung)
      form.removeAttribute("data-erp-ajax");
      delete form.dataset.erpGesendet;
      form.querySelectorAll("input[data-erp-submitter]").forEach(function (x) { x.remove(); });
      if (ev.submitter && form.requestSubmit) form.requestSubmit(ev.submitter); else form.submit();
    }).finally(function () {
      form.removeAttribute("aria-busy");
      delete form.dataset.erpGesendet;
    });
  });

  // Suchfelder mit data-erp-suche: während der Eingabe (verzögert) absenden – ideal mit data-erp-ajax
  var sucheTimer = null;
  document.addEventListener("input", function (ev) {
    var el = ev.target, form = el && el.form;
    if (!form || !el.hasAttribute || !el.hasAttribute("data-erp-suche")) return;
    clearTimeout(sucheTimer);
    sucheTimer = setTimeout(function () { if (form.requestSubmit) form.requestSubmit(); }, 350);
  });

  /* AJAX-Links: Links innerhalb eines Bereichs mit data-erp-ajax-links="#ziel" (Seitenwechsel, Kategorie-Filter)
   * laden nur den Bereich #ziel neu. Neue Tabs (Strg/Mittelklick), fremde Adressen und Downloads bleiben normal. */
  function bereichLaden(selektor, url, verlauf) {
    return fetch(url, {headers: {"X-Requested-With": "XMLHttpRequest"}, credentials: "same-origin"})
      .then(function (r) {
        if (!r.ok || (r.headers.get("Content-Type") || "").indexOf("text/html") !== 0) throw new Error(r.status);
        return r.text();
      })
      .then(function (html) {
        if (!bereichErsetzen(selektor, html)) throw new Error("Bereich fehlt");
        if (verlauf) {
          if (!history.state) history.replaceState({erpBereich: selektor}, "");  // Rückweg zur Ausgangsseite
          history.pushState({erpBereich: selektor}, "", url);
        }
      });
  }
  ERP.bereichLaden = bereichLaden;
  document.addEventListener("click", function (ev) {
    var a = ev.target.closest && ev.target.closest("a[href]");
    if (!a || ev.defaultPrevented || ev.button !== 0 || ev.ctrlKey || ev.metaKey || ev.shiftKey || ev.altKey) return;
    var bereich = a.closest("[data-erp-ajax-links]");
    if (!bereich || a.target || a.hasAttribute("download") || !window.fetch || !window.DOMParser) return;
    var ziel = new URL(a.href, location.href);
    if (ziel.origin !== location.origin || ziel.pathname !== location.pathname) return;  // nur Filter derselben Seite
    ev.preventDefault();
    bereichLaden(bereich.getAttribute("data-erp-ajax-links"), ziel.href, true)
      .catch(function () { location.href = ziel.href; });
  });
  window.addEventListener("popstate", function (ev) {
    if (ev.state && ev.state.erpBereich) {
      bereichLaden(ev.state.erpBereich, location.href, false).catch(function () { location.reload(); });
    }
  });

  // Filterformulare mit data-erp-auto: Auswahl ändern = sofort absenden
  document.addEventListener("change", function (ev) {
    var el = ev.target, form = el && el.form;
    if (form && form.hasAttribute("data-erp-auto") && (el.tagName === "SELECT" || el.type === "checkbox" || el.type === "radio")) {
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    }
  });
})();
