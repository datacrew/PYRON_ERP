/* Mobile-Optimierung (Feature 15): Beschriftungen für das Kartenlayout von Tabellen und Scroll-Rahmen für breite
   Tabellen. Ohne JavaScript bleibt die Seite bedienbar (Tabellen scrollen dann innerhalb ihres Rahmens). */
(function () {
  "use strict";

  function beschriften(tabelle) {
    var koepfe = Array.prototype.map.call(tabelle.querySelectorAll("thead th"), function (th) {
      return (th.dataset.label !== undefined ? th.dataset.label : th.textContent).replace(/\s+/g, " ").trim();
    });
    if (!koepfe.length) return;
    tabelle.querySelectorAll("tbody tr, tfoot tr").forEach(function (tr) {
      var spalte = 0;
      Array.prototype.forEach.call(tr.children, function (zelle) {
        if (!zelle.hasAttribute("data-label") && !zelle.hasAttribute("colspan")) {
          zelle.setAttribute("data-label", koepfe[spalte] || "");
        }
        spalte += parseInt(zelle.getAttribute("colspan") || "1", 10);
      });
    });
  }

  function einrahmen(tabelle) {
    if (tabelle.classList.contains("tabelle-karten")) return;
    var eltern = tabelle.parentElement;
    if (!eltern || eltern.classList.contains("table-responsive") || eltern.closest(".table-responsive")) return;
    var rahmen = document.createElement("div");
    rahmen.className = "table-responsive";
    eltern.insertBefore(rahmen, tabelle);
    rahmen.appendChild(tabelle);
  }

  function anwenden(bereich) {
    (bereich || document).querySelectorAll("main table.tabelle-karten").forEach(beschriften);
    (bereich || document).querySelectorAll("main table.table").forEach(einrahmen);
  }

  window.erpMobil = {anwenden: anwenden};
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { anwenden(); });
  else anwenden();
})();
