"""Tests: Fotos zu Aufträgen (UI-Modernisierung, Punkt 5)."""
import io
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image

from apps.core import fotos
from apps.core.models import AuditLog, Auftragsfoto, Rolle
from apps.core.rechte import modulrechte_setzen

User = get_user_model()
TEMP_MEDIA = tempfile.mkdtemp(prefix="erp-fotos-test-")


def jpeg_mit_gps(breite=64, hoehe=32, orientierung=None):
    bild = Image.new("RGB", (breite, hoehe), (200, 30, 30))
    exif = Image.Exif()
    exif[0x010F] = "Testkamera AG"          # Hersteller
    exif[0x0132] = "2026:12:24 10:00:00"    # Aufnahmezeit
    gps = {1: "N", 2: (48.0, 8.0, 0.0), 3: "E", 4: (11.0, 34.0, 0.0)}
    exif[0x8825] = gps
    if orientierung:
        exif[0x0112] = orientierung
    puffer = io.BytesIO()
    bild.save(puffer, "JPEG", exif=exif.tobytes())
    return puffer.getvalue()


def png_transparent():
    puffer = io.BytesIO()
    Image.new("RGBA", (20, 20), (0, 0, 255, 100)).save(puffer, "PNG")
    return puffer.getvalue()


def datei(inhalt, name="foto.jpg", typ="image/jpeg"):
    return SimpleUploadedFile(name, inhalt, content_type=typ)


@override_settings(MEDIA_ROOT=TEMP_MEDIA)
class AuftragsfotoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("erp_demodaten", verbosity=0)
        from apps.produktion.models import Fertigungsauftrag
        from apps.vertrieb.models import Auftrag
        cls.auftrag = Auftrag.objects.order_by("pk").first()
        cls.fa = Fertigungsauftrag.objects.order_by("pk").first()
        cls.schreiber = User.objects.create_user("fotoschreiber", password="x")
        cls.leser = User.objects.create_user("fotoleser", password="x")
        cls.fremder = User.objects.create_user("fotofremd", password="x")
        cls.chef = User.objects.create_user("fotochef", password="x")
        for name, user, rechte in [
            ("Foto-Schreiber", cls.schreiber, {"vertrieb": ["lesen", "aendern"], "produktion": ["lesen", "aendern"]}),
            ("Foto-Leser", cls.leser, {"vertrieb": ["lesen"]}),
            ("Foto-Fremd", cls.fremder, {"einkauf": ["lesen"]}),
            ("Foto-Chef", cls.chef, {"vertrieb": ["lesen", "loeschen"]}),
        ]:
            rolle = Rolle.objects.create(name=name)
            modulrechte_setzen(rolle, rechte)
            user.groups.add(rolle)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def _hochladen(self, *dateien, ziel="auftrag", objekt=None, json=True, **extra):
        objekt = objekt or self.auftrag
        kopf = {"HTTP_ACCEPT": "application/json"} if json else {}
        kopf.update(extra)
        return self.client.post(reverse("core:foto_hochladen", args=[ziel, objekt.pk]),
                                {"fotos": list(dateien), "beschreibung": "Montage"}, **kopf)

    def test_demodaten_haben_beide_auftragsarten(self):
        self.assertIsNotNone(self.auftrag)
        self.assertIsNotNone(self.fa)

    def test_upload_entfernt_exif_und_gps_und_dreht_richtig(self):
        self.client.force_login(self.schreiber)
        r = self._hochladen(datei(jpeg_mit_gps(64, 32, orientierung=6), "IMG_0001.jpg"))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["ok"])
        foto = Auftragsfoto.objects.get()
        self.assertEqual((foto.breite, foto.hoehe), (32, 64))  # Orientierung 6 = 90° gedreht übernommen
        self.assertEqual(foto.mime, "image/jpeg")
        self.assertEqual(foto.dateiname, "IMG_0001.jpg")
        self.assertEqual(foto.beschreibung, "Montage")
        self.assertEqual(foto.hochgeladen_von, self.schreiber)
        with foto.datei.open("rb") as f:
            roh = f.read()
        with Image.open(io.BytesIO(roh)) as gespeichert:
            self.assertEqual(len(gespeichert.getexif()), 0)
            self.assertNotIn("exif", gespeichert.info)
        self.assertNotIn(b"Testkamera", roh)
        self.assertTrue(foto.vorschau.name.startswith("auftragsfotos/vorschau/"))
        self.assertTrue(AuditLog.objects.filter(modell="Auftragsfoto", objekt_id=str(foto.pk)).exists())

    def test_png_mit_transparenz_bleibt_png(self):
        self.client.force_login(self.schreiber)
        r = self._hochladen(datei(png_transparent(), "skizze.png", "image/png"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Auftragsfoto.objects.get().mime, "image/png")

    def test_kein_bild_falsches_format_und_zu_gross_werden_abgelehnt(self):
        self.client.force_login(self.schreiber)
        r = self._hochladen(datei(b"<html><script>alert(1)</script>", "boese.jpg"))
        self.assertEqual(r.status_code, 400)
        self.assertIn("kein lesbares Bild", r.json()["fehler"][0]["meldung"])
        gif = io.BytesIO()
        Image.new("RGB", (5, 5)).save(gif, "GIF")
        r = self._hochladen(datei(gif.getvalue(), "a.gif", "image/gif"))
        self.assertIn("Nur JPEG", r.json()["fehler"][0]["meldung"])
        with self.settings(ERP_FOTO_MAX_MB=0):
            r = self._hochladen(datei(jpeg_mit_gps()))
        self.assertIn("größer als", r.json()["fehler"][0]["meldung"])
        with self.settings(ERP_FOTO_MAX_PIXEL=100):
            r = self._hochladen(datei(jpeg_mit_gps()))
        self.assertIn("zu groß", r.json()["fehler"][0]["meldung"])
        with self.settings(ERP_FOTO_MAX_DATEIEN=1):
            r = self._hochladen(datei(jpeg_mit_gps()), datei(jpeg_mit_gps(), "b.jpg"))
        self.assertIn("Höchstens 1", r.json()["fehler"][0]["meldung"])
        self.assertFalse(Auftragsfoto.objects.exists())

    def test_mehrere_dateien_ohne_javascript_mit_rueckleitung(self):
        self.client.force_login(self.schreiber)
        r = self._hochladen(datei(jpeg_mit_gps()), datei(jpeg_mit_gps(), "zwei.jpg"), datei(b"kaputt", "x.jpg"),
                            json=False)
        self.assertRedirects(r, reverse("vertrieb:auftrag", args=[self.auftrag.pk]), fetch_redirect_response=False)
        self.assertEqual(Auftragsfoto.objects.count(), 2)

    def test_fertigungsauftrag(self):
        self.client.force_login(self.schreiber)
        r = self._hochladen(datei(jpeg_mit_gps()), ziel="fertigungsauftrag", objekt=self.fa)
        self.assertEqual(r.status_code, 200)
        r = self.client.get(reverse("produktion:detail", args=[self.fa.pk]))
        self.assertContains(r, "Fotos zur Dokumentation")
        self.assertContains(r, 'capture="environment"')
        self.assertContains(r, reverse("core:foto_datei", args=[Auftragsfoto.objects.get().pk]))

    def test_unbekanntes_ziel_404(self):
        self.client.force_login(self.schreiber)
        r = self.client.post(reverse("core:foto_hochladen", args=["beleg", 1]), {})
        self.assertEqual(r.status_code, 404)

    def test_rechte(self):
        self.client.force_login(self.schreiber)
        self._hochladen(datei(jpeg_mit_gps()))
        foto = Auftragsfoto.objects.get()
        url = reverse("core:foto_datei", args=[foto.pk])
        # Leser: sehen ja, hochladen/löschen nein
        self.client.force_login(self.leser)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r["Content-Type"], "image/jpeg")
        self.assertEqual(r["X-Content-Type-Options"], "nosniff")
        self.assertIn("inline", r.get("Content-Disposition", "inline"))
        self.assertEqual(self.client.get(url + "?vorschau=1").status_code, 200)
        self.assertEqual(self._hochladen(datei(jpeg_mit_gps())).status_code, 403)
        self.assertEqual(self.client.post(reverse("core:foto_loeschen", args=[foto.pk])).status_code, 403)
        seite = self.client.get(reverse("vertrieb:auftrag", args=[self.auftrag.pk]))
        self.assertNotContains(seite, "erp-foto-upload")
        self.assertNotContains(seite, reverse("core:foto_loeschen", args=[foto.pk]))
        # Ohne Vertriebsrecht: keine Auslieferung
        self.client.force_login(self.fremder)
        self.assertEqual(self.client.get(url).status_code, 403)
        # Nicht angemeldet: Anmeldung
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(self._hochladen(datei(jpeg_mit_gps())).status_code, 403)

    def test_loeschen_entfernt_dateien(self):
        self.client.force_login(self.schreiber)
        self._hochladen(datei(jpeg_mit_gps()))
        foto = Auftragsfoto.objects.get()
        speicher, bild, vorschau = foto.datei.storage, foto.datei.name, foto.vorschau.name
        self.assertTrue(speicher.exists(bild) and speicher.exists(vorschau))
        # eigenes Foto mit Recht „ändern" darf der Hochlader löschen
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("core:foto_loeschen", args=[foto.pk]), HTTP_ACCEPT="application/json")
        self.assertEqual(r.json(), {"ok": True})
        self.assertFalse(Auftragsfoto.objects.exists())
        self.assertFalse(speicher.exists(bild) or speicher.exists(vorschau))
        self.assertEqual(AuditLog.objects.filter(modell="Auftragsfoto", objekt_id=str(foto.pk)).count(), 2)

    def test_loeschrecht_fuer_fremde_fotos(self):
        self.client.force_login(self.schreiber)
        self._hochladen(datei(jpeg_mit_gps()))
        foto = Auftragsfoto.objects.get()
        self.assertTrue(fotos.darf_loeschen(self.chef, foto, "vertrieb"))
        self.assertFalse(fotos.darf_loeschen(self.leser, foto, "vertrieb"))
        self.client.force_login(self.chef)
        r = self.client.post(reverse("core:foto_loeschen", args=[foto.pk]))
        self.assertRedirects(r, reverse("vertrieb:auftrag", args=[self.auftrag.pk]), fetch_redirect_response=False)

    def test_fotos_werden_mit_dem_auftrag_entfernt(self):
        from apps.vertrieb.models import Auftrag
        self.client.force_login(self.schreiber)
        self._hochladen(datei(jpeg_mit_gps()))
        fotos._nach_loeschen_ziel(Auftrag, self.auftrag)
        self.assertFalse(Auftragsfoto.objects.exists())

    def test_einmal_token_verhindert_doppelten_upload(self):
        self.client.force_login(self.schreiber)
        token = "f0705-doppel-1234567890"
        r1 = self._hochladen(datei(jpeg_mit_gps()), HTTP_X_ERP_EINMAL=token)
        r2 = self._hochladen(datei(jpeg_mit_gps()), HTTP_X_ERP_EINMAL=token)
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.json(), r1.json())
        self.assertEqual(Auftragsfoto.objects.count(), 1)

    def test_galerie_ohne_n_plus_1(self):
        self.client.force_login(self.schreiber)
        url = reverse("vertrieb:auftrag", args=[self.auftrag.pk])
        self.client.get(url)  # Caches (ContentType, Rechte) füllen
        with CaptureQueriesContext(connection) as leer:
            self.client.get(url)
        for i in range(4):
            self._hochladen(datei(jpeg_mit_gps(), f"f{i}.jpg"))
        with CaptureQueriesContext(connection) as voll:
            r = self.client.get(url)
        self.assertEqual(r.content.decode().count("data-erp-foto="), 4)
        self.assertLessEqual(len(voll), len(leer) + 1, "Galerie lädt je Foto zusätzliche Abfragen")
        galerie = self.client.get(reverse("core:foto_galerie", args=["auftrag", self.auftrag.pk]))
        self.assertContains(galerie, "erp-galerie")
        with CaptureQueriesContext(connection) as g:
            self.client.get(reverse("core:foto_galerie", args=["auftrag", self.auftrag.pk]))
        self.assertLessEqual(len(g), 15)
