from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APIClient

from .models import Muenztyp
from .test_bugfix_regressions import Fixtures


class TypeReviewTests(Fixtures, TestCase):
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
