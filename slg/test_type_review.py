from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from .models import Muenztyp, Mztyp_Person, Obj, Person, Slg
from .test_bugfix_regressions import Fixtures


class TypeReviewTests(Fixtures, TestCase):
    def test_collection_filter_uses_direct_assignments_across_object_workflows(self):
        self.base_data()
        collection = Slg.objects.create(name="Landessammlungen Niederösterreich")
        shared = Muenztyp.objects.create(muenztyptitel="Shared")
        other = Muenztyp.objects.create(muenztyptitel="Other")
        other.Konkordanz.add(shared)
        Obj.objects.create(invnr="A1", Slg=collection, Typ=shared, workflow=self.draft)
        Obj.objects.create(invnr="A2", Slg=collection, Typ=shared, workflow=self.controlled)
        Obj.objects.create(invnr="B1", Slg=self.slg, Typ=shared)
        Obj.objects.create(invnr="CAR-N-2", Slg=self.slg, Typ=other)
        Obj.objects.create(invnr="A3", Slg=collection, Typ=self.typ)
        api = APIClient()
        api.force_authenticate(User.objects.create(username="reader"))
        rows = api.get("/api/muenztyp_filter/", {"review": "index"}).json()["types"]
        self.assertEqual([(r["id"], r["landessammlungen_noe"]) for r in rows],
                         [(shared.pk, True), (other.pk, False)])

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
