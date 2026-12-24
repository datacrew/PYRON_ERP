"""Audit-Log: protokolliert Anlage, Änderung (mit Vorher/Nachher) und Löschung aller ERP-Objekte."""
from datetime import date, datetime
from decimal import Decimal

from django.conf import settings
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_save
from django.dispatch import receiver

from .middleware import aktueller_benutzer

ERP_LABELS = {app.split(".")[-1] for app in settings.ERP_APPS}
ZUSAETZLICH = {"auth.user", "auth.group"}
AUSGESCHLOSSEN = {"core.auditlog", "core.einfuehrung", "core.einmaltoken",  # Einmal-Token: reine Technik-Tabelle
                   # Einführung: Zurücksetzen wird gezielt protokolliert
                  "jobs.job", "jobs.worker",  # technische Statuswechsel der Job-Queue (Zeitpläne werden protokolliert)
                  "shopapi.synclauf",
                  # Zeiterfassung: Zugriffs-, Korrektur- und Löschprotokoll sind selbst unveränderliche Protokolle
                  "zeiterfassung.zugriff", "zeiterfassung.zeitkorrektur", "zeiterfassung.loeschlauf",
                  "portale.portalprotokoll",
                  # P6 A3: Verlauf und Lesebestätigungen des Schichtbuchs sind selbst unveränderliche Protokolle
                  "schichtbuch.verlauf", "schichtbuch.lesebestaetigung",
                  # P6 B1: das KI-Übermittlungsprotokoll ist selbst ein unveränderliches Protokoll
                  "ki.kiprotokoll",
                  # P6 B2: das Anfrageprotokoll des KI-Assistenten ist selbst ein unveränderliches Protokoll
                  "assistent.assistentanfrage",
                  # P6 B3: das MCP-Protokoll ist selbst ein unveränderliches Protokoll
                  "mcp.mcpprotokoll",
                  # P6 B4: das KI-Aktionsprotokoll ist selbst ein unveränderliches, hash-verkettetes Protokoll
                  "ki_aktionen.kiaktionsprotokoll",
                  # P6 A5: das Bereitstelljournal ist selbst ein unveränderliches Journal (verweist auf das Lagerjournal)
                  "materialbereitstellung.bereitstellbuchung",
                  # P6 D1: das Befundprotokoll der Ausschussanalyse ist selbst ein unveränderliches Protokoll
                  "ausschuss.befundprotokoll",
                  # P6 D2: das Werkzeugprotokoll ist selbst ein unveränderliches Protokoll
                  "werkzeuge.werkzeugprotokoll",
                  # P6 D3: Benachrichtigungen sind abgeleitete, persönliche Hinweise mit eigenem unveränderlichem
                  # Protokoll – kein Audit-Log je Abgleich (keine Auswertung des Leseverhaltens)
                  "benachrichtigungen.benachrichtigung", "benachrichtigungen.einstellung",
                  "benachrichtigungen.protokoll",
                  # P6 D4: Befunde, Prüfläufe und Datenqualitätsprotokoll – Bearbeitung und Abgleich werden im eigenen
                  # unveränderlichen Protokoll geführt
                  "datenqualitaet.befund", "datenqualitaet.lauf", "datenqualitaet.protokoll",
                  # P6 D5: Szenarien, Annahmen und Simulationsläufe – Änderungen stehen im eigenen unveränderlichen
                  # Szenarioprotokoll, Läufe sind per Trigger unveränderlich
                  "szenarioplanung.szenario", "szenarioplanung.annahme", "szenarioplanung.lauf",
                  "szenarioplanung.protokoll",
                  # P6 D6: Energieerfassungen sind per Trigger unveränderlich; Erfassen, Aufteilen, Storno und die
                  # Pflege von Medien/Messstellen stehen im eigenen unveränderlichen Energieprotokoll
                  "energie.medium", "energie.messstelle", "energie.erfassung", "energie.protokoll",
                  # P6 C1: Personaldaten haben ein eigenes unveränderliches Personalprotokoll (Hash-Kette, Entgelt nur
                  # mit Recht „personal_entgelt“ sichtbar) – keine zweite Kopie im allgemein lesbaren Audit-Log
                  "personal.personalprotokoll", "personal.personalakte", "personal.vertragsstand",
                  "personal.personalunterlage",
                  # P6 C2: Qualifikationsnachweise und Schulungen haben ein eigenes Qualifikationsprotokoll (Hash-Kette)
                  "qualifikationen.qualifikationsprotokoll", "qualifikationen.nachweis", "qualifikationen.schulung",
                  "qualifikationen.teilnahme",
                  # P6 C3: Schichtpläne, Einsätze, Tausch und Abwesenheiten haben ein eigenes Schichtplanprotokoll
                  # (Hash-Kette); Abwesenheitsarten gehören nicht in das allgemein lesbare Audit-Log
                  "schichtplanung.schichtplanprotokoll", "schichtplanung.abwesenheit", "schichtplanung.tausch",
                  "schichtplanung.einsatz", "schichtplanung.plan",
                  # P6 C4: Lohnvorbereitung hat ein eigenes Lohnprotokoll (Hash-Kette); Entgelt-, Stunden- und
                  # Fehlzeitdaten je Person gehören nicht in das allgemein lesbare Audit-Log
                  "lohnvorbereitung.lohnprotokoll", "lohnvorbereitung.lohnperiode", "lohnvorbereitung.lohnposition",
                  "lohnvorbereitung.personenergebnis", "lohnvorbereitung.uebergabe", "lohnvorbereitung.erfassung",
                  "lohnvorbereitung.mindestlohnsatz", "lohnvorbereitung.lohnart", "lohnvorbereitung.exportprofil",
                  # P5 E10: eigenes Sicherheitsprotokoll; Hashes, Geheimnisse und Zähler gehören nicht ins Audit-Log
                  "core.sicherheitsprotokoll", "core.benutzersicherheit", "core.passworthistorie",
                  "core.zweifaktorgeraet", "core.wiederherstellungscode"}  # Sync-Protokolle der Marktplatz-Anbindung sind selbst ein Protokoll
IGNORIERTE_FELDER = {"last_login", "letzte_synchronisation", "letzte_anmeldung"}  # reine Zeitstempel je Anmeldung
MASKIERTE_FELDER = {"password", "passwort", "token_hash", "token_sha256", "geheimnis", "code_hash", "passwort_hash"}  # Portalbenutzer (P5 E8)


def _verfolgt(sender):
    label = sender._meta.label_lower
    if label in AUSGESCHLOSSEN:
        return False
    return sender._meta.app_label in ERP_LABELS or label in ZUSAETZLICH


def _json(wert):
    if wert is None or isinstance(wert, (bool, int, float, str, list, dict)):
        return wert
    if isinstance(wert, Decimal):
        return str(wert)
    if isinstance(wert, (date, datetime)):
        return wert.isoformat()
    return str(wert)


def _werte(instanz):
    daten = {}
    for feld in instanz._meta.concrete_fields:
        if feld.name in IGNORIERTE_FELDER:
            continue
        wert = feld.value_from_object(instanz)
        # verschlüsselt gespeicherte Geheimnisse (VerschluesseltesFeld) nie im Klartext ins Audit-Log
        geheim = feld.name in MASKIERTE_FELDER or type(feld).__name__ == "VerschluesseltesFeld"
        daten[feld.name] = ("***" if wert else "") if geheim else _json(wert)
    return daten


def _schreiben(instanz, aktion, aenderungen):
    from .models import AuditLog

    user = aktueller_benutzer()
    angemeldet = user is not None and getattr(user, "is_authenticated", False)
    AuditLog.objects.create(
        benutzer=user if angemeldet else None,
        benutzername=user.get_username() if angemeldet else "System",
        aktion=aktion,
        app_label=instanz._meta.app_label,
        modell=instanz._meta.verbose_name,
        objekt_id=str(instanz.pk),
        objekt_text=str(instanz)[:255],
        aenderungen=aenderungen,
    )


@receiver(pre_save, dispatch_uid="audit_pre_save")
def _vorher(sender, instance, raw=False, **kwargs):
    if raw or not _verfolgt(sender):
        return
    instance._audit_alt = None
    if instance.pk:
        alt = sender._base_manager.filter(pk=instance.pk).first()
        if alt is not None:
            instance._audit_alt = _werte(alt)


@receiver(post_save, dispatch_uid="audit_post_save")
def _nachher(sender, instance, created, raw=False, **kwargs):
    if raw or not _verfolgt(sender):
        return
    neu = _werte(instance)
    alt = getattr(instance, "_audit_alt", None)
    if created or alt is None:
        _schreiben(instance, "anlegen", {k: [None, v] for k, v in neu.items() if v not in (None, "")})
    else:
        diff = {k: [alt.get(k), v] for k, v in neu.items() if alt.get(k) != v}
        if diff:
            _schreiben(instance, "aendern", diff)


@receiver(post_delete, dispatch_uid="audit_post_delete")
def _geloescht(sender, instance, **kwargs):
    if _verfolgt(sender):
        _schreiben(instance, "loeschen", {k: [v, None] for k, v in _werte(instance).items()})


@receiver(m2m_changed, dispatch_uid="audit_m2m")
def _zuordnung(sender, instance, action, pk_set, **kwargs):
    if action not in ("post_add", "post_remove", "post_clear") or not _verfolgt(type(instance)):
        return
    _schreiben(instance, "zuordnung", {"aktion": action.replace("post_", ""), "ids": sorted(pk_set or [])})


# ------------------------------------------------------------------ Cache-Invalidierung (Feature 17)
# Rechte/Menü und Oberflächen-Stammdaten werden im Django-Cache gehalten (apps.core.cache). Jede Änderung,
# die Rechte oder Menü beeinflussen kann, macht die Einträge sofort ungültig.

def _rechte_relevant_m2m():
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group

    User = get_user_model()
    return {User.groups.through, User.user_permissions.through, Group.permissions.through}


@receiver(m2m_changed, dispatch_uid="cache_rechte_m2m")
def _cache_rechte_m2m(sender, action, **kwargs):
    if action in ("post_add", "post_remove", "post_clear") and sender in _rechte_relevant_m2m():
        from .cache import rechte_invalidieren

        rechte_invalidieren()


@receiver(post_save, dispatch_uid="cache_post_save")
@receiver(post_delete, dispatch_uid="cache_post_delete")
def _cache_modelle(sender, raw=False, **kwargs):
    if raw:
        return
    label = sender._meta.label_lower
    if label in ("core.modul", "core.rolle", "auth.group", "auth.permission"):
        from .cache import rechte_invalidieren, stamm_invalidieren

        stamm_invalidieren("module")
        rechte_invalidieren()
    elif label == "core.mandant":
        from .cache import stamm_invalidieren

        stamm_invalidieren("mandant")


# Dashboard-Widgets (Feature 14): Jedes Widget nennt die Module (App-Labels), aus denen seine gecachten Zähler
# stammen. Ändert sich dort ein Datensatz, wird der Widget-Eintrag verworfen (zusätzlich zum Zeitablauf).
_WIDGET_KARTE = None


def _widget_karte():
    global _WIDGET_KARTE
    if _WIDGET_KARTE is None:
        from .widgets import abhaengigkeiten

        _WIDGET_KARTE = abhaengigkeiten()
    return _WIDGET_KARTE


@receiver(post_save, dispatch_uid="cache_widgets_save")
@receiver(post_delete, dispatch_uid="cache_widgets_delete")
def _cache_widgets(sender, raw=False, **kwargs):
    if raw:
        return
    schluessel = _widget_karte().get(sender._meta.app_label)
    if schluessel:
        from django.core.cache import cache
        from django.db import transaction

        cache.delete_many(schluessel)
        transaction.on_commit(lambda: cache.delete_many(schluessel))


# ------------------------------------------------------------------ Anmeldeprotokoll (Feature 4)
# Jede Anmeldung, Abmeldung und jeder Fehlversuch wird protokolliert – mit Benutzername, Anmeldeweg und IP,
# niemals mit Passwort (Django übergibt die Zugangsdaten bei Fehlversuchen bereits bereinigt; zusätzlich wird
# hier ausschließlich der Benutzername ausgewertet).
import logging  # noqa: E402

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed  # noqa: E402

_anmeldelog = logging.getLogger("apps.core.anmeldung")


def _anmeldeweg(user):
    backend = getattr(user, "backend", "") or ""
    return "LDAP" if "ldap" in backend.lower() else "lokal"


def _ip(request):
    return (request.META.get("REMOTE_ADDR") if request is not None else None) or "–"


@receiver(user_logged_in, dispatch_uid="anmeldung_erfolgreich")
def _angemeldet(sender, request, user, **kwargs):
    from . import sicherheit

    weg = _anmeldeweg(user)
    _anmeldelog.info("Anmeldung: %s (%s, IP %s)", user.get_username(), weg, _ip(request))
    sicherheit.erfolg(user, request)
    zf = getattr(request, "erp_zweiter_faktor", "") if request is not None else ""
    sicherheit.protokollieren(sicherheit.E.ANMELDUNG, benutzer=user, request=request, weg=weg,
                              text={"totp": "mit Authenticator-Code", "code": "mit Wiederherstellungscode"}.get(zf, ""))


@receiver(user_logged_out, dispatch_uid="anmeldung_abgemeldet")
def _abgemeldet(sender, request, user, **kwargs):
    if user is not None:
        from . import sicherheit

        _anmeldelog.info("Abmeldung: %s (IP %s)", user.get_username(), _ip(request))
        sicherheit.protokollieren(sicherheit.E.ABMELDUNG, benutzer=user, request=request)


@receiver(user_login_failed, dispatch_uid="anmeldung_fehlgeschlagen")
def _fehlgeschlagen(sender, credentials, request=None, **kwargs):
    from . import sicherheit

    name = str((credentials or {}).get("username", "") or "")[:150]
    _anmeldelog.warning("Fehlgeschlagene Anmeldung: %s (IP %s)", name or "–", _ip(request))
    user = sicherheit.benutzer_zu_name(name)
    if sicherheit.blockiert_abholen():
        sicherheit.protokollieren(sicherheit.E.BLOCKIERT, benutzer=user, benutzername=name, request=request)
    elif user is not None:
        sicherheit.fehlversuch(user, request=request)
    elif name:
        sicherheit.protokollieren(sicherheit.E.FEHLVERSUCH, benutzername=name, request=request,
                                  text="unbekannter Benutzername")


# ------------------------------------------------------------------ Sicherheitsrichtlinie (P5 E10)
def _richtlinie_geaendert(sender, **kwargs):
    from .sicherheit import richtlinie_cache_leeren

    richtlinie_cache_leeren()


def _richtlinie_signale():
    from .models_sicherheit import Sicherheitsrichtlinie

    post_save.connect(_richtlinie_geaendert, sender=Sicherheitsrichtlinie, dispatch_uid="sicherheitsrichtlinie_save")
    m2m_changed.connect(_richtlinie_geaendert, sender=Sicherheitsrichtlinie.zwei_faktor_gruppen.through,
                        dispatch_uid="sicherheitsrichtlinie_gruppen")


_richtlinie_signale()


@receiver(post_save, sender=settings.AUTH_USER_MODEL, dispatch_uid="sicherheit_neuer_benutzer")
def _neuer_benutzer(sender, instance, created, raw=False, **kwargs):
    """create_user() setzt das Passwort ohne set_password(): Historie und Passwortalter hier nachziehen.

    Bei set_password()+save() übernimmt Django das selbst (instance._password ist dann gesetzt)."""
    if not created or raw or getattr(instance, "_password", None) is not None:
        return
    if not instance.has_usable_password():
        return
    from .passwort_validatoren import HistorieValidator

    HistorieValidator().password_changed(None, instance)
