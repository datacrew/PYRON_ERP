"""Rollen/Rechte-Matrix → Django-Gruppen/Permissions (verlustfrei).

Für jede bisherige ``Rolle`` wird eine Django-``Group`` angelegt, die Mitglieder werden in
``user.groups`` übernommen und jede gesetzte Aktion der Rechte-Matrix wird zur Permission
``core.modul_<modul>_<aktion>``. Da jede Rolle 1:1 zu einer Gruppe wird und die Rechteprüfung
weiterhin die Vereinigung bildet, verliert oder gewinnt kein Benutzer ein Recht.

* Existiert bereits eine Django-Gruppe gleichen Namens (z. B. aus dem Django-Admin), wird die Rolle
  unter „<Name> (ERP)" angelegt – sonst erhielten deren Mitglieder ungewollt zusätzliche Rechte.
* Die Standardrollen „Einkauf" und „Lager" heißen künftig „Sachbearbeiter Einkauf" bzw. „Lagerist"
  (nur Umbenennung, Rechte unverändert; entfällt, wenn der neue Name bereits vergeben ist).
* Rückweg: Gruppen werden wieder zu Rollen. Direkt an Benutzern hängende Modulrechte lassen sich im
  alten Modell nicht abbilden und gehen beim Zurückmigrieren verloren.
"""
from django.db import migrations, models

AKTIONEN = [("lesen", "Lesen"), ("anlegen", "Anlegen"), ("aendern", "Ändern"),
            ("freigeben", "Freigeben"), ("loeschen", "Löschen")]
UMBENENNUNG = {"Einkauf": "Sachbearbeiter Einkauf", "Lager": "Lagerist"}
STANDARD = {"Administrator", "Leitung", "Sachbearbeiter Einkauf", "Lagerist", "Produktion", "Buchhaltung",
            "Vertrieb", "Fertigungsleitung", "Terminal", "Nur Lesen"}


def _ct(apps):
    ContentType = apps.get_model("contenttypes", "ContentType")
    return ContentType.objects.get_or_create(app_label="core", model="modul")[0]


def rechte_uebernehmen(apps, schema_editor):
    Rolle = apps.get_model("core", "Rolle")
    Recht = apps.get_model("core", "Recht")
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    GruppenProfil = apps.get_model("core", "GruppenProfil")
    ct = _ct(apps)
    cache = {}

    def perm(modul, aktion, label):
        codename = f"modul_{modul.code}_{aktion}"
        if codename not in cache:
            cache[codename] = Permission.objects.get_or_create(
                content_type=ct, codename=codename, defaults={"name": f"{modul.name}: {label}"})[0]
        return cache[codename]

    alte_namen = set(Rolle.objects.values_list("name", flat=True))
    for rolle in Rolle.objects.order_by("pk"):
        name = rolle.name
        ziel = UMBENENNUNG.get(name)
        if ziel and ziel not in alte_namen and not Group.objects.filter(name=ziel).exists():
            name = ziel
        if Group.objects.filter(name=name).exists():
            name = f"{name} (ERP)"
            n = 2
            while Group.objects.filter(name=name).exists():
                name, n = f"{rolle.name} (ERP {n})", n + 1
        gruppe = Group.objects.create(name=name)
        zeilen = list(Recht.objects.filter(rolle=rolle).select_related("modul"))
        # Auch Matrixzeilen ohne gesetzte Aktion gelten als „konfiguriert" (bewusst entzogen)
        GruppenProfil.objects.create(gruppe=gruppe, beschreibung=rolle.beschreibung, standard=name in STANDARD,
                                     bekannte_module=sorted({r.modul.code for r in zeilen}))
        gruppe.user_set.add(*rolle.benutzer.all())
        rechte = [perm(r.modul, a, label) for r in zeilen for a, label in AKTIONEN if getattr(r, a)]
        if rechte:
            gruppe.permissions.add(*rechte)


def rechte_zurueck(apps, schema_editor):
    Rolle = apps.get_model("core", "Rolle")
    Recht = apps.get_model("core", "Recht")
    Modul = apps.get_model("core", "Modul")
    Group = apps.get_model("auth", "Group")
    GruppenProfil = apps.get_model("core", "GruppenProfil")
    ct = _ct(apps)
    module = {m.code: m for m in Modul.objects.all()}
    aktionen = [a for a, _ in AKTIONEN]
    for gruppe in Group.objects.order_by("pk"):
        profil = GruppenProfil.objects.filter(gruppe=gruppe).first()
        matrix = {}
        for codename in gruppe.permissions.filter(content_type=ct, codename__startswith="modul_") \
                .values_list("codename", flat=True):
            code, _, aktion = codename[len("modul_"):].rpartition("_")
            if code in module and aktion in aktionen:
                matrix.setdefault(code, set()).add(aktion)
        if profil is None and not matrix:
            continue  # reine Django-Gruppe ohne ERP-Bezug
        rolle = Rolle.objects.create(name=gruppe.name[:100], beschreibung=profil.beschreibung if profil else "")
        rolle.benutzer.add(*gruppe.user_set.all())
        for code in (profil.bekannte_module if profil else []):
            if code in module:
                matrix.setdefault(code, set())
        for code, akt in matrix.items():
            Recht.objects.create(rolle=rolle, modul=module[code], **{a: a in akt for a in aktionen})


class Migration(migrations.Migration):

    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("core", "0002_mandant_glaeubiger_id"),
        # Ältere Datenmigrationen, die noch die Rechte-Matrix (core.Recht) beschreiben, laufen vorher
        ("wareneingang", "0002_rechte_phase2"),
    ]

    operations = [
        migrations.CreateModel(
            name="GruppenProfil",
            fields=[
                ("gruppe", models.OneToOneField(on_delete=models.deletion.CASCADE, primary_key=True,
                                                related_name="erp_profil", serialize=False, to="auth.group",
                                                verbose_name="Gruppe")),
                ("beschreibung", models.TextField(blank=True, verbose_name="Beschreibung")),
                ("standard", models.BooleanField(default=False, help_text="Vom System mitgeliefertes Profil (erp_profile legt es bei Bedarf neu an).", verbose_name="Standardprofil")),
                ("bekannte_module", models.JSONField(blank=True, default=list, verbose_name="Bereits konfigurierte Module")),
            ],
            options={"verbose_name": "Gruppenprofil", "verbose_name_plural": "Gruppenprofile"},
        ),
        migrations.RunPython(rechte_uebernehmen, rechte_zurueck),
    ]
