"""Duplizieren von Münztypen mit eigener Datierung (Konkordanztypen aus Concordia)."""
from django.contrib.auth.models import Permission, User
from django.test import TestCase

from .models import Muenztyp, Ref
from .test_bugfix_regressions import Fixtures


class MuenztypDuplicateDatingTests(Fixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_data()
        cls.typ.dat_von, cls.typ.dat_bis, cls.typ.dat_verb = 98, 99, '98-99 n. Chr.'
        cls.typ.save()
        cls.mir = Ref.objects.create(zitat='Woytek, MIR 14', abk='MIR 14')
        cls.staff = User.objects.create_user('staff', password='x', is_staff=True)
        cls.staff.user_permissions.add(Permission.objects.get(codename='add_muenztyp'))
        cls.reader = User.objects.create_user('reader', password='x')

    def url(self):
        return f'/api/muenztyp/{self.typ.pk}/duplicate/'

    def duplicate(self, **extra):
        payload = {'muenztyptitel': 'MIR 14, 56a', 'RefId': self.mir.pk, 'nummer': '56a', 'link': '',
                   'Konkordanz': self.typ.pk, **extra}
        return self.client.post(self.url(), payload, content_type='application/json')

    def test_get_lists_supported_overrides(self):
        self.client.force_login(self.reader)
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertTrue({'dat_von', 'dat_bis', 'dat_verb'} <= set(response.json()['overrides']))

    def test_copy_gets_new_dating_citation_and_concordance(self):
        self.client.force_login(self.staff)
        response = self.duplicate(dat_von='100', dat_bis=102, dat_verb='ca. 100-102 n. Chr.')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()['dating'], {'dat_von': 100, 'dat_bis': 102, 'dat_verb': 'ca. 100-102 n. Chr.'})
        self.assertEqual(response.json()['type']['dat_verb'], 'ca. 100-102 n. Chr.')  # auch im Typenfilter
        copy = Muenztyp.objects.get(pk=response.json()['created_type_id'])
        self.assertEqual((copy.muenztyptitel, copy.Ref_id, copy.nummer, copy.link), ('MIR 14, 56a', self.mir.pk, '56a', ''))
        self.assertEqual((copy.dat_von, copy.dat_bis, copy.dat_verb), (100, 102, 'ca. 100-102 n. Chr.'))
        self.assertIn(self.typ, copy.Konkordanz.all())
        self.typ.refresh_from_db()
        self.assertEqual((self.typ.dat_von, self.typ.dat_bis), (98, 99))

    def test_without_dating_the_source_dating_is_kept(self):
        self.client.force_login(self.staff)
        response = self.duplicate()
        self.assertEqual(response.json()['dating'], {'dat_von': 98, 'dat_bis': 99, 'dat_verb': '98-99 n. Chr.'})

    def test_blank_values_clear_dating(self):
        self.client.force_login(self.staff)
        response = self.duplicate(dat_von='', dat_bis=None, dat_verb='  ')
        self.assertEqual(response.json()['dating'], {'dat_von': None, 'dat_bis': None, 'dat_verb': None})

    def test_invalid_dating_is_rejected_without_creating(self):
        self.client.force_login(self.staff)
        before = Muenztyp.objects.count()
        for extra in ({'dat_von': 'ca. 100'}, {'dat_von': 103, 'dat_bis': 102}, {'dat_bis': 97},
                      {'dat_von': 99999}, {'dat_verb': 'x' * 101}):
            response = self.duplicate(**extra)
            self.assertEqual(response.status_code, 400, extra)
            self.assertFalse(response.json()['ok'])
        self.assertEqual(Muenztyp.objects.count(), before)

    def test_write_needs_permission(self):
        self.client.force_login(self.reader)
        self.assertEqual(self.duplicate(dat_von=100).status_code, 403)

    def test_get_lists_ohne_konkordanz(self):
        self.client.force_login(self.reader)
        self.assertIn('ohne_konkordanz', self.client.get(self.url()).json()['overrides'])

    def test_ohne_konkordanz_creates_copy_without_concordance(self):
        self.client.force_login(self.staff)
        payload = {'muenztyptitel': 'MIR 14, 266', 'RefId': self.mir.pk, 'nummer': '266', 'link': '',
                   'dat_von': 107, 'dat_bis': 108, 'ohne_konkordanz': True}
        response = self.client.post(self.url(), payload, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        copy = Muenztyp.objects.get(pk=response.json()['created_type_id'])
        self.assertEqual((copy.muenztyptitel, copy.nummer, copy.dat_von, copy.dat_bis), ('MIR 14, 266', '266', 107, 108))
        self.assertFalse(copy.Konkordanz.exists())
        self.assertNotIn(copy, self.typ.Konkordanz.all())

    def test_ohne_konkordanz_keeps_explicit_other_targets(self):
        other = Muenztyp.objects.create(muenztyptitel='RIC II Trajan 999')
        self.client.force_login(self.staff)
        for flag in ('ja', '1', 'true'):
            response = self.duplicate(muenztyptitel=f'MIR 14, 267 {flag}', Konkordanz=other.pk, ohne_konkordanz=flag)
            self.assertEqual(response.status_code, 201, response.content)
            copy = Muenztyp.objects.get(pk=response.json()['created_type_id'])
            self.assertEqual(list(copy.Konkordanz.all()), [other])

    def test_ohne_konkordanz_false_keeps_default(self):
        self.client.force_login(self.staff)
        response = self.duplicate(Konkordanz='', ohne_konkordanz='nein')
        copy = Muenztyp.objects.get(pk=response.json()['created_type_id'])
        self.assertIn(self.typ, copy.Konkordanz.all())
