from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .models import MuenztypObjektAnzeige, Obj, Slg, SlgTeil


class CollectionPartMergeTests(TestCase):
    def setUp(self):
        self.client.force_login(User.objects.create_superuser('editor'))
        self.collection = Slg.objects.create(name='Landessammlungen Niederösterreich', bildurl='https://example.test/bestand/')
        self.source = SlgTeil.objects.create(name='Alt', idfk_Slg_SlgTeil=self.collection)
        self.target = SlgTeil.objects.create(name='Neu', idfk_Slg_SlgTeil=self.collection, bilder_lokal=True)
        self.obj = self.make_obj(self.source)
        self.url = reverse('admin:slg_slgteil_changelist')
        self.data = {'action': 'merge_parts', '_selected_action': [self.source.pk, self.target.pk],
                     'target': self.target.pk}

    def make_obj(self, part):
        return Obj.objects.create(invnr='S/17', Slg=self.collection, SlgTeil=part, workflow=None, Objekttyp=None)

    def test_preview_and_merge(self):
        preview = self.client.post(self.url, self.data)
        self.assertContains(preview, 'Unterschiedliche Bildpfade')
        self.assertContains(preview, 'https://example.test/bestand/S/17a00.jpg')
        self.assertContains(preview, 'neu/S/17a00.jpg')
        self.assertTrue(SlgTeil.objects.filter(pk=self.source.pk).exists())
        response = self.client.post(self.url, {**self.data, 'confirm': 1, 'revision': preview.context['revision']})
        self.assertRedirects(response, self.url)
        self.obj.refresh_from_db()
        self.assertEqual(self.obj.SlgTeil_id, self.target.pk)
        self.assertEqual(MuenztypObjektAnzeige.objects.get(obj_id=self.obj.pk).slgteil_fk_id, self.target.pk)
        self.assertFalse(SlgTeil.objects.filter(pk=self.source.pk).exists())
        self.assertTrue(LogEntry.objects.filter(content_type__model='obj', object_id=str(self.obj.pk),
                                               change_message__contains='Alt').exists())

    def test_stale_preview_keeps_source(self):
        preview = self.client.post(self.url, self.data)
        Obj.objects.filter(pk=self.obj.pk).update(invnr='S/18')
        response = self.client.post(self.url, {**self.data, 'confirm': 1, 'revision': preview.context['revision']})
        self.assertContains(response, 'erneut prüfen')
        self.obj.refresh_from_db()
        self.assertEqual(self.obj.SlgTeil_id, self.source.pk)

    def test_duplicate_inventory_numbers_block_merge(self):
        self.make_obj(self.target)
        response = self.client.post(self.url, self.data, follow=True)
        self.assertContains(response, '„S/17“ kommt in mehreren')
        self.assertEqual(Obj.objects.count(), 2)

    def test_same_inherited_paths_do_not_warn(self):
        SlgTeil.objects.filter(pk=self.target.pk).update(bilder_lokal=False)
        self.assertNotContains(self.client.post(self.url, self.data), 'Unterschiedliche Bildpfade')

    def test_other_collection_blocked(self):
        other = Slg.objects.create(name='Andere Sammlung')
        SlgTeil.objects.filter(pk=self.target.pk).update(idfk_Slg_SlgTeil=other)
        self.assertContains(self.client.post(self.url, self.data, follow=True), 'derselben Sammlung auswählen')
