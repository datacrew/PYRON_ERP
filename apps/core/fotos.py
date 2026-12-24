"""Fotos zu Aufträgen (UI-Modernisierung, Punkt 5): Prüfung, Bereinigung und Ablage.

Ablauf je Datei (``foto_speichern``):
1. Größe prüfen (``ERP_FOTO_MAX_MB``, Standard 15 MB) – vor jedem Öffnen.
2. Mit Pillow öffnen und ``verify()`` – nur echte JPEG-, PNG- oder WebP-Bilder werden angenommen, unabhängig von
   Dateiendung und vom Browser gemeldetem Typ. Bildgröße begrenzt (``ERP_FOTO_MAX_PIXEL``, Schutz vor
   „Dekompressionsbomben").
3. Ausrichtung aus EXIF übernehmen (exif_transpose), auf höchstens ``ERP_FOTO_MAX_KANTE`` Pixel verkleinern und neu
   speichern (JPEG Qualität 85; PNG mit Transparenz bleibt PNG). Dabei fallen sämtliche Metadaten weg (EXIF mit
   GPS-Position, Gerät, Aufnahmezeit, XMP, Kommentare); nur das Farbprofil bleibt erhalten.
4. Vorschaubild (400 px, JPEG) für die Galerie erzeugen.
"""
import io
import os

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models.signals import post_delete

from .permissions import hat_recht

# Freigeschaltete Ziele: Kurzname in der URL → (App-Label, Modell, Modul für die Rechte, Detailansicht)
ZIELE = {
    "auftrag": ("vertrieb", "auftrag", "vertrieb", "vertrieb:auftrag"),
    "fertigungsauftrag": ("produktion", "fertigungsauftrag", "produktion", "produktion:detail"),
}
FORMATE = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
VORSCHAU_KANTE = 400


def _einstellung(name, standard):
    return getattr(settings, name, standard)


def max_bytes():
    return int(_einstellung("ERP_FOTO_MAX_MB", 15)) * 1024 * 1024


def max_dateien():
    return int(_einstellung("ERP_FOTO_MAX_DATEIEN", 20))


def ziel_zu_modell(ziel):
    if ziel not in ZIELE:
        return None, None
    app, modell, modul, _url = ZIELE[ziel]
    return ContentType.objects.get_by_natural_key(app, modell).model_class(), modul


def ziel_von_objekt(objekt):
    meta = objekt._meta
    for ziel, (app, modell, modul, _url) in ZIELE.items():
        if meta.app_label == app and meta.model_name == modell:
            return ziel, modul
    return None, None


def detail_url(ziel, objekt_id):
    from django.urls import reverse
    return reverse(ZIELE[ziel][3], args=[objekt_id])


def darf(user, modul, aktion):
    return hat_recht(user, modul, aktion)


def darf_loeschen(user, foto, modul):
    """Löschen: Recht „löschen" im Modul – oder eigenes Foto mit Recht „ändern" (Fehlgriff sofort korrigieren)."""
    if hat_recht(user, modul, "loeschen"):
        return True
    return foto.hochgeladen_von_id == getattr(user, "pk", None) and hat_recht(user, modul, "aendern")


def fotos_zu(objekt):
    from .models_anhang import Auftragsfoto
    ct = ContentType.objects.get_for_model(type(objekt))
    return Auftragsfoto.objects.filter(content_type=ct, objekt_id=objekt.pk).select_related("hochgeladen_von")


def _dateiname(name):
    name = os.path.basename(name or "").strip().replace("\x00", "")
    return (name or "foto")[:200]


def bild_bereinigen(datei):
    """Prüft eine hochgeladene Datei und liefert (bild_bytes, mime, endung, breite, hoehe, vorschau_bytes).

    Wirft ``ValidationError`` mit verständlicher Meldung, wenn die Datei kein zulässiges Bild ist.
    """
    from PIL import Image, ImageOps, UnidentifiedImageError

    if datei.size > max_bytes():
        raise ValidationError(f"Die Datei ist größer als {max_bytes() // (1024 * 1024)} MB.")
    if datei.size == 0:
        raise ValidationError("Die Datei ist leer.")
    max_pixel = int(_einstellung("ERP_FOTO_MAX_PIXEL", 50_000_000))
    try:
        datei.seek(0)
        with Image.open(datei) as probe:
            format_ = probe.format
            if format_ not in FORMATE:
                raise ValidationError("Nur JPEG-, PNG- oder WebP-Bilder sind erlaubt"
                                      + (f" (erkannt: {format_})." if format_ else "."))
            if probe.width * probe.height > max_pixel:
                raise ValidationError(f"Das Bild ist zu groß ({probe.width} × {probe.height} Pixel).")
            probe.verify()
        datei.seek(0)
        with Image.open(datei) as bild:
            bild.load()
            icc = bild.info.get("icc_profile")
            bild = ImageOps.exif_transpose(bild)
            kante = int(_einstellung("ERP_FOTO_MAX_KANTE", 3000))
            if max(bild.size) > kante:
                bild.thumbnail((kante, kante), Image.Resampling.LANCZOS)
            transparent = format_ == "PNG" and (bild.mode in ("RGBA", "LA") or "transparency" in bild.info)
            puffer = io.BytesIO()
            if transparent:
                bild = bild.convert("RGBA")
                # Neu gespeichert ohne pnginfo/exif – Textblöcke und Metadaten der Quelle fallen weg
                bild.save(puffer, "PNG", optimize=True, icc_profile=icc)
                mime, endung = "image/png", "png"
            else:
                bild = _als_rgb(bild)
                bild.save(puffer, "JPEG", quality=85, optimize=True, progressive=True, icc_profile=icc)
                mime, endung = "image/jpeg", "jpg"
            breite, hoehe = bild.size
            klein = _als_rgb(bild.copy())
            klein.thumbnail((VORSCHAU_KANTE, VORSCHAU_KANTE), Image.Resampling.LANCZOS)
            vorschau = io.BytesIO()
            klein.save(vorschau, "JPEG", quality=80, optimize=True)
    except ValidationError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError):
        raise ValidationError("Die Datei ist kein lesbares Bild (JPEG, PNG oder WebP).")
    except (OSError, SyntaxError, ValueError):
        raise ValidationError("Die Bilddatei ist beschädigt oder unvollständig.")
    return puffer.getvalue(), mime, endung, breite, hoehe, vorschau.getvalue()


def _als_rgb(bild):
    from PIL import Image
    if bild.mode == "RGB":
        return bild
    if bild.mode in ("RGBA", "LA", "P"):
        bild = bild.convert("RGBA")
        hintergrund = Image.new("RGB", bild.size, (255, 255, 255))
        hintergrund.paste(bild, mask=bild.split()[-1])
        return hintergrund
    return bild.convert("RGB")


def foto_speichern(objekt, datei, user, beschreibung=""):
    from .models_anhang import Auftragsfoto
    inhalt, mime, endung, breite, hoehe, vorschau = bild_bereinigen(datei)
    foto = Auftragsfoto(content_type=ContentType.objects.get_for_model(type(objekt)), objekt_id=objekt.pk,
                        dateiname=_dateiname(datei.name), mime=mime, groesse=len(inhalt), breite=breite,
                        hoehe=hoehe, beschreibung=(beschreibung or "").strip()[:200], hochgeladen_von=user)
    foto.datei.save(f"foto.{endung}", ContentFile(inhalt), save=False)
    foto.vorschau.save("vorschau.jpg", ContentFile(vorschau), save=False)
    try:
        foto.save()
    except Exception:
        foto.dateien_loeschen()
        raise
    return foto


# ---------------------------------------------------------------- Aufräumen beim Löschen
def _nach_loeschen_foto(sender, instance, **kwargs):
    # Erst nach erfolgreichem Commit löschen – bei Rollback bleiben Zeile und Datei zusammen erhalten
    transaction.on_commit(instance.dateien_loeschen)


def _nach_loeschen_ziel(sender, instance, **kwargs):
    from .models_anhang import Auftragsfoto
    ct = ContentType.objects.get_for_model(sender)
    for foto in Auftragsfoto.objects.filter(content_type=ct, objekt_id=instance.pk):
        foto.delete()


def anbinden():
    from django.apps import apps
    from .models_anhang import Auftragsfoto
    post_delete.connect(_nach_loeschen_foto, sender=Auftragsfoto, dispatch_uid="erp_foto_dateien")
    for ziel, (app, modell, _modul, _url) in ZIELE.items():
        try:
            m = apps.get_model(app, modell)
        except LookupError:
            continue
        post_delete.connect(_nach_loeschen_ziel, sender=m, dispatch_uid=f"erp_foto_ziel_{ziel}")
