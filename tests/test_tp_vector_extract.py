# -*- coding: utf-8 -*-
import unittest

from app.tp_vector_extract import _split_formula_text, _split_heading_body


def group(text: str, kind: str = "paragraph"):
    return {"text": text, "kind": kind, "bbox": [0, 0, 100, 10],
            "size": 11.96, "bold": True}


class TpVectorExtractTests(unittest.TestCase):
    def test_split_section_heading_from_body(self):
        parts = _split_heading_body(group("Étude théorique 1.2 L’expérience se déroule en trois étapes :"))
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts[0]["text"], "1.2 Étude théorique")
        self.assertTrue(parts[1]["text"].startswith("L’expérience"))

    def test_split_protocol_heading_from_body(self):
        parts = _split_heading_body(group("Protocole 4 Prendre quelques glaçons et réaliser cette expérience."))
        self.assertEqual(parts[0]["text"], "Protocole 4")
        self.assertTrue(parts[1]["text"].startswith("Prendre"))

    def test_split_display_formula_from_question(self):
        parts = _split_formula_text(group("3. En utilisant la loi des gaz parfaits, montrer que : dV = Pi −Pf . V Pi"))
        self.assertEqual(len(parts), 2)
        self.assertTrue(parts[0]["text"].endswith(":"))
        self.assertEqual(parts[1]["kind"], "formula")
        self.assertIn("dV", parts[1]["text"])


if __name__ == "__main__":
    unittest.main()
