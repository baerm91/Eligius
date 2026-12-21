from django.test import SimpleTestCase

from .models import Slg, SlgTeil, build_bild_urls_for_invnr


class LocalPhotoTests(SimpleTestCase):
    def setUp(self):
        self.collection = Slg(name="Landessammlungen", lokaler_ordnername="LSNOE",
                              bildurl="https://example.org/fotos/LSNOE/RA/")
        self.part = SlgTeil(name="Römische Archäologie", lokaler_unterordner="RA",
                            idfk_Slg_SlgTeil=self.collection, bilder_lokal=True)

    def test_ranges_and_sides(self):
        for number, folder in [(1, "1-999"), (999, "1-999"), (1000, "1000-1999"),
                               (1999, "1000-1999"), (2000, "2000-2999"), (53037, "53000-53999")]:
            with self.subTest(number=number):
                inv = f"CAR-N-{number}"
                urls = build_bild_urls_for_invnr(inv, self.collection, self.part)
                base = f"/fotos/LSNOE/RA/{folder}/"
                for side, suffix in [("av", "a00"), ("rv", "r00")]:
                    self.assertEqual(urls[side], f"{base}{inv}{suffix}.jpg")
                    self.assertEqual(urls["thumbnail_" + side], f"{base}thumbnails/{inv}{suffix}.webp")

    def test_external_and_other_folders_stay_flat(self):
        self.part.bilder_lokal = False
        self.assertEqual(build_bild_urls_for_invnr("CAR-N-1234", self.collection, self.part)["av"],
                         self.collection.bildurl + "CAR-N-1234a00.jpg")
        self.part.bilder_lokal = True
        self.part.lokaler_unterordner = "UHA"
        self.assertTrue(build_bild_urls_for_invnr("CAR-N-1234", self.collection, self.part)["av"]
                        .endswith("/lsnoe/uha/CAR-N-1234a00.jpg"))

    def test_part_only_and_external_fallback(self):
        self.collection.lokaler_ordnername = None
        self.part.lokaler_unterordner = "LSNOE/RA"
        urls = build_bild_urls_for_invnr("CAR-N-1000", self.collection, self.part)
        self.assertEqual(urls["av"], "/fotos/LSNOE/RA/1000-1999/CAR-N-1000a00.jpg")
        self.assertEqual(urls["thumbnail_rv_alt"], self.collection.bildurl + "thumbnails/CAR-N-1000r00.webp")
        self.assertEqual(build_bild_urls_for_invnr("OTHER", self.collection, self.part)["av"],
                         self.collection.bildurl + "OTHERa00.jpg")

    def test_other_identifiers_stay_flat(self):
        self.collection.bildurl = None
        self.assertEqual(build_bild_urls_for_invnr("CAR-N-1b", self.collection, self.part)["av"],
                         "/fotos/LSNOE/RA/CAR-N-1ba00.jpg")

    def test_uha_default_photo_folder(self):
        self.collection.name = "Landessammlungen Niederösterreich"
        self.collection.lokaler_ordnername = self.part.lokaler_unterordner = None
        self.part.name = "Urgeschichte und Historische Archäologie"
        urls = build_bild_urls_for_invnr("NUM-5748.457", self.collection, self.part)
        self.assertEqual(urls["av"], "/fotos/LSNOE/UHA/NUM-5748.457a00.jpg")

    def test_temporary_photo_redirect(self):
        for photo in ("RA/1000-1999/CAR-N-1000a00.jpg", "UHA/thumbnails/NUM-5748.457r00.webp"):
            path = "/fotos/LSNOE/" + photo
            self.assertRedirects(self.client.get(path), "/static" + path, fetch_redirect_response=False)
