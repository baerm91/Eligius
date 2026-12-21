import json
import tempfile
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command, CommandError
from django.test import TestCase
from django.urls import reverse

from slg.admin_imports import MuenztypImport
from slg.models import (
    AvBeizeichen,
    Muenztyp,
    MuenztypObjektAnzeige,
    Obj,
    RvBeizeichen,
    RvOffizin,
)
from slg.serializers import AvBeizeichenSerializer, RvBeizeichenSerializer
from slg.services.beizeichen import (
    CANONICAL_DOT,
    DOT_VARIANTS,
    normalize_beizeichen_name,
)
from slg.views.type_api import _lookup_by_name_or_nomisma


class BeizeichenNormalizationTests(TestCase):
    def test_normalize_replaces_all_dot_variants_and_preserves_meaningful_chars(self):
        for variant in DOT_VARIANTS:
            self.assertEqual(
                normalize_beizeichen_name(f'  -/R//{variant}?SISC  '),
                f'-/R//{CANONICAL_DOT}?SISC',
            )
        # Preserve ASCII period, Chi-Rho, Greek letters, element symbol, hollow circles
        for preserved in (
            '-/(stehender Storch n. r.)//-',
            '(cornucopia mit Königsbinde)/-//[monogram.01819]',
            '☧/-//ΓSISCϟ',
            '-/-//∈SIS',
            '-/-//○?◦',
        ):
            self.assertEqual(normalize_beizeichen_name(preserved), preserved)


class BeizeichenCleanupCommandTests(TestCase):
    def setUp(self):
        # Use bulk_create to insert legacy unnormalized / duplicate records bypassing save()
        self.av_dup_1, self.av_dup_2, self.av_dot = AvBeizeichen.objects.bulk_create([
            AvBeizeichen(name='LΑ'),
            AvBeizeichen(name='LΑ'),
            AvBeizeichen(name='●/A'),
        ])
        (
            self.rv_rename,
            self.rv_merge_src_a,
            self.rv_merge_target,
            self.rv_merge_src_b,
            self.rv_exact_1,
            self.rv_exact_2,
            self.rv_case_lower,
            self.rv_case_upper,
        ) = RvBeizeichen.objects.bulk_create([
            RvBeizeichen(name='-/-//●SMAQS●'),
            RvBeizeichen(name='-/-//R●?'),
            RvBeizeichen(name='-/-//R•?'),
            RvBeizeichen(name='-/-//R●?'),
            RvBeizeichen(name='?/-//-'),
            RvBeizeichen(name='?/-//-'),
            RvBeizeichen(name='c'),
            RvBeizeichen(name='C'),
        ])
        self.offizin = RvOffizin.objects.create(name='P')

        self.typ_av_dup = Muenztyp.objects.create(
            muenztyptitel='T-AV-DUP', av_beizeichen=self.av_dup_2, Objekttyp=None, Herstellung=None, workflow=None
        )
        self.typ_rename = Muenztyp.objects.create(
            muenztyptitel='T-REN', rv_beizeichen=self.rv_rename, Objekttyp=None, Herstellung=None, workflow=None
        )
        self.typ_src_a = Muenztyp.objects.create(
            muenztyptitel='T-SRC-A', rv_beizeichen=self.rv_merge_src_a, Objekttyp=None, Herstellung=None, workflow=None
        )
        self.typ_src_b = Muenztyp.objects.create(
            muenztyptitel='T-SRC-B', rv_beizeichen=self.rv_merge_src_b, Objekttyp=None, Herstellung=None, workflow=None
        )
        self.typ_target = Muenztyp.objects.create(
            muenztyptitel='T-TGT', rv_beizeichen=self.rv_merge_target, Objekttyp=None, Herstellung=None, workflow=None
        )
        self.typ_exact = Muenztyp.objects.create(
            muenztyptitel='T-EXACT', rv_beizeichen=self.rv_exact_2, Objekttyp=None, Herstellung=None, workflow=None
        )

        self.obj_direct_av = Obj.objects.create(
            invnr='AV-1', av_beizeichen=self.av_dot, Objekttyp=None, workflow=None
        )
        self.obj_direct_src = Obj.objects.create(
            invnr='RV-DIRECT',
            rv_beizeichen=self.rv_merge_src_a,
            rv_offizin=self.offizin,
            Objekttyp=None,
            workflow=None,
        )
        self.obj_inherited_src = Obj.objects.create(
            invnr='RV-INH',
            Typ=self.typ_src_b,
            rv_offizin=self.offizin,
            Objekttyp=None,
            workflow=None,
        )
        self.obj_inherited_rename = Obj.objects.create(
            invnr='RV-REN', Typ=self.typ_rename, Objekttyp=None, workflow=None
        )
        self.obj_direct_exact = Obj.objects.create(
            invnr='RV-EXACT', rv_beizeichen=self.rv_exact_1, Objekttyp=None, workflow=None
        )

        # Ensure stale MTOA text with black circle is present beforehand
        MuenztypObjektAnzeige.objects.filter(obj_id=self.obj_direct_src.pk).update(
            rv_beizeichen='-/-//R●P'
        )
        MuenztypObjektAnzeige.objects.filter(obj_id=self.obj_inherited_src.pk).update(
            rv_beizeichen='-/-//R●P'
        )
        MuenztypObjektAnzeige.objects.filter(obj_id=self.obj_inherited_rename.pk).update(
            rv_beizeichen='-/-//●SMAQS●'
        )
        MuenztypObjektAnzeige.objects.filter(obj_id=self.obj_direct_av.pk).update(
            av_beizeichen='●/A'
        )

    def test_stale_plan_and_failed_projection_preserve_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'backup.json'
            args = ['normalize_beizeichen', '--apply', '--backup-file', str(path)]
            with self.assertRaises(CommandError):
                call_command(*args, '--expected-revision', 'stale', stdout=StringIO())
            self.assertFalse(path.exists())
            with patch('slg.mtoa_sync.sync_objs_to_mtoa', side_effect=RuntimeError('sync')):
                with self.assertRaisesRegex(RuntimeError, 'sync'):
                    call_command(*args, stdout=StringIO())
            self.assertTrue(path.exists())
            self.assertEqual(AvBeizeichen.objects.count(), 3)
            self.assertEqual(RvBeizeichen.objects.count(), 8)
            with self.assertRaises(FileExistsError):
                call_command(*args, stdout=StringIO())

    def test_dry_run_makes_no_changes(self):
        out = StringIO()
        call_command('normalize_beizeichen', stdout=out)
        output = out.getvalue()
        self.assertIn('Vorschau (Dry-Run)', output)
        self.assertIn('RENAME', output)
        self.assertIn('MERGE', output)

        self.assertEqual(AvBeizeichen.objects.count(), 3)
        self.assertEqual(RvBeizeichen.objects.count(), 8)
        self.assertTrue(RvBeizeichen.objects.filter(name__contains='\u25cf').exists())
        self.assertEqual(
            MuenztypObjektAnzeige.objects.get(obj_id=self.obj_direct_src.pk).rv_beizeichen,
            '-/-//R●P',
        )

    def test_dots_only_skips_exact_duplicates(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            backup = Path(tmpdir) / 'backup.json'
            call_command(
                'normalize_beizeichen',
                '--apply',
                '--dots-only',
                '--backup-file',
                str(backup),
                stdout=StringIO(),
            )
            self.assertTrue(backup.exists())

        # Dot duplicates merged and renamed, exact duplicates untouched
        self.assertEqual(AvBeizeichen.objects.filter(name='LΑ').count(), 2)
        self.assertEqual(RvBeizeichen.objects.filter(name='?/-//-').count(), 2)
        self.assertEqual(RvBeizeichen.objects.filter(name='-/-//R•?').count(), 1)
        self.assertEqual(RvBeizeichen.objects.filter(name='-/-//•SMAQS•').count(), 1)
        self.assertEqual(AvBeizeichen.objects.filter(name='•/A').count(), 1)
        # Case-differing entries stay distinct
        self.assertTrue(RvBeizeichen.objects.filter(pk=self.rv_case_lower.pk, name='c').exists())
        self.assertTrue(RvBeizeichen.objects.filter(pk=self.rv_case_upper.pk, name='C').exists())

    def test_apply_full_cleanup_backup_mtoa_and_idempotency(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            backup = Path(tmpdir) / 'beizeichen-backup.json'
            out = StringIO()
            call_command(
                'normalize_beizeichen',
                '--apply',
                '--backup-file',
                str(backup),
                stdout=out,
            )
            self.assertIn('Bereinigung abgeschlossen', out.getvalue())

            snapshot = json.loads(backup.read_text(encoding='utf-8'))
            self.assertIn('revision', snapshot)
            self.assertIn('plan', snapshot)
            self.assertIn('av', snapshot['plan'])
            self.assertIn('rv', snapshot['plan'])
            rv_groups = snapshot['plan']['rv']['groups']
            r_group = next(g for g in rv_groups if g['normalized'] == '-/-//R•?')
            self.assertEqual(r_group['keep']['id'], self.rv_merge_target.pk)
            moved_src_ids = {s['id'] for s in r_group['sources']}
            self.assertEqual(moved_src_ids, {self.rv_merge_src_a.pk, self.rv_merge_src_b.pk})
            moved_typ_ids = {tid for s in r_group['sources'] for tid in s['typ_ids']}
            moved_obj_ids = {oid for s in r_group['sources'] for oid in s['obj_ids']}
            self.assertEqual(moved_typ_ids, {self.typ_src_a.pk, self.typ_src_b.pk})
            self.assertEqual(moved_obj_ids, {self.obj_direct_src.pk})

        # No dot variants remain anywhere in vocabulary or MTOA
        self.assertFalse(AvBeizeichen.objects.filter(name__contains='\u25cf').exists())
        self.assertFalse(RvBeizeichen.objects.filter(name__contains='\u25cf').exists())
        self.assertFalse(MuenztypObjektAnzeige.objects.filter(av_beizeichen__contains='\u25cf').exists())
        self.assertFalse(MuenztypObjektAnzeige.objects.filter(rv_beizeichen__contains='\u25cf').exists())

        # Exact counts and canonical targets preserved
        self.assertEqual(AvBeizeichen.objects.filter(name='LΑ').count(), 1)
        self.assertEqual(RvBeizeichen.objects.filter(name='-/-//R•?').count(), 1)
        self.assertEqual(RvBeizeichen.objects.filter(name='?/-//-').count(), 1)
        self.assertEqual(RvBeizeichen.objects.filter(name='-/-//•SMAQS•').count(), 1)

        # Case-differing marks were NOT merged
        self.assertEqual(RvBeizeichen.objects.filter(pk__in=[self.rv_case_lower.pk, self.rv_case_upper.pk]).count(), 2)

        # Every Muenztyp and Obj FK is preserved on its canonical entry
        self.typ_av_dup.refresh_from_db()
        self.assertEqual(self.typ_av_dup.av_beizeichen.name, 'LΑ')
        for typ in (self.typ_src_a, self.typ_src_b, self.typ_target):
            typ.refresh_from_db()
            self.assertEqual(typ.rv_beizeichen_id, self.rv_merge_target.pk)
        self.typ_exact.refresh_from_db()
        self.assertEqual(self.typ_exact.rv_beizeichen.name, '?/-//-')
        self.obj_direct_exact.refresh_from_db()
        self.assertEqual(self.obj_direct_exact.rv_beizeichen_id, self.typ_exact.rv_beizeichen_id)
        self.obj_direct_src.refresh_from_db()
        self.assertEqual(self.obj_direct_src.rv_beizeichen_id, self.rv_merge_target.pk)
        self.obj_direct_av.refresh_from_db()
        self.assertEqual(self.obj_direct_av.av_beizeichen.name, '•/A')

        # MTOA synced for both direct and inherited objects including '?' -> offizin expansion
        self.assertEqual(
            MuenztypObjektAnzeige.objects.get(obj_id=self.obj_direct_src.pk).rv_beizeichen,
            '-/-//R•P',
        )
        self.assertEqual(
            MuenztypObjektAnzeige.objects.get(obj_id=self.obj_inherited_src.pk).rv_beizeichen,
            '-/-//R•P',
        )
        self.assertEqual(
            MuenztypObjektAnzeige.objects.get(obj_id=self.obj_inherited_rename.pk).rv_beizeichen,
            '-/-//•SMAQS•',
        )
        self.assertEqual(
            MuenztypObjektAnzeige.objects.get(obj_id=self.obj_direct_av.pk).av_beizeichen,
            '•/A',
        )

        # Idempotent second run
        second_out = StringIO()
        call_command('normalize_beizeichen', '--apply', stdout=second_out)
        self.assertIn('Nichts zu bereinigen.', second_out.getvalue())


class BeizeichenInputGuardTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('bz-admin')
        self.client.force_login(self.user)

    def test_model_save_normalizes_and_clean_rejects_duplicates_but_allows_case_diff(self):
        av = AvBeizeichen.objects.create(name='  ●/A  ')
        self.assertEqual(av.name, '•/A')

        dup_av = AvBeizeichen(name='●/A')
        with self.assertRaises(ValidationError):
            dup_av.full_clean()

        rv_lower = RvBeizeichen.objects.create(name='c')
        rv_upper = RvBeizeichen(name='C')
        rv_upper.full_clean()
        rv_upper.save()
        self.assertNotEqual(rv_lower.pk, rv_upper.pk)

        dup_rv = RvBeizeichen(name='  -/-//R●?  ')
        RvBeizeichen.objects.create(name='-/-//R•?')
        with self.assertRaises(ValidationError):
            dup_rv.full_clean()

    def test_admin_add_and_change_normalize_and_reject_duplicates(self):
        for model, route_prefix in (
            (AvBeizeichen, 'admin:slg_avbeizeichen'),
            (RvBeizeichen, 'admin:slg_rvbeizeichen'),
        ):
            add_url = reverse(f'{route_prefix}_add')
            response = self.client.post(add_url, {'name': '  -/●//?  ', '_save': 'Save'})
            self.assertRedirects(response, reverse(f'{route_prefix}_changelist'))
            created = model.objects.get(name='-/•//?')

            response = self.client.post(add_url, {'name': '-/●//?', '_save': 'Save'})
            self.assertFormError(
                response.context['adminform'].form,
                'name',
                'Ein Beizeichen mit diesem Namen existiert bereits.',
            )

            other = model.objects.create(name='X/-//?')
            change_url = reverse(f'{route_prefix}_change', args=[other.pk])
            response = self.client.post(change_url, {'name': ' -/●//? ', '_save': 'Save'})
            self.assertFormError(
                response.context['adminform'].form,
                'name',
                'Ein Beizeichen mit diesem Namen existiert bereits.',
            )

            # Updating existing row without creating a duplicate still succeeds
            own_change = reverse(f'{route_prefix}_change', args=[created.pk])
            response = self.client.post(own_change, {'name': ' -/●//? ', '_save': 'Save'})
            self.assertRedirects(response, reverse(f'{route_prefix}_changelist'))

    def test_serializers_normalize_and_reject_duplicates(self):
        for model, serializer_cls in (
            (AvBeizeichen, AvBeizeichenSerializer),
            (RvBeizeichen, RvBeizeichenSerializer),
        ):
            ser = serializer_cls(data={'name': '●/●'})
            self.assertTrue(ser.is_valid(), ser.errors)
            instance = ser.save()
            self.assertEqual(instance.name, '•/•')

            dup = serializer_cls(data={'name': '  ●/●  '})
            self.assertFalse(dup.is_valid())
            self.assertIn('name', dup.errors)

            # Updating self with variant dot still validates cleanly
            upd = serializer_cls(instance, data={'name': '●/●'})
            self.assertTrue(upd.is_valid(), upd.errors)
            self.assertEqual(model.objects.count(), 1)

    def test_import_widget_and_type_api_lookup_resolve_dot_variants(self):
        av = AvBeizeichen.objects.create(name='-/-//•A')
        rv = RvBeizeichen.objects.create(name='-/-//R•?')

        resource = MuenztypImport()
        self.assertEqual(resource.fields['av_beizeichen'].widget.clean(' -/-//●A '), av)
        self.assertEqual(resource.fields['rv_beizeichen'].widget.clean('-/-//R●?'), rv)

        self.assertEqual(_lookup_by_name_or_nomisma(AvBeizeichen, '-/-//●A'), av)
        self.assertEqual(_lookup_by_name_or_nomisma(RvBeizeichen, '-/-//R●?', strict=True), rv)
