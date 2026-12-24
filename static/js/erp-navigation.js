/* Seitennavigation nach Fachbereichen (UI-Modernisierung, Punkt 1)
 * - merkt sich geöffnete Gruppen im localStorage (je Browser), der aktive Bereich ist immer offen
 * - Menüfilter: Tippen blendet nicht passende Einträge aus und öffnet Gruppen mit Treffern
 * - Tastatur: Gruppenköpfe sind Buttons (Enter/Leertaste), Pfeil hoch/runter springt zwischen Einträgen,
 *   Escape im Filter leert ihn
 * Ohne JavaScript bleibt die Navigation bedienbar: aktiver Bereich ist serverseitig geöffnet, Bootstrap-Collapse
 * funktioniert per data-Attribut.
 */
(function () {
  "use strict";
  var nav = document.getElementById("seitennavigation");
  if (!nav) return;
  var SCHLUESSEL = "erp.nav.offen";

  function lesen() {
    try { return JSON.parse(localStorage.getItem(SCHLUESSEL) || "[]"); } catch (e) { return []; }
  }
  function schreiben(liste) {
    try { localStorage.setItem(SCHLUESSEL, JSON.stringify(liste)); } catch (e) { /* privater Modus */ }
  }
  function zustandSetzen(gruppe, offen) {
    var inhalt = gruppe.querySelector(".nav-gruppe-inhalt");
    var kopf = gruppe.querySelector(".nav-gruppe-kopf");
    if (!inhalt || !kopf) return;
    inhalt.classList.toggle("show", offen);
    kopf.classList.toggle("collapsed", !offen);
    kopf.setAttribute("aria-expanded", offen ? "true" : "false");
  }

  // gespeicherten Zustand ohne Animation wiederherstellen
  var offen = lesen();
  nav.querySelectorAll(".nav-gruppe").forEach(function (g) {
    if (offen.indexOf(g.dataset.gruppe) !== -1) zustandSetzen(g, true);
  });

  nav.addEventListener("shown.bs.collapse", merken);
  nav.addEventListener("hidden.bs.collapse", merken);
  function merken() {
    if (nav.classList.contains("nav-gefiltert")) return; // Filter öffnet Gruppen nur vorübergehend
    var liste = [];
    nav.querySelectorAll(".nav-gruppe").forEach(function (g) {
      var inhalt = g.querySelector(".nav-gruppe-inhalt");
      if (inhalt && inhalt.classList.contains("show") && !g.classList.contains("nav-gruppe-aktiv")) liste.push(g.dataset.gruppe);
    });
    schreiben(liste);
  }

  // Pfeiltasten zwischen sichtbaren Links und Gruppenköpfen
  nav.addEventListener("keydown", function (ev) {
    if (ev.key !== "ArrowDown" && ev.key !== "ArrowUp") return;
    var ziele = Array.prototype.filter.call(nav.querySelectorAll(".nav-gruppe-kopf, .nav-link"), function (el) {
      return el.offsetParent !== null;
    });
    var i = ziele.indexOf(document.activeElement);
    if (i === -1) return;
    ev.preventDefault();
    var n = ev.key === "ArrowDown" ? Math.min(i + 1, ziele.length - 1) : Math.max(i - 1, 0);
    ziele[n].focus();
  });

  // Menüfilter
  var filter = document.getElementById("nav-filter");
  var leer = document.getElementById("nav-leer");
  if (filter) {
    var vorher = null;
    filter.addEventListener("input", function () {
      var q = filter.value.trim().toLowerCase();
      var treffer = 0;
      if (q && vorher === null) vorher = lesen();
      nav.classList.toggle("nav-gefiltert", !!q);
      nav.querySelectorAll(".nav-gruppe").forEach(function (g) {
        var sichtbar = 0;
        g.querySelectorAll(".nav-link").forEach(function (a) {
          var passt = !q || a.textContent.toLowerCase().indexOf(q) !== -1 ||
            g.querySelector(".nav-gruppe-kopf").textContent.toLowerCase().indexOf(q) !== -1;
          a.classList.toggle("d-none", !passt);
          if (passt) sichtbar++;
        });
        treffer += sichtbar;
        g.classList.toggle("d-none", !!q && sichtbar === 0);
        if (q) zustandSetzen(g, sichtbar > 0);
      });
      if (!q && vorher !== null) {
        nav.querySelectorAll(".nav-gruppe").forEach(function (g) {
          zustandSetzen(g, g.classList.contains("nav-gruppe-aktiv") || vorher.indexOf(g.dataset.gruppe) !== -1);
        });
        vorher = null;
      }
      if (leer) leer.classList.toggle("d-none", !q || treffer > 0);
    });
    filter.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") { filter.value = ""; filter.dispatchEvent(new Event("input")); }
      if (ev.key === "Enter") {
        ev.preventDefault();
        var erster = nav.querySelector(".nav-gruppe:not(.d-none) .nav-link:not(.d-none)");
        if (erster) erster.click();
      }
    });
  }

  // aktiven Eintrag ins Blickfeld holen (lange Menüs)
  var aktiv = nav.querySelector(".nav-link.active");
  if (aktiv && aktiv.scrollIntoView) aktiv.scrollIntoView({block: "nearest"});
})();
