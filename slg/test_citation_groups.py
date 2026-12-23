from django.test import TestCase
from rest_framework.test import APIClient

from slg.models import Workflow, Obj, MuenztypObjektAnzeige, AvBildtyp, RvBildtyp, Ref
from slg.test_editor_mcp import fixtures


class CitationGroupTests(TestCase):
    def test_only_open_matching_objects_are_assigned_and_retry_is_safe(self):
        user, typ, obj, classified, _ = fixtures()
        workflow = Workflow.objects.create(name="kontrolliert", reihenfolge=3)
        protected = Obj.objects.create(invnr="E-3", Slg=obj.Slg, Objekttyp=None, workflow=workflow)
        members = [{"id": row.pk, "inv": row.invnr} for row in (obj, classified, protected)]
        client = APIClient()
        client.force_authenticate(user)
        path = "/api/objekte/zitatgruppe/"
        data = {"type": typ.pk, "members": members}
        self.assertEqual(client.post(path, data, format="json").status_code, 403)
        user.is_staff = True
        user.save()
        result = client.post(path, data, format="json")
        self.assertEqual(result.data, {"assigned": 1, "skipped": 2})
        obj.refresh_from_db()
        protected.refresh_from_db()
        self.assertEqual(obj.Typ_id, typ.pk)
        self.assertIsNone(protected.Typ_id)
        self.assertTrue(MuenztypObjektAnzeige.objects.filter(obj_id=obj.pk).exists())
        self.assertEqual(client.post(path, data, format="json").data, {"assigned": 0, "skipped": 3})

    def test_uncertain_citation_sets_typ_unsicher(self):
        user, typ, obj, classified, _ = fixtures()
        user.is_staff = True
        user.save()
        client = APIClient()
        client.force_authenticate(user)
        path = "/api/objekte/zitatgruppe/"
        probe = client.post(path, {"typ_unsicher": "?"}, format="json")
        self.assertEqual(probe.status_code, 400)
        self.assertIn("typ_unsicher", probe.data["error"])
        data = {"type": typ.pk, "members": [{"id": obj.pk, "inv": obj.invnr}], "typ_unsicher": True}
        self.assertEqual(client.post(path, data, format="json").data, {"assigned": 1, "skipped": 0, "typ_unsicher": True})
        obj.refresh_from_db()
        self.assertEqual(obj.Typ_id, typ.pk)
        self.assertTrue(obj.Typ_unsicher)

    def test_group_control_guards_type_workflow_inventory_and_uncertainty(self):
        user, typ, obj, classified, _ = fixtures()
        user.is_staff = True
        user.save()
        target = Workflow.objects.create(name="kontrolliert", reihenfolge=3)
        uncertain = Obj.objects.create(invnr="E-4", Slg=obj.Slg, Typ=typ, Typ_unsicher=True, Objekttyp=None, workflow=None)
        client = APIClient()
        client.force_authenticate(user)
        path = "/api/objekte/gruppenkontrolle/"
        members = [{"id": row.pk, "inv": row.invnr, "workflow": None} for row in (classified, obj, uncertain)]
        data = {"type": typ.pk, "members": members}
        for field, wrong in (("inv", "stale"), ("workflow", 99)):
            stale = dict(data, members=[dict(members[0], **{field: wrong})])
            self.assertEqual(client.post(path, stale, format="json").data["controlled"], [])
        self.assertEqual(client.post(path, data, format="json").data, {"controlled": [classified.pk], "skipped": 2})
        self.assertEqual(client.post(path, data, format="json").data["controlled"], [])
        classified.refresh_from_db()
        self.assertEqual(classified.workflow_id, target.pk)
        self.assertEqual(classified.Typ_id, typ.pk)

    def test_strict_creation_rolls_back_unresolved_values(self):
        user, typ, *_ = fixtures()
        user.is_superuser = user.is_staff = True
        user.save()
        client = APIClient()
        client.force_authenticate(user)
        path = "/api/muenztyp_from_concordia/serie/"
        from slg.models import Herstellung, Objekttyp
        Herstellung.objects.create(pk=1, name="Prägung")
        Objekttyp.objects.create(pk=1, name="Münze")
        Workflow.objects.create(pk=2, name="in Bearbeitung", reihenfolge=2)
        ref = Ref.objects.create(abk="RIC IX")
        av = AvBildtyp.objects.create(name="Kopf")
        rv = RvBildtyp.objects.create(name="Victoria")
        data = {"muenztyptitel": "Series test", "hasAuthority": "Unknown test authority",
                "Ref": ref.abk, "RefId": ref.pk, "nummer": "Siscia 15A", "hasMint": "Siscia",
                "hasDenomination": "Follis", "av_bildtyp": av.pk, "rv_bildtyp": rv.pk}
        self.assertEqual(client.post(path, data, format="json").status_code, 409)
        self.assertFalse(type(typ).objects.filter(muenztyptitel="Series test").exists())
        del data["hasAuthority"]
        for override in ({"hasMint": "Sisc"}, {"av_bildtyp_label": "X"}, {"Ref": "RIC VI"}):
            self.assertEqual(client.post(path, {**data, **override}, format="json").status_code, 409)
        result = client.post(path, data, format="json")
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.data["unresolved"], [])
        self.assertEqual(client.post(path, data, format="json").status_code, 409)
        from slg.models import AvBeizeichen
        path += "avbeizeichen/"
        data.update(muenztyptitel="Series AV", av_beizeichen="A/-//-")
        self.assertEqual(client.post(path, data, format="json").status_code, 409)
        mark = AvBeizeichen.objects.create(name="A/-//-")
        self.assertEqual(client.post(path, data, format="json").status_code, 201)
        self.assertEqual(type(typ).objects.get(muenztyptitel="Series AV").av_beizeichen_id, mark.pk)

    def test_confirmed_mint_name_with_duplicate_nomisma_suffix(self):
        from slg.models import Mzstaette
        from slg.views.type_api import _lookup_by_name_or_nomisma
        original = Mzstaette.objects.create(name="Constantinople", name_nom_id="http://nomisma.org/id/constantinople")
        german = Mzstaette.objects.create(name="Konstantinopel", name_nom_id="https://nomisma.org/id/constantinople")
        self.assertEqual(_lookup_by_name_or_nomisma(Mzstaette, "constantinople", strict=True), original)
        self.assertEqual(_lookup_by_name_or_nomisma(Mzstaette, "Konstantinopel", strict=True), german)
        self.assertEqual(_lookup_by_name_or_nomisma(Mzstaette, german.name_nom_id, strict=True), german)
