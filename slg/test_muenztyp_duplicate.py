"""Duplizieren von Münztypen mit eigener Datierung (Konkordanztypen aus Concordia)."""
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission, User
from django.test import TestCase

from .models import Metall, Muenztyp, Nominal, Ref, Workflow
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


class MuenztypDuplicateNominalTests(Fixtures, TestCase):
    """Dieselbe Katalognummer in einem anderen Nominal (Concordia, Sammelzuweisung)."""
    @classmethod
    def setUpTestData(cls):
        cls.base_data()
        cls.aureus, cls.denar = (Nominal.objects.create(name=name) for name in ('Aureus', 'Denar'))
        cls.gold, cls.silver = (Metall.objects.create(name=name) for name in ('Gold', 'Silber'))
        cls.editing = Workflow.objects.create(name='in Bearbeitung', reihenfolge=1)
        cls.typ.muenztyptitel, cls.typ.Nominal, cls.typ.Metall = 'RIC IV Caracalla 99', cls.aureus, cls.gold
        cls.typ.save()
        cls.staff = User.objects.create_user('staff', password='x', is_staff=True)
        cls.staff.user_permissions.add(*Permission.objects.filter(codename__in=('add_muenztyp', 'change_muenztyp')))

    def duplicate(self, **extra):
        payload = {'muenztyptitel': 'RIC IV Caracalla 99 (Denar)', 'link': '', 'ohne_konkordanz': True, 'Nominal': 'Denar',
                   'Metall': 'Silber', 'workflow': 'in Bearbeitung',
                   'quelltitel': {'erwartet': 'RIC IV Caracalla 99', 'neu': 'RIC IV Caracalla 99 (Aureus)'}, **extra}
        payload = {key: value for key, value in payload.items() if value != 'weglassen'}
        return self.client.post(f'/api/muenztyp/{self.typ.pk}/duplicate/', payload, content_type='application/json')

    def test_copy_gets_nominal_and_source_is_renamed(self):
        self.client.force_login(self.staff)
        overrides = self.client.get(f'/api/muenztyp/{self.typ.pk}/duplicate/').json()['overrides']
        self.assertTrue({'Nominal', 'Metall', 'workflow', 'quelltitel'} <= set(overrides))
        response = self.duplicate()
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()['type']['hasDenomination'], 'Denar')
        copy = Muenztyp.objects.get(pk=response.json()['created_type_id'])
        self.assertEqual((copy.muenztyptitel, copy.Nominal, copy.Metall, copy.workflow, copy.link),
                         ('RIC IV Caracalla 99 (Denar)', self.denar, self.silver, self.editing, ''))
        self.assertFalse(copy.Konkordanz.exists())
        self.typ.refresh_from_db()
        self.assertEqual((self.typ.muenztyptitel, self.typ.Nominal, self.typ.Metall, self.typ.workflow),
                         ('RIC IV Caracalla 99 (Aureus)', self.aureus, self.gold, self.controlled))
        self.assertTrue(LogEntry.objects.filter(object_id=str(self.typ.pk), change_message__contains='rename_coin_type').exists())

    def test_without_rename_the_source_stays(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.duplicate(quelltitel='weglassen', Metall='').status_code, 201)
        self.typ.refresh_from_db()
        self.assertEqual(self.typ.muenztyptitel, 'RIC IV Caracalla 99')
        self.assertIsNone(Muenztyp.objects.get(muenztyptitel='RIC IV Caracalla 99 (Denar)').Metall)

    def test_conflicts_change_nothing(self):
        self.client.force_login(self.staff)
        Muenztyp.objects.create(muenztyptitel='RIC belegt')
        Nominal.objects.create(name='Doppelt')
        Nominal.objects.create(name='Doppelt')
        before = Muenztyp.objects.count()
        for status, extra in ((400, {'Nominal': 'Drachme'}), (400, {'Nominal': 'Doppelt'}), (400, {'Nominal': ''}),
                              (400, {'Metall': 999}), (400, {'quelltitel': 'x'}),
                              (409, {'quelltitel': {'erwartet': 'anders', 'neu': 'RIC IV Caracalla 99 (Aureus)'}}),
                              (409, {'quelltitel': {'erwartet': 'RIC IV Caracalla 99', 'neu': 'RIC belegt'}}),
                              (409, {'muenztyptitel': 'RIC belegt'})):
            response = self.duplicate(**extra)
            self.assertEqual(response.status_code, status, (extra, response.content))
        self.typ.refresh_from_db()
        self.assertEqual((Muenztyp.objects.count(), self.typ.muenztyptitel), (before, 'RIC IV Caracalla 99'))

    def test_rename_needs_change_permission(self):
        self.staff.user_permissions.remove(Permission.objects.get(codename='change_muenztyp'))
        self.client.force_login(self.staff)
        self.assertEqual(self.duplicate().status_code, 403)
        self.assertEqual(self.duplicate(quelltitel='weglassen').status_code, 201)
