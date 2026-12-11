"""Inventur-Ausbau (B2): Inventurart, Zone, Verfahren (Sperre/Fortschreibung), Blind- und Zweitzählung,
Zählaufträge, Bewertung und unveränderliches Inventurprotokoll; Zone am Lagerplatz."""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


def zaehlungen_uebernehmen(apps, schema_editor):
    """Bisherige Zählmengen (istmenge) als Erstzählung übernehmen."""
    InventurPosition = apps.get_model("lager", "InventurPosition")
    InventurPosition.objects.filter(istmenge__isnull=False, zaehlung1__isnull=True).update(
        zaehlung1=models.F("istmenge"))


class Migration(migrations.Migration):

    dependencies = [
        ('lager', '0003_chargen_sperre_seriennummer'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='InventurProtokoll',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('aktion', models.CharField(choices=[('ANGELEGT', 'Inventur angelegt'), ('GEZAEHLT', 'Gezählt'), ('NACHTRAG', 'Position nachgetragen'), ('ZWEITZAEHLUNG', 'Zweitzählung ausgelöst'), ('AUFTRAG_FERTIG', 'Zählauftrag abgeschlossen'), ('ABGESCHLOSSEN', 'Zählung abgeschlossen'), ('ZURUECK', 'Zurück in Zählung'), ('GEBUCHT', 'Differenz gebucht'), ('FREIGEGEBEN', 'Freigegeben'), ('STORNIERT', 'Storniert')], max_length=15, verbose_name='Aktion')),
                ('zaehlung', models.PositiveSmallIntegerField(blank=True, null=True, verbose_name='Zählung')),
                ('menge', models.DecimalField(blank=True, decimal_places=3, max_digits=14, null=True, verbose_name='Menge')),
                ('sollmenge', models.DecimalField(blank=True, decimal_places=3, max_digits=14, null=True, verbose_name='Buchbestand')),
                ('wert', models.DecimalField(blank=True, decimal_places=2, max_digits=14, null=True, verbose_name='Wert')),
                ('text', models.CharField(blank=True, max_length=300, verbose_name='Text')),
                ('zeitpunkt', models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='Zeitpunkt')),
            ],
            options={
                'verbose_name': 'Inventurprotokoll',
                'verbose_name_plural': 'Inventurprotokoll',
                'ordering': ['zeitpunkt', 'pk'],
            },
        ),
        migrations.CreateModel(
            name='Zaehlauftrag',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nummer', models.PositiveSmallIntegerField(verbose_name='Auftrag')),
                ('bezeichnung', models.CharField(max_length=100, verbose_name='Bezeichnung')),
                ('zone', models.CharField(blank=True, max_length=20, verbose_name='Zone')),
                ('status', models.CharField(choices=[('OFFEN', 'Offen'), ('ABGESCHLOSSEN', 'Abgeschlossen')], default='OFFEN', max_length=13, verbose_name='Status')),
                ('abgeschlossen_am', models.DateTimeField(blank=True, null=True, verbose_name='Abgeschlossen am')),
            ],
            options={
                'verbose_name': 'Zählauftrag',
                'verbose_name_plural': 'Zählaufträge',
                'ordering': ['inventur', 'nummer'],
            },
        ),
        migrations.AlterModelOptions(
            name='inventurposition',
            options={'ordering': ['lagerplatz__code', 'artikel__artikelnummer', 'pk'], 'verbose_name': 'Inventurposition', 'verbose_name_plural': 'Inventurpositionen'},
        ),
        migrations.AddField(
            model_name='inventur',
            name='abgeschlossen_am',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Zählung abgeschlossen am'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='abgeschlossen_von',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Zählung abgeschlossen von'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='art',
            field=models.CharField(choices=[('STICHTAG', 'Stichtagsinventur'), ('PERMANENT', 'Permanente Inventur')], default='STICHTAG', max_length=10, verbose_name='Inventurart'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='artikel_praefix',
            field=models.CharField(blank=True, help_text='Optionaler Artikelbereich (z. B. für die permanente Inventur).', max_length=40, verbose_name='Artikelnummer beginnt mit'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='blindzaehlung',
            field=models.BooleanField(default=True, help_text='Zähler sehen den Buchbestand nicht.', verbose_name='Blindzählung'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='storniert_am',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Storniert am'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='storniert_von',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Storniert von'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='storno_grund',
            field=models.CharField(blank=True, max_length=300, verbose_name='Stornogrund'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='toleranz_prozent',
            field=models.DecimalField(decimal_places=2, default=0, help_text='Abweichungen bis zu diesem Prozentsatz des Buchbestands lösen keine Zweitzählung aus. 0 = jede Abweichung.', max_digits=5, verbose_name='Toleranz für Zweitzählung (%)'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='verfahren',
            field=models.CharField(choices=[('FORTSCHREIBUNG', 'Fortschreibung (Bewegungen während der Zählung verrechnen)'), ('SPERRE', 'Buchungssperre während der Zählung')], default='FORTSCHREIBUNG', max_length=15, verbose_name='Bestandsbuchungen während der Zählung'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='zone',
            field=models.CharField(blank=True, help_text='Nur Lagerplätze dieser Zone zählen. Leer = ganzer Lagerort.', max_length=20, verbose_name='Zone'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='zweitzaehlung',
            field=models.BooleanField(default=True, verbose_name='Zweitzählung bei Abweichung'),
        ),
        migrations.AddField(
            model_name='inventur',
            name='zweitzaehlung_anderer_zaehler',
            field=models.BooleanField(default=False, help_text='Die Zweitzählung muss von einer anderen Person als die Erstzählung erfasst werden.', verbose_name='Zweitzählung durch andere Person'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='bewegung',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='lager.lagerbewegung', verbose_name='Korrekturbuchung'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='bewertungspreis',
            field=models.DecimalField(blank=True, decimal_places=4, max_digits=14, null=True, verbose_name='Bestandspreis'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='nachtrag',
            field=models.BooleanField(default=False, verbose_name='Nachtrag (beim Zählen gefunden)'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='soll_bei_zaehlung',
            field=models.DecimalField(blank=True, decimal_places=3, max_digits=14, null=True, verbose_name='Buchbestand bei Zählung'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='wert_differenz',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=14, null=True, verbose_name='Wert der Differenz'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='wert_ist',
            field=models.DecimalField(blank=True, decimal_places=2, max_digits=14, null=True, verbose_name='Inventurwert'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='zaehlung1',
            field=models.DecimalField(blank=True, decimal_places=3, max_digits=14, null=True, verbose_name='Erstzählung'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='zaehlung1_am',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Erstzählung am'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='zaehlung1_von',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Erstzählung von'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='zaehlung2',
            field=models.DecimalField(blank=True, decimal_places=3, max_digits=14, null=True, verbose_name='Zweitzählung'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='zaehlung2_am',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Zweitzählung am'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='zaehlung2_von',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Zweitzählung von'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='zweitzaehlung_noetig',
            field=models.BooleanField(default=False, verbose_name='Zweitzählung nötig'),
        ),
        migrations.AddField(
            model_name='lagerplatz',
            name='zone',
            field=models.CharField(blank=True, db_index=True, help_text='Zählzone für die Inventur (z. B. Regalgang „A“). Leer = ohne Zone.', max_length=20, verbose_name='Zone'),
        ),
        migrations.AlterField(
            model_name='inventur',
            name='gebucht_am',
            field=models.DateTimeField(blank=True, null=True, verbose_name='Freigegeben am'),
        ),
        migrations.AlterField(
            model_name='inventur',
            name='gebucht_von',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Freigegeben von'),
        ),
        migrations.AlterField(
            model_name='inventur',
            name='status',
            field=models.CharField(choices=[('OFFEN', 'In Zählung'), ('FREIGABE', 'Zur Freigabe'), ('GEBUCHT', 'Freigegeben und gebucht'), ('STORNIERT', 'Storniert')], default='OFFEN', max_length=10, verbose_name='Status'),
        ),
        migrations.AddIndex(
            model_name='inventur',
            index=models.Index(fields=['lagerort', 'status'], name='lager_inv_ort_status'),
        ),
        migrations.AddField(
            model_name='inventurprotokoll',
            name='benutzer',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Benutzer'),
        ),
        migrations.AddField(
            model_name='inventurprotokoll',
            name='inventur',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='protokoll', to='lager.inventur'),
        ),
        migrations.AddField(
            model_name='inventurprotokoll',
            name='position',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='protokoll', to='lager.inventurposition'),
        ),
        migrations.AddField(
            model_name='zaehlauftrag',
            name='abgeschlossen_von',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Abgeschlossen von'),
        ),
        migrations.AddField(
            model_name='zaehlauftrag',
            name='inventur',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='auftraege', to='lager.inventur', verbose_name='Inventur'),
        ),
        migrations.AddField(
            model_name='zaehlauftrag',
            name='zugewiesen_an',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='Zählperson'),
        ),
        migrations.AddField(
            model_name='inventurposition',
            name='zaehlauftrag',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='positionen', to='lager.zaehlauftrag', verbose_name='Zählauftrag'),
        ),
        migrations.AddConstraint(
            model_name='zaehlauftrag',
            constraint=models.UniqueConstraint(fields=('inventur', 'nummer'), name='lager_zaehlauftrag_eindeutig'),
        ),
        migrations.RunPython(zaehlungen_uebernehmen, migrations.RunPython.noop),
    ]
