"""Sanity checks for mathify behaviour (no LaTeX run needed)."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))

from app.tp_vector_render import mathify  # noqa: E402


def prose_only(tex: str) -> str:
    """Drop math spans: what remains is typeset in text mode."""
    return re.sub(r"\$[^$]*\$", "", tex)


class MathifyTests(unittest.TestCase):
    def test_bare_frac_is_put_in_math(self):
        src = r"Avant compensation, la puissance vaut \cos\varphi_0=\frac{R_b}{R_b+R}."
        out = mathify(src)
        self.assertNotIn("\\", prose_only(out))
        self.assertIn("\\frac", out)
        self.assertTrue(out.startswith("Avant compensation"))

    def test_keeps_prose_out_of_math(self):
        src = r"on en déduit R_b=R\left(\frac{U_g}{U_{eff,max}}-1\right)."
        out = mathify(src)
        self.assertNotIn("\\", prose_only(out))
        self.assertTrue(out.startswith("on en déduit "))

    def test_existing_math_untouched(self):
        src = r"la valeur efficace est $V_{eff}=A/\sqrt{2}$, donc"
        out = mathify(src)
        self.assertIn("$V_{eff}=A/\\sqrt{2}$", out)
        self.assertIn("donc", out)


if __name__ == "__main__":
    unittest.main()
