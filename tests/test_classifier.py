import unittest
from types import SimpleNamespace
from subextractor.classifier import classify_track, skip_reasons

class ClassifierTests(unittest.TestCase):
    def test_cc_is_sdh_standalone(self):
        self.assertTrue(classify_track("Portuguese CC")["sdh"])
        self.assertFalse(classify_track("success")["sdh"])

    def test_lyrics_is_forced(self):
        result = classify_track("English Lyrics")
        self.assertTrue(result["forced"])
        self.assertTrue(result["lyrics"])

    def test_portuguese_forced_title_matches_masculine_and_feminine(self):
        for title in ("Português forçado", "Português forçada", "Português forçados", "Português forçadas"):
            with self.subTest(title=title):
                self.assertTrue(classify_track(title)["forced"])

    def test_no_ocr(self):
        args = SimpleNamespace(no_sdh=False, no_forced=False, no_commentary=False, no_ocr=True)
        self.assertTrue(skip_reasons(classify_track(""), args, "S_HDMV/PGS"))

if __name__ == "__main__":
    unittest.main()
