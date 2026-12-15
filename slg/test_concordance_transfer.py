from django.contrib.admin.models import LogEntry
from django.test import TestCase
from rest_framework.test import APIClient

from slg.models import Muenztyp, Obj, Ref, Workflow
from slg.test_editor_mcp import fixtures


class ConcordanceTransferTests(TestCase):
    def setUp(self):
        self.user, self.typ, self.unassigned, self.obj, _ = fixtures()
        self.old_ref = Ref.objects.create(abk='RIC II', zitat='RIC II alt')
        new_ref = Ref.objects.create(abk='RIC II.1', zitat='RIC II.1 neu')
        self.typ.Ref = self.old_ref
        self.typ.nummer = '10'
        self.typ.save()
        self.target = Muenztyp.objects.create(muenztyptitel='RIC II.1 Domitian 7', Ref=new_ref, nummer='7',
                                              Objekttyp=None, Herstellung=None, workflow=None)
        self.other = Muenztyp.objects.create(muenztyptitel='Fremder Typ', Objekttyp=None,
                                             Herstellung=None, workflow=None)
        self.typ.Konkordanz.add(self.target)
        controlled = Workflow.objects.create(name='kontrolliert', reihenfolge=3)
        self.checked = Obj.objects.create(invnr='E-3', Slg=self.obj.Slg, Typ=self.typ, Objekttyp=None,
                                          workflow=controlled)
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_lists_objects_with_concordances(self):
        data = self.client.get('/api/konkordanz_uebertrag/', {'zitat': 'RIC II'}).data
        self.assertEqual(data['objekte'], 2)
        [typ] = data['typen']
        self.assertEqual(typ['id'], self.typ.pk)
        self.assertEqual([k['id'] for k in typ['konkordanzen']], [self.target.pk])
        self.assertEqual(typ['konkordanzen'][0]['zitat'], 'RIC II.1')
        self.assertEqual({o['inv']: o['controlled'] for o in typ['objekte']}, {'E-2': False, 'E-3': True})
        self.assertEqual(set(typ['av']), {'legende', 'beschreibung', 'bildtyp'})
        self.assertEqual(typ['konkordanzen'][0]['rv'], {'legende': '', 'beschreibung': '', 'bildtyp': ''})
        refs = self.client.get('/api/konkordanz_uebertrag/').data['zitate']
        self.assertIn({'zitat': 'RIC II', 'objekte': 2}, refs)

    def test_transfer_respects_selection_and_is_safe_to_repeat(self):
        path = '/api/konkordanz_uebertrag/zuweisen/'
        data = {'source_type': self.typ.pk, 'target_type': self.target.pk,
                'members': [{'id': self.obj.pk, 'inv': 'E-2'}, {'id': self.unassigned.pk, 'inv': 'E-1'}]}
        self.assertEqual(self.client.post(path, data, format='json').status_code, 403)
        self.user.is_staff = True
        self.user.save()
        self.assertEqual(self.client.post(path, data, format='json').data, {'assigned': 1, 'skipped': 1})
        self.obj.refresh_from_db()
        self.checked.refresh_from_db()
        self.assertEqual(self.obj.Typ_id, self.target.pk)
        self.assertEqual(self.checked.Typ_id, self.typ.pk)  # nicht ausgewählt, bleibt
        self.assertTrue(LogEntry.objects.filter(object_id=str(self.obj.pk)).exists())
        self.assertEqual(self.client.post(path, data, format='json').data, {'assigned': 0, 'skipped': 2})

    def test_target_must_be_a_concordance(self):
        self.user.is_staff = True
        self.user.save()
        response = self.client.post('/api/konkordanz_uebertrag/zuweisen/', {
            'source_type': self.typ.pk, 'target_type': self.other.pk,
            'members': [{'id': self.obj.pk, 'inv': 'E-2'}]}, format='json')
        self.assertEqual(response.status_code, 400)
        self.obj.refresh_from_db()
        self.assertEqual(self.obj.Typ_id, self.typ.pk)

    def test_wrong_inventory_number_is_skipped(self):
        self.user.is_staff = True
        self.user.save()
        response = self.client.post('/api/konkordanz_uebertrag/zuweisen/', {
            'source_type': self.typ.pk, 'target_type': self.target.pk,
            'members': [{'id': self.obj.pk, 'inv': 'falsch'}]}, format='json')
        self.assertEqual(response.data, {'assigned': 0, 'skipped': 1})

    def test_types_carry_legends_and_descriptions_of_both_sides(self):
        from slg.models import AvBildtyp
        self.typ.avleg, self.typ.avbeschr = 'IMP CAES DOMIT AVG', ''
        self.typ.av_bildtyp = AvBildtyp.objects.create(name='Kopf mit Lorbeerkranz n. r.')
        self.typ.rvbeschr = 'Minerva steht n. r.'
        self.typ.save()
        self.target.avbeschr, self.target.rvleg = 'Büste mit Lorbeerkranz n. r.', 'IMP XXII COS XVI'
        self.target.save()
        with self.assertNumQueries(3):  # Bildtypen werden mitgeladen, keine Einzelabfragen je Typ
            data = self.client.get('/api/konkordanz_uebertrag/', {'zitat': 'RIC II'}).data
        [typ] = data['typen']
        self.assertEqual(typ['av'], {'legende': 'IMP CAES DOMIT AVG', 'beschreibung': '', 'bildtyp': 'Kopf mit Lorbeerkranz n. r.'})
        self.assertEqual(typ['rv']['beschreibung'], 'Minerva steht n. r.')
        target = typ['konkordanzen'][0]
        self.assertEqual(target['av']['beschreibung'], 'Büste mit Lorbeerkranz n. r.')
        self.assertEqual(target['rv']['legende'], 'IMP XXII COS XVI')

    def test_types_carry_nominal_and_mint(self):
        from slg.models import Mzstaette, Nominal
        [typ] = self.client.get('/api/konkordanz_uebertrag/', {'zitat': 'RIC II'}).data['typen']
        target = typ['konkordanzen'][0]
        self.assertEqual((target['nominal'], target['muenzstaette']), ('', ''))  # ohne Angaben: leer statt Fehler
        rom = Mzstaette.objects.create(name='Rom')
        self.typ.Nominal, self.typ.Mzstaette = Nominal.objects.create(name='Denar'), rom
        self.typ.save()
        self.target.Nominal, self.target.Mzstaette = Nominal.objects.create(name='Quinar'), rom
        self.target.save()
        with self.assertNumQueries(3):  # Nominal und Münzstätte kommen per Join, auch bei den Konkordanzen
            data = self.client.get('/api/konkordanz_uebertrag/', {'zitat': 'RIC II'}).data
        [typ] = data['typen']
        self.assertEqual((typ['nominal'], typ['muenzstaette']), ('Denar', 'Rom'))
        target = typ['konkordanzen'][0]
        self.assertEqual((target['nominal'], target['muenzstaette']), ('Quinar', 'Rom'))
