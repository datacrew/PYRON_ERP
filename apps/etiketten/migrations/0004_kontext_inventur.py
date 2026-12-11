"""Datenkontext „Zähletikett (Inventur)“ (B2) und Standardvorlage „Zähletikett 100 × 50“."""

from django.db import migrations, models


def anlegen(apps, schema_editor):
    from apps.etiketten.standard import standard_anlegen

    standard_anlegen(apps)


class Migration(migrations.Migration):

    dependencies = [
        ('etiketten', '0003_standardvorlagen'),
    ]

    operations = [
        migrations.AlterField(
            model_name='etikettendruck',
            name='kontext',
            field=models.CharField(choices=[('ARTIKEL', 'Artikel'), ('LAGERPLATZ', 'Lagerplatz'), ('CHARGE', 'Charge / Seriennummer'), ('WARENEINGANG', 'Wareneingang'), ('PACKSTUECK', 'Packstück (Lieferschein)'), ('INVENTUR', 'Zähletikett (Inventur)'), ('FREI', 'Frei (ohne Datenquelle)')], max_length=12, verbose_name='Datenkontext'),
        ),
        migrations.AlterField(
            model_name='etikettenvorlage',
            name='kontext',
            field=models.CharField(choices=[('ARTIKEL', 'Artikel'), ('LAGERPLATZ', 'Lagerplatz'), ('CHARGE', 'Charge / Seriennummer'), ('WARENEINGANG', 'Wareneingang'), ('PACKSTUECK', 'Packstück (Lieferschein)'), ('INVENTUR', 'Zähletikett (Inventur)'), ('FREI', 'Frei (ohne Datenquelle)')], default='ARTIKEL', help_text='Bestimmt, welche Variablen zur Verfügung stehen und wo die Vorlage angeboten wird.', max_length=12, verbose_name='Datenkontext'),
        ),
        migrations.RunPython(anlegen, migrations.RunPython.noop),
    ]
