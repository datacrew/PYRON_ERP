"""P5 E10: legt die Sicherheitsrichtlinie mit den Startwerten aus den Einstellungen an.

2FA-Pflichtgruppen sind die vorhandenen Berechtigungsprofile aus ERP_2FA_GRUPPEN
(Standard: Administrator, Buchhaltung, Leitung).
"""
from django.conf import settings
from django.db import migrations


def anlegen(apps, schema_editor):
    from apps.core.sicherheit import startwerte

    Richtlinie = apps.get_model("core", "Sicherheitsrichtlinie")
    Group = apps.get_model("auth", "Group")
    obj, neu = Richtlinie.objects.get_or_create(pk=1, defaults=startwerte())
    if neu:
        obj.zwei_faktor_gruppen.set(Group.objects.filter(name__in=list(getattr(settings, "ERP_2FA_GRUPPEN", []))))


class Migration(migrations.Migration):
    dependencies = [("core", "0009_sicherheit_trigger"), ("auth", "0012_alter_user_first_name_max_length")]
    operations = [migrations.RunPython(anlegen, migrations.RunPython.noop)]
