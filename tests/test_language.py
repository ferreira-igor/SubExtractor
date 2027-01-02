import unittest
from subextractor.language import identify_language, select_language_candidates

class LanguageTests(unittest.TestCase):
    def test_portuguese_brazil_from_title(self):
        self.assertEqual(identify_language("por", "pt-419", "Português (Brasil)"), "pt-BR")

    def test_ietf_region(self):
        self.assertEqual(identify_language("eng", "en-US", ""), "en-US")

    def test_regional_fallback(self):
        items = [{"language":"pt"}, {"language":"pt-BR"}]
        self.assertEqual([x["language"] for x in select_language_candidates(items, ["pt-BR"])], ["pt-BR"])

    def test_conflicting_region_is_not_used_as_regional_fallback(self):
        items = [{"language": "pt-PT"}]
        self.assertEqual(
            [x["language"] for x in select_language_candidates(items, ["pt-BR"])],
            [],
        )

    def test_regional_fallback_is_case_insensitive(self):
        items = [{"language": "pt-PT"}, {"language": "pt"}]
        self.assertEqual(select_language_candidates(items, ["PT-BR"]), [items[1]])

if __name__ == "__main__":
    unittest.main()
