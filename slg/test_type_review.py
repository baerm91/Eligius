from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from .models import AvBildtyp, Muenztyp, Mztyp_Person, Obj, Person, RvBildtyp, Slg, Workflow
from .test_bugfix_regressions import Fixtures


class ReviewTitleTests(Fixtures, TestCase):
    def setUp(self):
        self.base_data()
        self.api = APIClient()
        self.api.force_authenticate(User.objects.create(username="editor", is_staff=True, is_superuser=True))
        self.coin = Muenztyp.objects.create(muenztyptitel="RIC VIII Siscia 304", titel="Magnentius für Constantius II.")
        self.old = Person.objects.create(name="Magnentius")
        self.new = Person.objects.create(name="Constantius II.", name_nom_id="http://nomisma.org/id/constantius_ii")
        self.relations = Mztyp_Person.objects.filter(Mztyp=self.coin)
        for person, role, rev in [(self.old, self.ruler_fn, False), (self.new, self.depicted_fn, False),
                                  (self.old, self.depicted_fn, True)]:
            Mztyp_Person.objects.create(Mztyp=self.coin, idfk_Person=person, idfk_PersonFunktion=role, appears_on_rev=rev)
        self.url = f"/api/muenztyp/{self.coin.pk}/titel/"
        self.data = {"review_version": self.detail()["review_version"], "titel": self.new.name,
                     "ruler_key": "constantius_ii"}

    def detail(self):
        return self.api.get("/api/muenztyp_filter/", {"review": self.coin.pk}).json()["types"][0]

    def test_link_matching_description_keeps_text_and_rejects_other_labels(self):
        url = f"/api/muenztyp/{self.coin.pk}/beschreibung/"
        for side, model, text in [('av', AvBildtyp, 'Drapierte Büste mit Lorbeerkranz und Horn n. r.'),
                                  ('rv', RvBildtyp, 'Vesta steht n. l.')]:
            item = model.objects.create(name=text)
            other = model.objects.create(name='Anderer Bildtyp')
            Muenztyp.objects.filter(pk=self.coin.pk).update(**{side + 'beschr': text})
            data = {'review_version': self.detail()['review_version'], 'side': side, 'description': text}
            for wrong in [data, {**data, 'bildtyp_id': other.pk},
                          {**data, 'bildtyp_id': other.pk, 'description': other.name}]:
                self.assertEqual(self.api.post(url, wrong, format='json').status_code, 409)
            result = self.api.post(url, {**data, 'bildtyp_id': item.pk}, format='json')
            self.assertEqual(result.status_code, 200, result.content)
            self.coin.refresh_from_db()
            self.assertEqual(getattr(self.coin, side + '_bildtyp_id'), item.pk)
            self.assertEqual(getattr(self.coin, side + 'beschr'), text)
            self.assertEqual(self.coin.workflow, self.draft)

    def test_fill_only_empty_side_and_reject_stale_or_wrong_id(self):
        av = AvBildtyp.objects.create(name="Drapierte Büste n. r.")
        url = f"/api/muenztyp/{self.coin.pk}/beschreibung/"
        data = {"review_version": self.data["review_version"], "side": "av",
                "description": av.name, "bildtyp_id": av.pk}
        self.assertEqual(self.api.post(url, {**data, "description": "Andere Büste"}, format="json").status_code, 409)
        result = self.api.post(url, data, format="json")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json()["type"]["av_bildtyp"]["id"], av.pk)
        rv = {"review_version": data["review_version"], "side": "rv", "description": "Vesta steht n. l."}
        self.assertEqual(self.api.post(url, rv, format="json").status_code, 409)
        rv["review_version"] = self.detail()["review_version"]
        self.assertEqual(self.api.post(url, rv, format="json").status_code, 200)
        for side in ("av", "rv"):
            change = {"review_version": self.detail()["review_version"], "side": side, "description": "Ersatz"}
            self.assertEqual(self.api.post(url, change, format="json").status_code, 409)
        self.coin.refresh_from_db()
        self.assertEqual(self.coin.av_bildtyp_id, av.pk)
        self.assertEqual(self.coin.rvbeschr, rv["description"])
        self.assertEqual(self.coin.workflow, self.draft)

    def test_title_and_ruler_change_together(self):
        result = self.api.post(self.url, self.data, format="json")
        self.assertEqual(result.status_code, 200, result.content)
        row = self.detail()
        self.assertEqual(result.json()["type"], row)
        self.assertEqual((row["titel"], row["muenzherr"]), (self.new.name, self.new.name))
        self.assertEqual((row["dargestellt_av_eligius"], row["dargestellt_rv_eligius"]), (self.new.name, self.old.name))
        self.assertEqual(row["prefLabel"], "RIC VIII Siscia 304")
        self.assertEqual(row["workflow"], self.draft.name)
        self.assertEqual(LogEntry.objects.filter(change_message__contains="concordia_typenkontrolle").count(), 2)
        self.assertEqual(self.api.post(self.url, self.data, format="json").status_code, 409)

    def test_failed_title_rolls_back_person_and_log(self):
        before = self.detail()
        with patch("slg.services.editor_api.apply", side_effect=ValueError("Konflikt")):
            self.assertEqual(self.api.post(self.url, self.data, format="json").status_code, 409)
        self.assertEqual(self.detail(), before)
        self.assertFalse(LogEntry.objects.exists())

    def test_ambiguous_or_inconsistent_proposal(self):
        before = self.detail()
        for changes in [{"titel":"Magnentius"}, {"ruler_key":"unknown"}]:
            self.assertEqual(self.api.post(self.url, {**self.data, **changes}, format="json").status_code, 409)
        Person.objects.create(name=self.new.name, name_nom_id="constantius_ii")
        self.assertEqual(self.api.post(self.url, self.data, format="json").status_code, 409)
        self.assertEqual(self.detail(), before)

    def test_missing_ruler_and_existing_title(self):
        self.relations.filter(idfk_PersonFunktion=self.ruler_fn).delete()
        Muenztyp.objects.filter(pk=self.coin.pk).update(titel=self.new.name)
        self.data["review_version"] = self.detail()["review_version"]
        self.assertEqual(self.api.post(self.url, self.data, format="json").status_code, 200)
        self.assertEqual(self.detail()["muenzherr"], self.new.name)


class TypeReviewTests(Fixtures, TestCase):
    def test_collection_filter_uses_direct_assignments_across_object_workflows(self):
        self.base_data()
        collection = Slg.objects.create(name="Landessammlungen Niederösterreich")
        shared = Muenztyp.objects.create(muenztyptitel="Shared")
        other = Muenztyp.objects.create(muenztyptitel="Other")
        empty = Muenztyp.objects.create(muenztyptitel="Empty")
        other.Konkordanz.add(shared)
        Obj.objects.create(invnr="A1", Slg=collection, Typ=shared, workflow=self.draft)
        Obj.objects.create(invnr="A2", Slg=collection, Typ=shared, workflow=self.controlled)
        Obj.objects.create(invnr="B1", Slg=self.slg, Typ=shared)
        Obj.objects.create(invnr="CAR-N-2", Slg=self.slg, Typ=other)
        Obj.objects.create(invnr="A3", Slg=collection, Typ=self.typ)
        api = APIClient()
        api.force_authenticate(User.objects.create(username="reader"))
        rows = api.get("/api/muenztyp_filter/", {"review": "index"}).json()["types"]
        self.assertEqual([(r["id"], r["landessammlungen_noe"], r["object_count"], r["noe_object_count"]) for r in rows],
                         [(shared.pk, True, 3, 2), (other.pk, False, 1, 0), (empty.pk, False, 0, 0)])

    def test_control_requires_permission_and_current_review(self):
        self.base_data()
        typ = Muenztyp.objects.create(muenztyptitel="RIC 11", workflow=None)
        ruler = Person.objects.create(name="A")
        reverse = Person.objects.create(name="B")
        for person, role, rev in [(ruler, self.ruler_fn, False), (ruler, self.depicted_fn, False),
                                  (reverse, self.depicted_fn, True)]:
            Mztyp_Person.objects.create(Mztyp=typ, idfk_Person=person, idfk_PersonFunktion=role, appears_on_rev=rev)
        api = APIClient()
        api.force_authenticate(User.objects.create(username="reader", is_staff=True))
        url = f"/api/muenztyp/{typ.pk}/kontrolliert/"
        def detail():
            return api.get("/api/muenztyp_filter/", {"review": typ.pk}).json()["types"]
        row = detail()[0]
        self.assertEqual((row["muenzherr"], row["dargestellt_av_eligius"], row["dargestellt_rv_eligius"]),
                         ("A", "A", "B"))
        data = {"review_version": row["review_version"]}
        self.assertEqual(api.post(url, data, format="json").status_code, 403)
        api.force_authenticate(User.objects.create(username="editor", is_staff=True, is_superuser=True))
        Muenztyp.objects.filter(pk=typ.pk).update(avleg="neu")
        self.assertEqual(api.post(url, data, format="json").status_code, 409)
        data["review_version"] = detail()[0]["review_version"]
        result = api.post(url, data, format="json")
        self.assertEqual(result.status_code, 200, result.content)
        typ.refresh_from_db()
        self.assertEqual(typ.workflow, self.controlled)
        self.assertEqual(typ.avleg, "neu")
        self.assertEqual(detail(), [])
        self.assertEqual(api.post(url, data, format="json").status_code, 409)

    def test_reopen_controlled_type_keeps_content_and_objects(self):
        self.base_data()
        editing = Workflow.objects.create(name="in Bearbeitung", reihenfolge=1)
        typ = Muenztyp.objects.create(muenztyptitel="RIC 12", avleg="A", workflow=self.controlled)
        url = f"/api/muenztyp/{typ.pk}/in-bearbeitung/"
        api = APIClient()
        api.force_authenticate(User.objects.create(username="reader2", is_staff=True))
        self.assertEqual(api.post(url, {}, format="json").status_code, 403)
        user = User.objects.create(username="editor2", is_staff=True, is_superuser=True)
        api.force_authenticate(user)
        result = api.post(url, {}, format="json")
        self.assertEqual(result.status_code, 200, result.content)
        self.assertEqual(result.json(), {"ok": True, "id": typ.pk, "workflow": "in Bearbeitung"})
        typ.refresh_from_db()
        self.assertEqual((typ.workflow, typ.avleg), (editing, "A"))
        self.assertTrue(LogEntry.objects.filter(user=user, object_id=str(typ.pk)).exists())
        self.assertEqual(api.post(url, {}, format="json").status_code, 409)
        self.assertEqual(api.post("/api/muenztyp/999999/in-bearbeitung/", {}, format="json").status_code, 404)

    def test_only_open_types_even_without_workflow_or_object(self):
        self.base_data()
        api = APIClient()
        api.force_authenticate(User.objects.create(username="reviewer", is_staff=True))
        draft = Muenztyp.objects.create(muenztyptitel="RIC 10", workflow=self.draft)
        unset = Muenztyp.objects.create(workflow=None)
        url = "/api/muenztyp_filter/"
        rows = api.get(url, {"review": "index", "limit": 1}).json()["types"]
        self.assertEqual([r["id"] for r in rows], [draft.pk, unset.pk])
        self.assertEqual(api.get(url, {"review": draft.pk}).json()["types"][0]["id"], draft.pk)
        self.assertEqual(api.get(url, {"review": self.typ.pk}).json()["types"], [])
        self.assertEqual(api.get(url, {"review": "bad"}).status_code, 400)
