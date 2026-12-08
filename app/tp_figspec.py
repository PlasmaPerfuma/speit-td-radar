"""Draw simple lab schematics from a structured spec (no LLM here).

The analyser returns a *spec* such as::

    {"kind": "chain", "title": "Filtre RC passe-haut",
     "source": {"label": "GBF", "value": "v_e(t)"},
     "series": [{"type": "R", "label": "R", "value": "1 kΩ"}],
     "shunt":  [{"type": "C", "label": "C", "value": "1 µF"}],
     "probe":  {"label": "CH1", "value": "v_s(t)"}}

which is drawn as: source on the left rail, the series elements along the top
rail, the shunt element down to the bottom rail, and the probe on the right.
That covers the divider / filter circuits this course actually uses; anything
the spec cannot express (Bode curves, block diagrams) is simply not drawn.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import Circle, Rectangle  # noqa: E402

INK = "#22262B"
ACCENT = "#2F6F6B"
BG = "#FFFFFF"

TOP = 1.35
BOTTOM = 0.30
MID = (TOP + BOTTOM) / 2
R_SRC = 0.34


def _clean(text: Any) -> str:
    return str(text or "").replace("$", "").strip()


_VAR_RE = re.compile(r"^([A-Za-z])_\{?([A-Za-z0-9,]+)\}?(\(t\))?$")


def _var(text: Any) -> str:
    """``v_e(t)`` → mathtext ``$v_{e}(t)$`` so the subscript really is one."""
    raw = _clean(text)
    m = _VAR_RE.match(raw)
    if not m:
        return raw
    base, sub, call = m.groups()
    return "${}_{}{}$".format(base, "{" + sub + "}", call or "")


def _lead(ax, x0: float, y0: float, x1: float, y1: float) -> None:
    ax.plot([x0, x1], [y0, y1], lw=1.5, color=INK, solid_capstyle="round")


def _resistor_h(ax, x0: float, x1: float, y: float) -> None:
    w = x1 - x0
    bh, bw = 0.26, max(0.4, w * 0.62)
    ax.add_patch(Rectangle((x0 + (w - bw) / 2, y - bh / 2), bw, bh,
                           fill=False, lw=1.5, ec=INK))
    _lead(ax, x0, y, x0 + (w - bw) / 2, y)
    _lead(ax, x0 + (w + bw) / 2, y, x1, y)


def _cap_h(ax, x0: float, x1: float, y: float) -> None:
    mid = (x0 + x1) / 2
    _lead(ax, x0, y, mid - 0.07, y)
    _lead(ax, mid + 0.07, y, x1, y)
    ax.plot([mid - 0.07] * 2, [y - 0.26, y + 0.26], lw=1.9, color=INK)
    ax.plot([mid + 0.07] * 2, [y - 0.26, y + 0.26], lw=1.9, color=INK)


def _ind_h(ax, x0: float, x1: float, y: float) -> None:
    n = 4
    span = x1 - x0
    step = span / n
    _lead(ax, x0, y, x1, y)
    for i in range(n):
        cx = x0 + step * (i + 0.5)
        ax.add_patch(matplotlib.patches.Arc((cx, y), step * 0.95, 0.30,
                                            theta1=0, theta2=180, lw=1.5, color=INK))


def _resistor_v(ax, x: float, y0: float, y1: float) -> None:
    h = y1 - y0
    bh = max(0.4, h * 0.62)
    ax.add_patch(Rectangle((x - 0.13, y0 + (h - bh) / 2), 0.26, bh,
                           fill=False, lw=1.5, ec=INK))
    _lead(ax, x, y0, x, y0 + (h - bh) / 2)
    _lead(ax, x, y0 + (h + bh) / 2, x, y1)


def _cap_v(ax, x: float, y0: float, y1: float) -> None:
    mid = (y0 + y1) / 2
    _lead(ax, x, y0, x, mid - 0.07)
    _lead(ax, x, mid + 0.07, x, y1)
    ax.plot([x - 0.26, x + 0.26], [mid - 0.07] * 2, lw=1.9, color=INK)
    ax.plot([x - 0.26, x + 0.26], [mid + 0.07] * 2, lw=1.9, color=INK)


def _ind_v(ax, x: float, y0: float, y1: float) -> None:
    n = 4
    span = y1 - y0
    step = span / n
    _lead(ax, x, y0, x, y1)
    for i in range(n):
        cy = y0 + step * (i + 0.5)
        ax.add_patch(matplotlib.patches.Arc((x, cy), 0.30, step * 0.95,
                                            theta1=-90, theta2=90, lw=1.5, color=INK))


def _ground(ax, x: float, y: float) -> None:
    _lead(ax, x, y, x, y - 0.16)
    for i, half in enumerate((0.22, 0.14, 0.07)):
        ax.plot([x - half, x + half], [y - 0.16 - i * 0.09] * 2, lw=1.5, color=INK)


def draw(spec: dict[str, Any], out_png: str | Path) -> str:
    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)

    source = spec.get("source") or {}
    series = [s for s in (spec.get("series") or []) if s]
    shunt = [s for s in (spec.get("shunt") or []) if s]
    probe = spec.get("probe") or {}
    title = _clean(spec.get("title"))

    n = max(1, len(series))
    width = 2.2 + 1.7 * n
    fig, ax = plt.subplots(figsize=(width, 2.3), dpi=300)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)

    x_rail = 0.85
    # 电源画在左轨上：圆上下各接一段引线，避免导线穿过圆
    ax.add_patch(Circle((x_rail, MID), R_SRC, fill=False, lw=1.5, ec=INK))
    ax.text(x_rail, MID + 0.02, "~", ha="center", va="center", fontsize=14, color=ACCENT)
    _lead(ax, x_rail, TOP, x_rail, MID + R_SRC)
    _lead(ax, x_rail, MID - R_SRC, x_rail, BOTTOM)
    ax.text(x_rail - R_SRC - 0.14, MID + 0.10, _clean(source.get("label")),
            ha="right", va="center", fontsize=9.5, color=INK, fontweight="bold")
    if source.get("value"):
        ax.text(x_rail - R_SRC - 0.14, MID - 0.16, _var(source.get("value")),
                ha="right", va="center", fontsize=9, color=ACCENT, style="italic")

    x = x_rail + 0.55
    _lead(ax, x_rail, TOP, x, TOP)
    for part in series:
        seg = 1.55
        kind = _clean(part.get("type")).upper()
        x0, x1 = x, x + seg
        if kind.startswith("C"):
            _cap_h(ax, x0, x1, TOP)
        elif kind.startswith("L"):
            _ind_h(ax, x0, x1, TOP)
        else:
            _resistor_h(ax, x0, x1, TOP)
        ax.text((x0 + x1) / 2, TOP + 0.30, _clean(part.get("label")),
                ha="center", va="bottom", fontsize=9.5, color=INK, fontweight="bold")
        if part.get("value"):
            ax.text((x0 + x1) / 2, TOP + 0.55, _clean(part.get("value")),
                    ha="center", va="bottom", fontsize=8.5, color=ACCENT)
        x = x1

    x_node = x
    if shunt:
        part = shunt[0]
        kind = _clean(part.get("type")).upper()
        if kind.startswith("C"):
            _cap_v(ax, x_node, BOTTOM, TOP)
        elif kind.startswith("L"):
            _ind_v(ax, x_node, BOTTOM, TOP)
        else:
            _resistor_v(ax, x_node, BOTTOM, TOP)
        ax.text(x_node + 0.34, MID + 0.12, _clean(part.get("label")),
                ha="left", va="center", fontsize=9.5, color=INK, fontweight="bold")
        if part.get("value"):
            ax.text(x_node + 0.34, MID - 0.14, _clean(part.get("value")),
                    ha="left", va="center", fontsize=8.5, color=ACCENT)

    # 下轨 + 接地
    _lead(ax, x_rail - 0.10, BOTTOM, x_node, BOTTOM)
    _ground(ax, x_rail - 0.10, BOTTOM)

    if probe:
        ax.annotate("", xy=(x_node, TOP), xytext=(x_node + 0.62, TOP + 0.62),
                    arrowprops={"arrowstyle": "->", "lw": 1.2, "color": ACCENT})
        ax.text(x_node + 0.66, TOP + 0.66, _clean(probe.get("label")),
                fontsize=9.5, color=ACCENT, fontweight="bold")
        if probe.get("value"):
            ax.text(x_node + 0.66, TOP + 0.40, _var(probe.get("value")),
                    fontsize=9, color=ACCENT, style="italic")

    if title:
        ax.set_title(title, fontsize=10.5, color=INK, pad=8)
    ax.set_xlim(x_rail - 0.95, x_node + 1.55)
    ax.set_ylim(BOTTOM - 0.55, TOP + 1.05)
    ax.set_aspect("equal")
    ax.axis("off")
    fig.tight_layout(pad=0.25)
    fig.savefig(out, dpi=300, facecolor=BG)
    plt.close(fig)
    return str(out)


def drawable(spec: dict[str, Any]) -> bool:
    if not isinstance(spec, dict):
        return False
    if _clean(spec.get("kind")).lower() not in {"", "chain"}:
        return False
    return bool(spec.get("source") or spec.get("series") or spec.get("shunt"))
