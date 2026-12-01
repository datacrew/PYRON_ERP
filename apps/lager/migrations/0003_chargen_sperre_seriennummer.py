"""Feature 7: Chargenart (Charge/Seriennummer), Qualitätssperre und unveränderliches Chargenprotokoll.

Verlustfrei: Alle vorhandenen Chargen bleiben unverändert erhalten und werden als Art „Charge“, Status
„frei“ übernommen; Chargen seriennummernpflichtiger Artikel (falls vorhanden) werden als Seriennummer markiert.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

SQL_AN = r"""
CREATE OR REPLACE FUNCTION lager_chargenprotokoll_schutz() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'Chargenprotokoll: Eintrag % ist unveränderlich (% nicht erlaubt)', OLD.id, TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS lager_chargenprotokoll_unveraenderlich ON lager_chargenprotokoll;
CREATE TRIGGER lager_chargenprotokoll_unveraenderlich BEFORE UPDATE OR DELETE ON lager_chargenprotokoll
  FOR EACH ROW EXECUTE FUNCTION lager_chargenprotokoll_schutz();
"""

SQL_AUS = """
DROP TRIGGER IF EXISTS lager_chargenprotokoll_unveraenderlich ON lager_chargenprotokoll;
DROP FUNCTION IF EXISTS lager_chargenprotokoll_schutz();
"""


def _sql(sql):
    def run(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql, params=None)

    return run


def seriennummern_markieren(apps, schema_editor):
    Charge = apps.get_model("lager", "Charge")
    Charge.objects.filter(artikel__seriennummernpflicht=True).update(art="SERIENNUMMER")


class Migration(migrations.Migration):

    dependencies = [
        ('lager', '0002_journal_trigger'),
        ('stammdaten', '0006_chargen_seriennummern'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='charge',
            name='art',
            field=models.CharField(choices=[('CHARGE', 'Charge'), ('SERIENNUMMER', 'Seriennummer')], default='CHARGE', max_length=12, verbose_name='Art'),
        ),
        migrations.AddField(
            model_name='charge',
            name='gesperrt',
            field=models.BooleanField(default=False, editable=False, verbose_name='Gesperrt (Qualität)'),
        ),
        migrations.AddField(
            model_name='charge',
            name='gesperrt_am',
            field=models.DateTimeField(blank=True, editable=False, null=True, verbose_name='Gesperrt am'),
        ),
        migrations.AddField(
            model_name='charge',
            name='gesperrt_von',
            field=models.ForeignKey(blank=True, editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Gesperrt von'),
        ),
        migrations.AddField(
            model_name='charge',
            name='sperrgrund',
            field=models.CharField(blank=True, editable=False, max_length=300, verbose_name='Sperrgrund'),
        ),
        migrations.CreateModel(
            name='ChargenProtokoll',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('aktion', models.CharField(choices=[('GESPERRT', 'Gesperrt'), ('ENTSPERRT', 'Entsperrt')], max_length=10, verbose_name='Aktion')),
                ('grund', models.CharField(max_length=300, verbose_name='Grund')),
                ('zeitpunkt', models.DateTimeField(auto_now_add=True, verbose_name='Zeitpunkt')),
                ('benutzer', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Benutzer')),
                ('charge', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='protokoll', to='lager.charge', verbose_name='Charge')),
            ],
            options={
                'verbose_name': 'Chargenprotokoll',
                'verbose_name_plural': 'Chargenprotokoll',
                'ordering': ['-zeitpunkt', '-pk'],
            },
        ),
        migrations.RunPython(seriennummern_markieren, migrations.RunPython.noop),
        migrations.RunPython(_sql(SQL_AN), _sql(SQL_AUS)),
    ]
