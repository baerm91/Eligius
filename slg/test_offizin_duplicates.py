from django.core.exceptions import ValidationError
from django.test import TestCase

from slg.models import AvOffizin, RvOffizin
from slg.serializers import AvOffizinSerializer, RvOffizinSerializer


class OffizinDuplicateTests(TestCase):
    def test_model_and_api_reject_duplicates(self):
        for model, serializer in ((AvOffizin, AvOffizinSerializer), (RvOffizin, RvOffizinSerializer)):
            first = model.objects.create(name=' A ')
            self.assertEqual(first.name, 'A')
            for name in ('A', ' A', 'Α'):  # das letzte ist ein griechisches Alpha
                with self.assertRaises(ValidationError):
                    model.objects.create(name=name)
                with self.assertRaises(ValidationError):
                    model(name=name).full_clean()
                self.assertFalse(serializer(data={'name': name}).is_valid())
            first.save()
            self.assertTrue(serializer(first, data={'name': 'A'}).is_valid())
            self.assertEqual(model.objects.count(), 1)

    def test_existing_distinct_readings_stay_allowed(self):
        names = ['A', 'B', 'C', 'D', 'DΔ', 'E', 'ϵ', 'Γ', 'Δ', 'Δ∈', '∈Δ', 'S', 'ς', 'Z', 'Θ', 'IIII', 'IV', 'V', 'VI']
        for name in names:
            RvOffizin.objects.create(name=name)
        self.assertEqual(RvOffizin.objects.count(), len(names))
