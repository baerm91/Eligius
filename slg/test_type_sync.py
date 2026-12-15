from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from .models import AvBildtyp, Muenztyp, Mztyp_Person, Person, RvBildtyp, Schlagwort
from .test_bugfix_regressions import Fixtures


class SyncTests(Fixtures, TestCase):
    url = '/api/muenztyp_sync/'

    def setUp(self):
        self.base_data()
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create(username='reader'))

    def test_auth(self):
        self.assertIn(APIClient().get(self.url).status_code, [401, 403])

    @patch('slg.views.type_sync.PAGE_SIZE', 1)
    def test_pages_and_deletion(self):
        a, b = self.typ, Muenztyp.objects.create(muenztyptitel='B')
        first = self.api.get(self.url).json()
        self.assertEqual(first['after'], a.pk)
        args = {k: first[k] for k in ('after', 'until', 'epoch')}
        second = self.api.get(self.url, args).json()
        self.assertEqual(second['after'], 0)
        self.assertEqual(second['types'][0]['id'], b.pk)
        pk = a.pk
        a.delete()
        changed = self.api.get(self.url, {'since': first['until'], 'force': 1}).json()
        self.assertEqual(changed['deleted'], [pk])
        self.assertEqual(changed['types'], [])
        self.assertEqual(self.api.get(self.url, {'epoch': 'old'}).status_code, 409)

    def test_deltas(self):
        av = AvBildtyp.objects.create(name='Kopf')
        av.schlagworte.add(Schlagwort.objects.create(name='Kranz'))
        a = Muenztyp.objects.create(muenztyptitel='RIC I 1', av_bildtyp=av,
                                     rv_bildtyp=RvBildtyp.objects.create(name='Vesta'))
        p = Person.objects.create(name='Augustus')
        Mztyp_Person.objects.create(Mztyp=a, idfk_Person=p, idfk_PersonFunktion=self.ruler_fn, appears_on_rev=False)
        initial = self.api.get(self.url).json()
        remote = self.api.get('/api/muenztyp_filter/').json()['types']
        for original in remote:
            item = next(t for t in initial['types'] if t['id'] == original['id'])
            self.assertEqual(original, {key: item[key] for key in original})
        params = {'since': initial['until'], 'force': 1}
        self.assertEqual(self.api.get(self.url, params).json()['types'], [])
        Person.objects.filter(pk=p.pk).update(name='Octavian')
        changed = self.api.get(self.url, params).json()
        self.assertEqual(changed['types'][0]['_persons'], ['Octavian'])
        params['since'] = changed['until']
        Muenztyp.objects.filter(pk=a.pk).update(avleg='AVG')
        b = Muenztyp.objects.create(muenztyptitel='RIC I 2')
        result = self.api.get(self.url, params).json()
        self.assertEqual([t['id'] for t in result['types']], [a.pk, b.pk])
        self.assertEqual(result['types'][0]['obv_legend'], 'AVG')
