# -*- coding: utf-8 -*-
import shutil
import unittest
from pathlib import Path

import pymupdf

from statement_guard import validate_statements


class StatementGuardTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parent / "_tmp_statement_guard"
        self.root.mkdir(parents=True, exist_ok=True)
        self.pdf = self.root / "source.pdf"
        doc = pymupdf.open()
        page = doc.new_page()
        page.insert_text((72, 72), "Exercice 1.")
        page.insert_text((72, 96), "1. Calculer ln(x).")
        page.insert_text((72, 120), "2. Calculer sin(x).")
        doc.save(self.pdf)
        doc.close()

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _data(self, statement):
        return {"exercises": [{"no": "Exercice 1.1", "statement_fr": statement}]}

    def test_matching_function_passes(self):
        self.assertEqual(validate_statements(self._data("Calculer $\\ln x$"), self.pdf), [])

    def test_invented_function_is_reported(self):
        issues = validate_statements(
            self._data("Calculer $\\int_1^2 \\frac{1}{x\\sqrt{x-1}} dx$"), self.pdf)
        self.assertTrue(any("sqrt" in issue for issue in issues), issues)


if __name__ == "__main__":
    unittest.main()
