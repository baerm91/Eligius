from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from rest_framework.test import APIClient

from slg.models import Obj, Objekttyp, OffizinSymbol, Slg, Workflow


class OffizinSymbolApiTests(TestCase):
    """Offizinszeichen für die Concordia-Bildkontrolle: Liste, Stand je Münze, Setzen und Entfernen."""

    def setUp(self):
        Objekttyp.objects.get_or_create(id=1, defaults={'name': 'Münze'})
        Workflow.objects.get_or_create(id=1, defaults={'name': 'in Bearbeitung', 'reihenfolge': 1})
        self.sign = OffizinSymbol.objects.create(name='Siscia Officina Mark 2', svg_link='https://img.example.test/2.svg')
        OffizinSymbol.objects.create(name='Unsicher', svg_link='javascript:alert(1)')
        self.obj = Obj.objects.create(invnr='SYM-1', Slg=Slg.objects.create(name='Test'))
        user = get_user_model().objects.create_user('sym', password='x', is_staff=True)
        user.user_permissions.add(Permission.objects.get(codename='change_obj'))
        self.client = APIClient()
        self.client.force_authenticate(user)

    def bulk(self):
        response = self.client.post('/api/objekte/bulk/', {'invnrs': ['SYM-1']}, format='json')
        return response.json()['objects']['SYM-1']['rv_offizin_symbol']

    def test_list_is_read_only_and_hides_unsafe_links(self):
        rows = {row['name']: row for row in self.client.get('/api/offizinsymbol/').json()}
        self.assertEqual(rows['Siscia Officina Mark 2'],
                         {'id': self.sign.id, 'name': 'Siscia Officina Mark 2', 'svg_link': 'https://img.example.test/2.svg'})
        self.assertEqual(rows['Unsicher']['svg_link'], '')
        self.assertIn(self.client.post('/api/offizinsymbol/', {'name': 'X'}, format='json').status_code, (403, 405))
        self.assertIn(APIClient().get('/api/offizinsymbol/').status_code, (401, 403))

    def test_set_and_clear_on_a_coin(self):
        self.assertIsNone(self.bulk())
        response = self.client.patch('/api/objekt/SYM-1/', {'rv_offizin_symbol': self.sign.id}, format='json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()['rv_offizin_symbol']['id'], self.sign.id)
        self.assertEqual(self.bulk()['name'], 'Siscia Officina Mark 2')
        self.assertEqual(self.client.patch('/api/objekt/SYM-1/', {'rv_offizin_symbol': None}, format='json').status_code, 200)
        self.assertIsNone(self.bulk())
