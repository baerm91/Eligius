"""Normalize dot variants (e.g. ● -> •) and merge duplicate Beizeichen entries.

Runs as a read-only dry-run preview unless --apply is passed.
"""
from datetime import datetime, timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from slg.services.beizeichen import (
    apply_beizeichen_cleanup,
    plan_beizeichen_cleanup,
)


def _default_backup_path() -> str:
    timestamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
    filename = f'beizeichen-backup-{timestamp}.json'
    dev_local = Path(settings.BASE_DIR) / 'dev-local'
    if dev_local.is_dir():
        return str(dev_local / filename)
    return str(Path(settings.BASE_DIR) / filename)


class Command(BaseCommand):
    help = (
        'Vereinheitlicht Punkt-Varianten (z. B. ● -> •) in AvBeizeichen/RvBeizeichen '
        'und führt entstehende sowie bestehende Dubletten sicher zusammen.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--expected-revision', help='Nur den geprüften Datenstand verarbeiten.')
        parser.add_argument(
            '--apply',
            action='store_true',
            help='Änderungen mit Backup und Transaktion speichern (sonst nur Vorschau).',
        )
        parser.add_argument(
            '--dots-only',
            action='store_true',
            help='Nur Punkt-/Leerzeichen-Varianten und daraus entstehende Dubletten bereinigen.',
        )
        parser.add_argument(
            '--model',
            choices=('av', 'rv', 'both'),
            default='both',
            help='Zu prüfendes Modell (av, rv oder both; Standard: both).',
        )
        parser.add_argument(
            '--backup-file',
            default=None,
            help='Pfad für die JSON-Sicherungsdatei bei --apply.',
        )

    def handle(self, *args, apply=False, dots_only=False, model='both', backup_file=None, **options):
        models = ('av', 'rv') if model == 'both' else (model,)
        include_exact_duplicates = not dots_only

        plan = plan_beizeichen_cleanup(
            models=models,
            include_exact_duplicates=include_exact_duplicates,
        )

        if options.get('expected_revision') and options['expected_revision'] != plan['revision']:
            raise CommandError('Bestand seit der Vorschau geändert. Erneut prüfen.')
        self.stdout.write(f"Revision: {plan['revision']}")
        self.stdout.write(
            f"Optionen: model={model}, include_exact_duplicates={include_exact_duplicates}"
        )

        total_groups = 0
        for key in models:
            model_plan = plan['models'][key]
            summary = model_plan['summary']
            total_groups += summary['groups']
            self.stdout.write('')
            self.stdout.write(
                f"=== {model_plan['model']} ({model_plan['total_rows']} Einträge) ==="
            )
            if not model_plan['groups']:
                self.stdout.write('  Keine Änderungen erforderlich.')
            else:
                for group in model_plan['groups']:
                    keep = group['keep']
                    keep_typ = len(keep['typ_ids'])
                    keep_obj = len(keep['obj_ids'])
                    if group['sources']:
                        self.stdout.write(
                            f"  MERGE -> {group['normalized']!r} "
                            f"(Ziel #{keep['id']} {keep['name']!r}, "
                            f"Typen: {keep_typ}, Objekte: {keep_obj}"
                            + (', wird umbenannt' if group['rename_keep'] else '')
                            + ')'
                        )
                        for src in group['sources']:
                            self.stdout.write(
                                f"    <- #{src['id']} {src['name']!r} "
                                f"(Typen: {len(src['typ_ids'])}, Objekte: {len(src['obj_ids'])})"
                            )
                    else:
                        self.stdout.write(
                            f"  RENAME #{keep['id']}: {keep['name']!r} -> {group['normalized']!r} "
                            f"(Typen: {keep_typ}, Objekte: {keep_obj})"
                        )

            if model_plan['skipped_empty']:
                self.stdout.write(
                    self.style.WARNING(
                        f"  Übersprungen (leer nach Normalisierung): {model_plan['skipped_empty']}"
                    )
                )

            if model_plan['stale_mtoa_obj_ids']:
                self.stdout.write(
                    f"  Veraltete MTOA-Zeilen mit Punkt-Variante: "
                    f"{len(model_plan['stale_mtoa_obj_ids'])}"
                )

            self.stdout.write(
                f"  Zusammenfassung {model_plan['model']}: "
                f"{summary['renames']} Umbenennung(en), "
                f"{summary['merge_groups']} Merge-Gruppe(n), "
                f"{summary['deleted_duplicates']} Dublette(n) zu löschen, "
                f"{summary['moved_typ_count']} Münztyp-FK(s) / "
                f"{summary['moved_obj_count']} Objekt-FK(s) umzuhängen, "
                f"{summary['affected_obj_count']} MTOA-Objekt(e) neu zu synchronisieren."
            )

        self.stdout.write('')
        self.stdout.write(
            f"MTOA-Objekte gesamt neu zu synchronisieren: {len(plan['all_affected_obj_ids'])}"
        )

        if not apply:
            self.stdout.write(
                self.style.WARNING(
                    'Vorschau (Dry-Run): Keine Änderungen gespeichert. '
                    'Zum Ausführen --apply übergeben.'
                )
            )
            return

        if not total_groups and not plan['all_affected_obj_ids']:
            self.stdout.write(self.style.SUCCESS('Nichts zu bereinigen.'))
            return

        target_backup = backup_file or _default_backup_path()
        result = apply_beizeichen_cleanup(
            models=models,
            include_exact_duplicates=include_exact_duplicates,
            backup_path=target_backup,
            expected_revision=plan['revision'],
        )

        self.stdout.write('')
        self.stdout.write(f"Backup geschrieben: {result['backup_path']}")
        self.stdout.write(f"Revision: {result['revision']}")
        for key in models:
            stats = result['models'][key]
            self.stdout.write(
                f"  {key.upper()}: {stats['renames']} umbenannt, "
                f"{stats['merge_groups']} Merge-Gruppe(n), "
                f"{stats['deleted_duplicates']} Dublette(n) gelöscht, "
                f"{stats['moved_typ_count']} Münztyp-FK(s) / "
                f"{stats['moved_obj_count']} Objekt-FK(s) umgehängt, "
                f"verbleibende Punkt-Varianten: {stats['remaining_dot_variants']}"
            )
        self.stdout.write(
            self.style.SUCCESS(
                f"Bereinigung abgeschlossen. MTOA synchronisiert: "
                f"{result['resynced_obj_count']} Objekt(e) "
                f"({result['mtoa_created']} neu, {result['mtoa_updated']} aktualisiert). "
                f"Verbleibende MTOA-Punkt-Varianten: {result['remaining_mtoa_dot_variants']}. "
                f"Alle Integritätsprüfungen bestanden."
            )
        )
