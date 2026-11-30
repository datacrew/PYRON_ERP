"""Alte Tabellen ``core_rolle``/``core_recht`` entfernen; ``Rolle`` ist ab jetzt ein Proxy auf ``auth.Group``."""
import django.contrib.auth.models
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("core", "0003_gruppenprofil_rechte_uebernehmen"),
    ]

    operations = [
        migrations.DeleteModel(name="Recht"),
        migrations.DeleteModel(name="Rolle"),
        migrations.CreateModel(
            name="Rolle",
            fields=[],
            options={"verbose_name": "Berechtigungsprofil (Gruppe)",
                     "verbose_name_plural": "Berechtigungsprofile (Gruppen)",
                     "ordering": ["name"], "proxy": True, "indexes": [], "constraints": []},
            bases=("auth.group",),
            managers=[("objects", django.contrib.auth.models.GroupManager())],
        ),
    ]
