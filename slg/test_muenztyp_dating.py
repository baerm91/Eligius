"""Datierung eines bestehenden Münztyps setzen (MIR-Datierungskontrolle in Concordia)."""
import json

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission, User
from django.test import TestCase

from .models import Muenztyp
from .test_bugfix_regressions import Fixtures


class MuenztypDatingTests(Fixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.base_data()
        cls.typ.dat_von, cls.typ.dat_bis, cls.typ.dat_verb = 98, 99, '98-99 n. Chr.'
        cls.typ.save()
        cls.staff = User.objects.create_user('staff', password='x', is_staff=True)
        cls.staff.user_permissions.add(Permission.objects.get(codename='change_muenztyp'))
        cls.reader = User.objects.create_user('reader', password='x')

    def url(self, pk=None):
        return f'/api/muenztyp/{pk or self.typ.pk}/datierung/'

    def post(self, **payload):
        return self.client.post(self.url(), payload, content_type='application/json')

    seen = {'dat_von': 98, 'dat_bis': 99, 'dat_verb': '98-99 n. Chr.'}

    def test_get_lists_fields_and_current_dating(self):
        self.client.force_login(self.reader)
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['fields'], ['dat_von', 'dat_bis', 'dat_verb'])
        self.assertEqual(response.json()['dating'], self.seen)
        self.assertEqual(self.client.get(self.url(999999)).status_code, 404)

    def test_sets_all_three_fields_and_logs_change(self):
        self.client.force_login(self.staff)
        response = self.post(dat_von=98, dat_bis=98, dat_verb='Februar 98 - Herbst 98 n. Chr.', erwartet=self.seen)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['dating'], {'dat_von': 98, 'dat_bis': 98, 'dat_verb': 'Februar 98 - Herbst 98 n. Chr.'})
        self.assertEqual(response.json()['changed'], ['dat_bis', 'dat_verb'])
        self.typ.refresh_from_db()
        self.assertEqual((self.typ.dat_von, self.typ.dat_bis, self.typ.dat_verb), (98, 98, 'Februar 98 - Herbst 98 n. Chr.'))
        entry = LogEntry.objects.get(object_id=str(self.typ.pk))
        message = json.loads(entry.change_message)[0]
        self.assertEqual(message['source'], 'concordia_mir_datierung')
        self.assertEqual(message['old'], {'dat_bis': 99, 'dat_verb': '98-99 n. Chr.'})

    def test_unchanged_dating_writes_nothing(self):
        self.client.force_login(self.staff)
        response = self.post(**self.seen, erwartet={**self.seen, 'dat_verb': ' 98-99 n. Chr. '})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['changed'], [])
        self.assertFalse(LogEntry.objects.exists())

    def test_stale_expected_dating_is_rejected(self):
        self.client.force_login(self.staff)
        response = self.post(dat_von=100, dat_bis=100, dat_verb='100 n. Chr.',
                             erwartet={'dat_von': 98, 'dat_bis': 117, 'dat_verb': ''})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['dating'], self.seen)
        self.typ.refresh_from_db()
        self.assertEqual(self.typ.dat_bis, 99)

    def test_invalid_or_incomplete_payload_is_rejected(self):
        self.client.force_login(self.staff)
        for payload in ({'dat_von': 100, 'dat_bis': 99, 'dat_verb': 'x'}, {'dat_von': 'ca. 100', 'dat_bis': 100, 'dat_verb': ''},
                        {'dat_von': 100, 'dat_bis': 100}, {'dat_von': 100, 'dat_bis': 100, 'dat_verb': 'x' * 101}):
            self.assertEqual(self.post(**payload).status_code, 400, payload)
        self.typ.refresh_from_db()
        self.assertEqual((self.typ.dat_von, self.typ.dat_bis), (98, 99))

    def test_requires_staff_with_change_permission(self):
        self.client.force_login(self.reader)
        self.assertEqual(self.post(dat_von=100, dat_bis=100, dat_verb='100 n. Chr.').status_code, 403)
        self.client.logout()
        self.assertIn(self.post(dat_von=100, dat_bis=100, dat_verb='100 n. Chr.').status_code, (401, 403))
        self.typ.refresh_from_db()
        self.assertEqual(self.typ.dat_von, 98)
