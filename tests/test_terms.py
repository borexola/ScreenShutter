"""Who to ask about commercial use: the same words everywhere, and only the page is a link."""
import re
import unittest
from pathlib import Path

import screenshutter as s

ROOT = Path(__file__).resolve().parents[1]


class Terms(unittest.TestCase):
    def test_the_words(self):
        self.assertEqual(s.TERMS, "Free for private and other non-commercial use, source code included. For commercial use, "
                         "contact Oluwabori Olaleye on GitHub: https://github.com/borexola "
                         "(40204337+borexola@users.noreply.github.com)")

    def test_the_readme_says_the_same(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"(`{s.CONTACT_ADDRESS}`)", text)  # as code, or GitHub makes a mail link of it
        self.assertIn(s.TERMS, text.replace("`", ""))

    def test_only_the_page_is_a_link(self):
        for text in (s.TERMS_WITH_LINK, s.LICENCE):
            self.assertEqual(re.findall('href="([^"]*)"', text), [s.CONTACT_PAGE])
            self.assertNotIn("mailto", text)
            self.assertIn(f"({s.CONTACT_ADDRESS})", text)

    def test_it_is_written_in_one_place_of_the_program(self):
        for file in (ROOT / "screenshutter").glob("*.py"):
            if file.name != "__init__.py":
                self.assertNotIn("borexola", file.read_text(encoding="utf-8"), file.name)


if __name__ == "__main__":
    unittest.main()
