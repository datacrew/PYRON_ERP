/* Scan-Komponente (Feature 15): Barcode/QR-Code per Gerätekamera einlesen.
   Schaltflächen mit data-scan-ziel="#feld" werden nur eingeblendet, wenn der Browser die BarcodeDetector-API und
   die Kamera im sicheren Kontext (HTTPS) anbietet. Handscanner arbeiten unabhängig davon als Tastatur im Feld.
   Nach erfolgreichem Scan wird der Wert eingetragen; hat das Feld data-scan-absenden, wird das Formular gesendet,
   sonst springt der Fokus wie bei „Enter“ zum nächsten Schritt (data-scan-weiter="#feld"). */
(function () {
  "use strict";
  var FORMATE = ["code_128", "code_39", "code_93", "ean_13", "ean_8", "upc_a", "upc_e", "itf", "qr_code", "data_matrix"];
  var unterstuetzt = window.isSecureContext && "BarcodeDetector" in window && navigator.mediaDevices &&
    typeof navigator.mediaDevices.getUserMedia === "function";
  var dialog, video, hinweis, strom, laeuft = false, zielFeld = null;

  function dialogAnlegen() {
    if (dialog) return;
    dialog = document.createElement("div");
    dialog.className = "modal fade scan-dialog";
    dialog.id = "scan-dialog";
    dialog.tabIndex = -1;
    dialog.setAttribute("aria-labelledby", "scan-dialog-titel");
    dialog.innerHTML = '<div class="modal-dialog modal-dialog-centered modal-fullscreen-sm-down"><div class="modal-content">' +
      '<div class="modal-header py-2"><h2 class="modal-title h6" id="scan-dialog-titel"><i class="bi bi-camera me-1"></i>Code scannen</h2>' +
      '<button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Schließen"></button></div>' +
      '<div class="modal-body"><div class="scan-rahmen"><video playsinline muted></video></div>' +
      '<p class="small text-muted mt-2 mb-0" aria-live="polite">Barcode oder QR-Code in den grünen Rahmen halten.</p></div>' +
      '<div class="modal-footer py-2"><button type="button" class="btn btn-outline-secondary w-100" data-bs-dismiss="modal">Abbrechen</button></div>' +
      '</div></div>';
    document.body.appendChild(dialog);
    video = dialog.querySelector("video");
    hinweis = dialog.querySelector("[aria-live]");
    dialog.addEventListener("hidden.bs.modal", stoppen);
  }

  function stoppen() {
    laeuft = false;
    if (strom) { strom.getTracks().forEach(function (t) { t.stop(); }); strom = null; }
    if (video) video.srcObject = null;
  }

  function uebernehmen(wert) {
    var feld = zielFeld;
    stoppen();
    window.bootstrap.Modal.getOrCreateInstance(dialog).hide();
    if (!feld) return;
    feld.value = wert;
    feld.dispatchEvent(new Event("input", {bubbles: true}));
    feld.dispatchEvent(new Event("change", {bubbles: true}));
    if (navigator.vibrate) navigator.vibrate(80);
    if (feld.hasAttribute("data-scan-absenden") && feld.form) {
      if (feld.form.requestSubmit) feld.form.requestSubmit(); else feld.form.submit();
    } else if (feld.dataset.scanWeiter) {
      var weiter = document.querySelector(feld.dataset.scanWeiter);
      if (weiter) weiter.focus();
    } else {
      feld.focus();
    }
  }

  async function starten(feld) {
    zielFeld = feld;
    dialogAnlegen();
    window.bootstrap.Modal.getOrCreateInstance(dialog).show();
    hinweis.textContent = "Kamera wird gestartet …";
    try {
      var moeglich = await window.BarcodeDetector.getSupportedFormats();
      var erkenner = new window.BarcodeDetector({formats: FORMATE.filter(function (f) { return moeglich.indexOf(f) >= 0; })});
      strom = await navigator.mediaDevices.getUserMedia({video: {facingMode: "environment"}, audio: false});
      video.srcObject = strom;
      await video.play();
      hinweis.textContent = "Barcode oder QR-Code in den grünen Rahmen halten.";
      laeuft = true;
      var suchen = async function () {
        if (!laeuft) return;
        try {
          var codes = await erkenner.detect(video);
          if (codes.length && codes[0].rawValue) { uebernehmen(codes[0].rawValue.trim()); return; }
        } catch (e) { /* einzelnes Bild nicht auswertbar – weiter versuchen */ }
        window.setTimeout(suchen, 200);
      };
      suchen();
    } catch (e) {
      stoppen();
      hinweis.textContent = (e && e.name === "NotAllowedError")
        ? "Der Kamerazugriff wurde verweigert. Bitte in den Browser-Einstellungen erlauben oder den Code eintippen."
        : "Die Kamera konnte nicht gestartet werden. Bitte den Code eintippen oder einen Handscanner verwenden.";
    }
  }

  function einrichten() {
    document.querySelectorAll("[data-scan-ziel]").forEach(function (knopf) {
      if (!unterstuetzt) return;
      knopf.hidden = false;
      knopf.addEventListener("click", function () {
        var feld = document.querySelector(knopf.dataset.scanZiel);
        if (feld) starten(feld);
      });
    });
    document.querySelectorAll("[data-scan-hinweis]").forEach(function (el) {
      el.textContent = unterstuetzt
        ? "Tipp: Mit dem Kamerasymbol scannen oder einen Handscanner verwenden."
        : "Handscanner oder Tastatur verwenden – Kamera-Scan bietet dieser Browser nicht an (benötigt HTTPS und z. B. Chrome auf Android).";
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", einrichten);
  else einrichten();
})();
