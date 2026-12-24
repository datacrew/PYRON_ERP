/*
 * Browser-Schnittstellen des ERP (Punkt 4 der Oberflächenmodernisierung).
 *
 * Alles ist rein progressiv: Fehlt eine Schnittstelle (älterer Browser, kein HTTPS),
 * bleibt die Seite voll bedienbar, die zugehörige Schaltfläche wird ausgeblendet
 * oder fällt auf einen einfachen Weg zurück.
 *
 *  - Zwischenablage:   <button data-erp-kopieren="DE12 ..." data-erp-kopieren-name="IBAN">
 *                      (Templatetag {% kopieren wert "IBAN" %}); Rückfall ohne HTTPS: execCommand.
 *  - Drucken:          <button data-erp-drucken> → window.print(), Druckansicht per @media print.
 *  - Teilen:           <button data-erp-teilen hidden> → navigator.share (nur sichtbar, wenn vorhanden).
 *  - Desktop-Hinweise: <button data-erp-hinweise> auf der Benachrichtigungsseite (ausdrücklich
 *                      einzuschalten, Einstellung je Browser in localStorage "erp.hinweise").
 *                      Angezeigt wird nur „n neue Benachrichtigung(en)“, kein Inhalt, und nur
 *                      wenn der Tab im Hintergrund ist.
 *  - Bildschirm wach:  <body data-erp-wachhalten> (Hallenmonitor) → Screen Wake Lock.
 *  - Vollbild:         <button data-erp-vollbild> → Fullscreen API.
 */
(function () {
  "use strict";
  var ERP = window.ERP = window.ERP || {};
  var SCHLUESSEL_HINWEISE = "erp.hinweise";

  // ---------- Ansage für Bildschirmleser ----------
  var ansage = null;
  function ansagen(text) {
    if (!ansage) {
      ansage = document.createElement("div");
      ansage.className = "visually-hidden";
      ansage.setAttribute("aria-live", "polite");
      ansage.setAttribute("role", "status");
      document.body.appendChild(ansage);
    }
    ansage.textContent = "";
    setTimeout(function () { ansage.textContent = text; }, 30);
  }

  // ---------- Zwischenablage ----------
  function kopierenAlt(text) {
    var feld = document.createElement("textarea");
    feld.value = text;
    feld.setAttribute("readonly", "");
    feld.style.position = "fixed";
    feld.style.opacity = "0";
    document.body.appendChild(feld);
    feld.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    feld.remove();
    return ok ? Promise.resolve() : Promise.reject(new Error("Kopieren nicht möglich"));
  }
  ERP.kopieren = function (text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).catch(function () { return kopierenAlt(text); });
    }
    return kopierenAlt(text);
  };
  function rueckmeldung(knopf, ok, name) {
    var icon = knopf.querySelector(".bi");
    var alt = icon ? icon.className : null;
    if (icon) icon.className = "bi " + (ok ? "bi-check2" : "bi-x-lg");
    knopf.classList.add(ok ? "erp-kopiert" : "erp-kopierfehler");
    var text = ok ? (name || "Text") + " kopiert" : "Kopieren nicht möglich – bitte manuell markieren";
    knopf.setAttribute("title", text);
    ansagen(text);
    clearTimeout(knopf._erpZeit);
    knopf._erpZeit = setTimeout(function () {
      if (icon && alt) icon.className = alt;
      knopf.classList.remove("erp-kopiert", "erp-kopierfehler");
      knopf.setAttribute("title", (name || "Text") + " kopieren");
    }, 1800);
  }

  // ---------- Desktop-Hinweise (Web Notifications) ----------
  function hinweiseMoeglich() { return "Notification" in window && window.isSecureContext; }
  function hinweiseAn() {
    try { return localStorage.getItem(SCHLUESSEL_HINWEISE) === "an"; } catch (e) { return false; }
  }
  function hinweiseSetzen(an) {
    try { if (an) localStorage.setItem(SCHLUESSEL_HINWEISE, "an"); else localStorage.removeItem(SCHLUESSEL_HINWEISE); } catch (e) { /* privat */ }
  }
  function hinweisKnoepfe() {
    document.querySelectorAll("[data-erp-hinweise]").forEach(function (k) {
      var status = k.parentNode.querySelector("[data-erp-hinweise-status]");
      if (!hinweiseMoeglich()) {
        k.disabled = true;
        k.setAttribute("aria-pressed", "false");
        if (status) status.textContent = window.isSecureContext ? "Dieser Browser unterstützt keine Desktop-Hinweise."
                                                                : "Desktop-Hinweise sind nur über HTTPS verfügbar.";
        return;
      }
      var an = hinweiseAn() && Notification.permission === "granted";
      k.setAttribute("aria-pressed", an ? "true" : "false");
      k.classList.toggle("active", an);
      var label = k.querySelector("[data-erp-hinweise-text]");
      if (label) label.textContent = an ? "Desktop-Hinweise aus" : "Desktop-Hinweise ein";
      if (status) {
        status.textContent = Notification.permission === "denied"
          ? "Im Browser blockiert – bitte in den Website-Einstellungen erlauben."
          : (an ? "Aktiv in diesem Browser (nur wenn das ERP im Hintergrund ist)." : "");
      }
    });
  }
  function hinweisUmschalten() {
    if (!hinweiseMoeglich()) return;
    if (hinweiseAn() && Notification.permission === "granted") {
      hinweiseSetzen(false);
      hinweisKnoepfe();
      ansagen("Desktop-Hinweise ausgeschaltet");
      return;
    }
    var p = Notification.requestPermission(function () {});  // alte Safari-Signatur
    Promise.resolve(p).then(function (erg) {
      erg = erg || Notification.permission;
      hinweiseSetzen(erg === "granted");
      hinweisKnoepfe();
      ansagen(erg === "granted" ? "Desktop-Hinweise eingeschaltet" : "Desktop-Hinweise nicht erlaubt");
    });
  }
  document.addEventListener("erp:benachrichtigungen-neu", function (ev) {
    if (!hinweiseMoeglich() || !hinweiseAn() || Notification.permission !== "granted" || !document.hidden) return;
    var d = ev.detail || {};
    var glocke = document.getElementById("bn-glocke");
    try {
      var n = new Notification("PYRON ERP", {
        body: (d.ungelesen || 1) + " ungelesene Benachrichtigung(en)",
        tag: "erp-benachrichtigungen",  // ersetzt den vorherigen Hinweis statt zu stapeln
        icon: document.querySelector("link[rel=apple-touch-icon]") ? document.querySelector("link[rel=apple-touch-icon]").href : undefined
      });
      n.onclick = function () {
        window.focus();
        if (glocke && glocke.href) window.location.href = glocke.href;
        n.close();
      };
    } catch (e) { /* z. B. Android-Chrome verlangt Service-Worker-Hinweise – dann still auslassen */ }
  });

  // ---------- Bildschirm wach halten (Hallenmonitor) ----------
  var sperre = null;
  function wachHalten() {
    if (!("wakeLock" in navigator) || document.visibilityState !== "visible") return;
    navigator.wakeLock.request("screen").then(function (s) {
      sperre = s;
      document.documentElement.classList.add("erp-wach");
      s.addEventListener("release", function () { document.documentElement.classList.remove("erp-wach"); });
    }).catch(function () { /* z. B. Energiesparmodus – Anzeige läuft trotzdem */ });
  }

  // ---------- Vollbild ----------
  function vollbildAktiv() { return !!(document.fullscreenElement || document.webkitFullscreenElement); }
  function vollbildUmschalten() {
    var el = document.documentElement;
    if (vollbildAktiv()) {
      (document.exitFullscreen || document.webkitExitFullscreen).call(document);
    } else if (el.requestFullscreen) {
      el.requestFullscreen().catch(function () {});
    } else if (el.webkitRequestFullscreen) {
      el.webkitRequestFullscreen();
    }
  }
  function vollbildKnoepfe() {
    var moeglich = !!(document.fullscreenEnabled || document.webkitFullscreenEnabled);
    document.querySelectorAll("[data-erp-vollbild]").forEach(function (k) {
      k.hidden = !moeglich;
      k.setAttribute("aria-pressed", vollbildAktiv() ? "true" : "false");
      var i = k.querySelector(".bi");
      if (i) i.className = "bi " + (vollbildAktiv() ? "bi-fullscreen-exit" : "bi-arrows-fullscreen");
    });
  }

  // ---------- Klicks zentral (auch für nachgeladene Bereiche) ----------
  document.addEventListener("click", function (ev) {
    var k = ev.target.closest("[data-erp-kopieren],[data-erp-drucken],[data-erp-teilen],[data-erp-hinweise],[data-erp-vollbild]");
    if (!k) return;
    if (k.hasAttribute("data-erp-kopieren")) {
      ev.preventDefault();
      var name = k.getAttribute("data-erp-kopieren-name");
      ERP.kopieren(k.getAttribute("data-erp-kopieren"))
        .then(function () { rueckmeldung(k, true, name); }, function () { rueckmeldung(k, false, name); });
    } else if (k.hasAttribute("data-erp-drucken")) {
      ev.preventDefault();
      window.print();
    } else if (k.hasAttribute("data-erp-teilen")) {
      ev.preventDefault();
      if (!navigator.share) return;
      navigator.share({
        title: k.getAttribute("data-erp-teilen-titel") || document.title,
        url: k.getAttribute("data-erp-teilen") || window.location.href
      }).catch(function () { /* abgebrochen */ });
    } else if (k.hasAttribute("data-erp-hinweise")) {
      ev.preventDefault();
      hinweisUmschalten();
    } else if (k.hasAttribute("data-erp-vollbild")) {
      ev.preventDefault();
      vollbildUmschalten();
    }
  });

  function einrichten() {
    if (navigator.share) document.querySelectorAll("[data-erp-teilen]").forEach(function (k) { k.hidden = false; });
    hinweisKnoepfe();
    vollbildKnoepfe();
    if (document.body.hasAttribute("data-erp-wachhalten")) {
      wachHalten();
      // Die Sperre endet automatisch, wenn der Tab verborgen wird – beim Zurückkehren neu anfordern.
      document.addEventListener("visibilitychange", function () {
        if (document.visibilityState === "visible" && (!sperre || sperre.released)) wachHalten();
      });
    }
  }
  document.addEventListener("fullscreenchange", vollbildKnoepfe);
  document.addEventListener("webkitfullscreenchange", vollbildKnoepfe);
  document.addEventListener("erp:bereich-ersetzt", einrichten);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", einrichten);
  else einrichten();
})();
