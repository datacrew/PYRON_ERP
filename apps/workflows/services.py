"""Fachlogik der Workflows: Definition finden, Vorgang starten, entscheiden, eskalieren, ausführen.

Alle Zustandswechsel laufen über diese Funktionen und schreiben das Audit-Protokoll (``Workflowprotokoll``).
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.events import veroeffentlichen
from apps.core.nummernkreise import naechste_nummer
from apps.core.permissions import hat_recht

from . import benachrichtigung, sperre
from .models import (Genehmigerart, Instanzschritt, Vertretung, WorkflowFehler, Workflowdefinition,
                     Workflowinstanz, Workflowprotokoll)
from .prozesse import holen

NULL = Decimal("0.00")
S = Instanzschritt.Status
I = Workflowinstanz.Status
A = Workflowprotokoll.Aktion


def _prozess(code):
    p = holen(code)
    if p is None:
        raise WorkflowFehler(f"Unbekannter Prozess „{code}“.")
    return p


def betrag_von(prozess, obj):
    try:
        return Decimal(prozess.betrag(obj) or 0).quantize(Decimal("0.01"))
    except (TypeError, ValueError, ArithmeticError):
        return NULL


def protokoll(instanz, aktion, benutzer=None, text="", schritt=None, **daten):
    return Workflowprotokoll.objects.create(
        instanz=instanz, schritt=schritt, aktion=aktion, text=text, daten=daten,
        benutzer=benutzer if getattr(benutzer, "pk", None) else None)


# ---------------------------------------------------------------- Definition / Status

def definition_fuer(prozess, obj, betrag=None):
    """Aktive Definition mit Schritten, die für das Objekt gilt – oder ``None`` (dann keine Freigabepflicht).

    Kostenstellen-spezifische Definitionen haben Vorrang, danach gewinnt die höchste erreichte Betragsschwelle.
    """
    if isinstance(prozess, str):
        prozess = holen(prozess)
        if prozess is None:
            return None
    kandidaten = list(Workflowdefinition.objects.filter(prozess=prozess.code, aktiv=True, schritte__isnull=False)
                      .distinct())
    if not kandidaten:
        return None
    betrag = betrag_von(prozess, obj) if betrag is None else betrag
    kst = (prozess.kostenstelle(obj) or "").strip()
    passend = [d for d in kandidaten if (d.betrag_ab is None or betrag >= d.betrag_ab)
               and (not d.kostenstelle or d.kostenstelle == kst)]
    if not passend:
        return None
    return max(passend, key=lambda d: (bool(d.kostenstelle), d.betrag_ab or NULL, -d.pk))


def ist_pflichtig(obj, code):
    return definition_fuer(code, obj) is not None


def instanzen_fuer(obj):
    ct = ContentType.objects.get_for_model(obj.__class__)
    return Workflowinstanz.objects.filter(content_type=ct, objekt_id=obj.pk)


def status_fuer(obj, code=None):
    """Kompakter Status für Detailseiten: Prozess, Definition, letzte Instanz, Startbarkeit."""
    from .prozesse import fuer_objekt

    prozess = holen(code) if code else fuer_objekt(obj)
    if prozess is None:
        return None
    instanz = (instanzen_fuer(obj).filter(prozess=prozess.code).select_related("definition")
               .prefetch_related("schritte").first())
    laeuft = instanz is not None and instanz.status == I.LAEUFT
    definition = None if laeuft else definition_fuer(prozess, obj)
    if instanz is None and definition is None:
        return None
    grund = None if laeuft else prozess.startbar(obj)
    erledigt = instanz is not None and instanz.status == I.GENEHMIGT and instanz.ausgefuehrt_am is None
    return {"prozess": prozess, "definition": definition, "instanz": instanz, "laeuft": laeuft,
            "startbar": definition is not None and grund is None and not erledigt, "grund": grund,
            "offener_schritt": next((s for s in instanz.schritte.all() if s.status == S.OFFEN), None)
            if laeuft else None}


# ---------------------------------------------------------------- Vertretung / Zuständigkeit

def vertretene(user, stichtag=None):
    """Benutzer, die ``user`` am Stichtag vertritt."""
    if not getattr(user, "pk", None):
        return []
    tag = stichtag or timezone.localdate()
    if not hasattr(user, "_wf_vertretene"):
        user._wf_vertretene = list(
            get_user_model().objects.filter(workflow_vertretungen__vertreter=user, workflow_vertretungen__aktiv=True,
                                            workflow_vertretungen__von__lte=tag,
                                            workflow_vertretungen__bis__gte=tag, is_active=True)
            .prefetch_related("groups").distinct())
    return user._wf_vertretene


def _gruppen_ids(user):
    if not hasattr(user, "_wf_gruppen"):
        user._wf_gruppen = {g.pk for g in user.groups.all()}
    return user._wf_gruppen


def zustaendig(user, schritt):
    """Ist ``user`` regulär (ohne Vertretung/Eskalation) Genehmiger des Schritts?"""
    if schritt.art == Genehmigerart.BENUTZER:
        return schritt.benutzer_id == user.pk
    if schritt.art == Genehmigerart.GRUPPE:
        return schritt.gruppe_id in _gruppen_ids(user)
    return bool(schritt.modul) and hat_recht(user, schritt.modul, "freigeben")


def _eskalationsziel(user, schritt):
    return bool(schritt.eskaliert_am) and (schritt.eskalation_benutzer_id == user.pk
                                           or (schritt.eskalation_gruppe_id
                                               and schritt.eskalation_gruppe_id in _gruppen_ids(user)))


def entscheidungsrecht(user, schritt):
    """→ (darf: bool, vertretung_fuer: User|None, grund: str)."""
    if not (getattr(user, "is_authenticated", False) and user.is_active):
        return False, None, "Nicht angemeldet."
    instanz = schritt.instanz
    if instanz.status != I.LAEUFT or schritt.status != S.OFFEN:
        return False, None, "Dieser Schritt steht nicht (mehr) zur Entscheidung."
    if instanz.definition.selbstfreigabe_verboten:
        if user.pk in (instanz.gestartet_von_id, instanz.ersteller_id):
            return False, None, "Vier-Augen-Prinzip: Antragsteller bzw. Ersteller dürfen nicht selbst genehmigen."
        if instanz.schritte.filter(status=S.GENEHMIGT, erledigt_von=user).exclude(pk=schritt.pk).exists():
            return False, None, "Vier-Augen-Prinzip: Sie haben bereits eine Stufe dieses Vorgangs genehmigt."
    if zustaendig(user, schritt) or _eskalationsziel(user, schritt):
        return True, None, ""
    for v in vertretene(user):
        if zustaendig(v, schritt) or _eskalationsziel(v, schritt):
            if instanz.definition.selbstfreigabe_verboten and v.pk in (instanz.gestartet_von_id, instanz.ersteller_id):
                continue
            return True, v, ""
    return False, None, "Sie sind für diesen Schritt nicht als Genehmiger hinterlegt."


def kann_entscheiden(user, schritt):
    return entscheidungsrecht(user, schritt)[0]


def _module_mit_freigabe(user):
    from apps.core.permissions import rechte_fuer

    return sorted(m for m, aktionen in rechte_fuer(user).items() if "freigeben" in aktionen)


def meine_aufgaben(user):
    """Offene Schritte, über die ``user`` (direkt, als Vertreter oder Eskalationsziel) entscheiden kann.

    Konstante Anzahl Queries: Vertretungen + Gruppen werden einmal geladen, der Rest ist ein Queryset.
    """
    if not (getattr(user, "is_authenticated", False) and user.is_active):
        return Instanzschritt.objects.none()
    filter_ = Q()
    for u in [user, *vertretene(user)]:
        gruppen = _gruppen_ids(u)
        filter_ |= Q(art=Genehmigerart.BENUTZER, benutzer=u)
        filter_ |= Q(art=Genehmigerart.GRUPPE, gruppe__in=gruppen)
        filter_ |= Q(art=Genehmigerart.MODULRECHT, modul__in=_module_mit_freigabe(u))
        filter_ |= Q(eskaliert_am__isnull=False) & (Q(eskalation_benutzer=u) | Q(eskalation_gruppe__in=gruppen))
    eigene = Q(instanz__gestartet_von=user) | Q(instanz__ersteller_id=user.pk)
    return (Instanzschritt.objects.filter(status=S.OFFEN, instanz__status=I.LAEUFT).filter(filter_)
            .exclude(Q(instanz__definition__selbstfreigabe_verboten=True) & eigene)
            .select_related("instanz", "instanz__definition", "instanz__gestartet_von", "benutzer", "gruppe")
            .order_by("faellig_am", "instanz__gestartet_am", "pk"))


def anzahl_aufgaben(user):
    return meine_aufgaben(user).count()


# ---------------------------------------------------------------- Ablauf

def _aktivieren(instanz, schritt, benutzer=None):
    jetzt = timezone.now()
    schritt.status, schritt.aktiviert_am = S.OFFEN, jetzt
    schritt.faellig_am = jetzt + timedelta(hours=schritt.frist_stunden) if schritt.frist_stunden else None
    schritt.save(update_fields=["status", "aktiviert_am", "faellig_am"])
    protokoll(instanz, A.AKTIVIERT, benutzer, f"Zur Entscheidung: {schritt.name} ({schritt.genehmiger_text()}).",
              schritt=schritt, faellig_am=schritt.faellig_am.isoformat() if schritt.faellig_am else None)
    benachrichtigung.schritt_offen(schritt)
    veroeffentlichen("workflows.schritt_offen", instanz=instanz, schritt=schritt)


def _weiter(instanz, benutzer):
    """Nächsten wartenden Schritt aktivieren oder den Vorgang als genehmigt abschließen."""
    naechster = instanz.schritte.filter(status=S.WARTET).order_by("reihenfolge", "pk").first()
    if naechster is not None:
        _aktivieren(instanz, naechster, benutzer)
        return
    instanz.status, instanz.abgeschlossen_am = I.GENEHMIGT, timezone.now()
    instanz.save(update_fields=["status", "abgeschlossen_am"])
    protokoll(instanz, A.ABGESCHLOSSEN, benutzer, "Alle Stufen genehmigt – Freigabe erteilt.")
    benachrichtigung.abgeschlossen(instanz)
    veroeffentlichen("workflows.genehmigt", instanz=instanz, benutzer=benutzer)
    if instanz.definition.automatisch_ausfuehren:
        transaction.on_commit(lambda: ausfuehren(instanz.pk, benutzer, automatisch=True), robust=True)


def starten(obj, code, benutzer, kommentar=""):
    """Freigabe für ``obj`` anfordern. Prüft Recht, Startbarkeit und dass eine aktive Definition greift."""
    prozess = _prozess(code)
    if not hat_recht(benutzer, prozess.modul, prozess.recht_start):
        raise WorkflowFehler(f"Kein Recht „{prozess.recht_start}“ im Modul „{prozess.modul}“.")
    grund = prozess.startbar(obj)
    if grund:
        raise WorkflowFehler(grund)
    betrag = betrag_von(prozess, obj)
    definition = definition_fuer(prozess, obj, betrag)
    if definition is None:
        raise WorkflowFehler("Für diesen Vorgang ist keine Freigabe erforderlich (keine aktive Workflow-Definition).")
    if instanzen_fuer(obj).filter(prozess=code, status=I.GENEHMIGT, ausgefuehrt_am__isnull=True).exists():
        raise WorkflowFehler("Der Vorgang ist bereits genehmigt – die Aktion kann ausgeführt werden.")
    try:
        with transaction.atomic():
            instanz = Workflowinstanz.objects.create(
                nummer=naechste_nummer("WORKFLOW", timezone.localdate()), definition=definition, prozess=code,
                content_type=ContentType.objects.get_for_model(obj.__class__), objekt_id=obj.pk,
                objekt_text=str(prozess.text(obj))[:250], betrag=betrag,
                kostenstelle=(prozess.kostenstelle(obj) or "")[:20], kommentar=kommentar.strip(),
                gestartet_von=benutzer if getattr(benutzer, "pk", None) else None,
                ersteller_id=prozess.ersteller_id(obj))
            modul = prozess.modul
            schritte = []
            for d in definition.schritte.all().order_by("reihenfolge", "pk"):
                uebersprungen = d.betrag_ab is not None and betrag < d.betrag_ab
                schritte.append(Instanzschritt(
                    instanz=instanz, modul=modul, reihenfolge=d.reihenfolge, name=d.name, art=d.art,
                    benutzer_id=d.benutzer_id, gruppe_id=d.gruppe_id, betrag_ab=d.betrag_ab,
                    frist_stunden=d.frist_stunden, eskalation_benutzer_id=d.eskalation_benutzer_id,
                    eskalation_gruppe_id=d.eskalation_gruppe_id,
                    status=S.UEBERSPRUNGEN if uebersprungen else S.WARTET))
            Instanzschritt.objects.bulk_create(schritte)
            protokoll(instanz, A.GESTARTET, benutzer,
                      f"Freigabe angefordert nach „{definition.name}“ (Betrag {betrag} €)."
                      + (f" Begründung: {instanz.kommentar}" if instanz.kommentar else ""),
                      definition_id=definition.pk, betrag=str(betrag))
            for s in instanz.schritte.filter(status=S.UEBERSPRUNGEN):
                protokoll(instanz, A.UEBERSPRUNGEN, None, f"{s.name}: erst ab {s.betrag_ab} € erforderlich.",
                          schritt=s)
            veroeffentlichen("workflows.gestartet", instanz=instanz, benutzer=benutzer)
            _weiter(instanz, benutzer)
    except IntegrityError as exc:
        raise WorkflowFehler("Für diesen Vorgang läuft bereits eine Freigabe.") from exc
    return instanz


def entscheiden(schritt, benutzer, genehmigen, kommentar=""):
    """Offenen Schritt genehmigen oder ablehnen (Ablehnung nur mit Begründung)."""
    kommentar = (kommentar or "").strip()
    if not genehmigen and not kommentar:
        raise WorkflowFehler("Bitte die Ablehnung begründen.")
    with transaction.atomic():
        schritt = (Instanzschritt.objects.select_for_update().select_related("instanz__definition")
                   .get(pk=schritt.pk))
        instanz = schritt.instanz
        darf, fuer, grund = entscheidungsrecht(benutzer, schritt)
        if not darf:
            raise WorkflowFehler(grund)
        schritt.status = S.GENEHMIGT if genehmigen else S.ABGELEHNT
        schritt.erledigt_von, schritt.vertretung_fuer = benutzer, fuer
        schritt.erledigt_am, schritt.kommentar = timezone.now(), kommentar
        schritt.save(update_fields=["status", "erledigt_von", "vertretung_fuer", "erledigt_am", "kommentar"])
        zusatz = f" (in Vertretung für {fuer})" if fuer else ""
        if schritt.eskaliert_am and not zustaendig(fuer or benutzer, schritt):
            zusatz += " (als Eskalationsstufe)"
        protokoll(instanz, A.GENEHMIGT if genehmigen else A.ABGELEHNT, benutzer,
                  f"{schritt.name}{zusatz}" + (f": {kommentar}" if kommentar else ""), schritt=schritt,
                  vertretung_fuer=getattr(fuer, "pk", None))
        if genehmigen:
            _weiter(instanz, benutzer)
        else:
            instanz.schritte.filter(status=S.WARTET).update(status=S.ABGEBROCHEN)
            instanz.status, instanz.abgeschlossen_am = I.ABGELEHNT, timezone.now()
            instanz.save(update_fields=["status", "abgeschlossen_am"])
            benachrichtigung.abgeschlossen(instanz)
            veroeffentlichen("workflows.abgelehnt", instanz=instanz, benutzer=benutzer)
    return schritt


def abbrechen(instanz, benutzer, grund=""):
    """Laufenden Vorgang zurückziehen (Antragsteller oder Recht „freigeben“ im Workflow-Modul)."""
    grund = (grund or "").strip()
    with transaction.atomic():
        instanz = Workflowinstanz.objects.select_for_update().get(pk=instanz.pk)
        if instanz.status != I.LAEUFT:
            raise WorkflowFehler("Nur laufende Freigaben können abgebrochen werden.")
        if not (instanz.gestartet_von_id == benutzer.pk or hat_recht(benutzer, "workflows", "freigeben")):
            raise WorkflowFehler("Nur der Antragsteller oder ein Workflow-Verantwortlicher kann abbrechen.")
        instanz.schritte.filter(status__in=[S.WARTET, S.OFFEN]).update(status=S.ABGEBROCHEN)
        instanz.status, instanz.abgeschlossen_am = I.ABGEBROCHEN, timezone.now()
        instanz.save(update_fields=["status", "abgeschlossen_am"])
        protokoll(instanz, A.ABGEBROCHEN, benutzer, grund or "Freigabe zurückgezogen.")
    return instanz


def ausfuehren(instanz, benutzer=None, automatisch=False):
    """Hinterlegte Fachaktion nach der Genehmigung ausführen (unter Umgehung der eigenen Sperre).

    Fehler der Fachaktion (z. B. gesperrte Periode, fehlender Nummernkreis) werden protokolliert und am Vorgang
    vermerkt; die Ausführung kann später erneut angestoßen werden. Gibt ``True`` bei Erfolg zurück.
    """
    pk = getattr(instanz, "pk", instanz)
    instanz = Workflowinstanz.objects.select_related("definition").get(pk=pk)
    if instanz.status != I.GENEHMIGT:
        raise WorkflowFehler("Nur genehmigte Vorgänge können ausgeführt werden.")
    if instanz.ausgefuehrt_am:
        raise WorkflowFehler("Die Aktion wurde bereits ausgeführt.")
    prozess = _prozess(instanz.prozess)
    if benutzer is None or not getattr(benutzer, "pk", None):
        letzter = instanz.schritte.filter(status=S.GENEHMIGT).order_by("-erledigt_am", "-pk").first()
        benutzer = letzter.erledigt_von if letzter else None
    obj = prozess.objekt(instanz.objekt_id)
    try:
        if obj is None:
            raise WorkflowFehler("Der Vorgang existiert nicht mehr.")
        if betrag_von(prozess, obj) > instanz.betrag:
            raise WorkflowFehler(f"Der Betrag wurde nach dem Antrag erhöht ({betrag_von(prozess, obj)} € statt "
                                 f"{instanz.betrag} €) – bitte die Freigabe erneut anfordern.")
        with transaction.atomic(), sperre.ausfuehrung():
            prozess.ausfuehren(obj, benutzer)
            Workflowinstanz.objects.filter(pk=instanz.pk).update(ausgefuehrt_am=timezone.now(),
                                                                  ausfuehrung_fehler="")
            protokoll(instanz, A.AUSGEFUEHRT, benutzer,
                      f"{prozess.aktion_text}{' (automatisch)' if automatisch else ''}.")
        return True
    except (WorkflowFehler, *prozess.fehler) as exc:
        text = "; ".join(getattr(exc, "messages", None) or [str(exc)])
        Workflowinstanz.objects.filter(pk=instanz.pk).update(ausfuehrung_fehler=text[:2000])
        protokoll(instanz, A.FEHLER, benutzer, f"{prozess.aktion_text} fehlgeschlagen: {text}")
        if not automatisch:
            raise WorkflowFehler(f"{prozess.aktion_text} fehlgeschlagen: {text}") from exc
        return False


def fristen_pruefen(jetzt=None):
    """Überfällige offene Schritte eskalieren (falls Eskalationsziel hinterlegt) bzw. Genehmiger erinnern.

    Jeder Schritt wird genau einmal eskaliert/erinnert (``eskaliert_am``). → {"eskaliert": n, "erinnert": m}
    """
    jetzt = jetzt or timezone.now()
    erg = {"eskaliert": 0, "erinnert": 0}
    faellig = (Instanzschritt.objects.filter(status=S.OFFEN, instanz__status=I.LAEUFT, faellig_am__lt=jetzt,
                                             eskaliert_am__isnull=True)
               .select_related("instanz", "eskalation_benutzer", "eskalation_gruppe", "benutzer", "gruppe"))
    for schritt in faellig:
        with transaction.atomic():
            n = Instanzschritt.objects.filter(pk=schritt.pk, eskaliert_am__isnull=True).update(eskaliert_am=jetzt)
            if not n:
                continue
            schritt.eskaliert_am = jetzt
            if schritt.eskalation_benutzer_id or schritt.eskalation_gruppe_id:
                protokoll(schritt.instanz, A.ESKALIERT, None,
                          f"{schritt.name}: Frist überschritten – eskaliert an {schritt.eskalation_text()}.",
                          schritt=schritt)
                benachrichtigung.eskaliert(schritt)
                veroeffentlichen("workflows.eskaliert", instanz=schritt.instanz, schritt=schritt)
                erg["eskaliert"] += 1
            else:
                protokoll(schritt.instanz, A.ERINNERT, None, f"{schritt.name}: Frist überschritten – Erinnerung.",
                          schritt=schritt)
                benachrichtigung.schritt_offen(schritt, erinnerung=True)
                erg["erinnert"] += 1
    return erg


def vertretung_anlegen(benutzer, vertreter, von, bis, grund="", erstellt_von=None):
    if benutzer.pk == vertreter.pk:
        raise WorkflowFehler("Man kann sich nicht selbst vertreten.")
    if bis < von:
        raise WorkflowFehler("Das Ende liegt vor dem Beginn.")
    return Vertretung.objects.create(benutzer=benutzer, vertreter=vertreter, von=von, bis=bis, grund=grund,
                                     erstellt_von=erstellt_von)
