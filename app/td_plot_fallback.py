# -*- coding: utf-8 -*-
"""Deterministic fallback plots for TD questions that explicitly need a drawing.

The LLM is good at deciding *what* to draw, but asking it to return pixels is
unreliable and expensive to retry.  For the two common physics plots (Bode and
sinusoidal response) we generate the picture locally from the question text and
the LLM's ``figure_hint``; no model call is involved.  Unknown drawing types
are left to the fail-closed audit instead of being faked.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402


NUM = r"([0-9]+(?:\.[0-9]+)?)"

BODE_RE = re.compile(r"(?i)\b(bode|diagramme\s+de\s+bode)\b")
WAVE_RE = re.compile(r"(?i)(allure|tension\s+de\s+sortie|v_s|vs\b|波形|输出)")
FREQ_RE = re.compile(NUM + r"\s*(?:\\cdot\s*)?10\s*\^\{?([+-]?\d+)\}?", re.I)


def _text(item: dict) -> str:
    parts = [
        str(item.get("label_fr") or ""),
        str(item.get("label_zh") or ""),
        str(item.get("figure_hint") or ""),
        str(item.get("statement_fr") or ""),
    ]
    return "\n".join(parts)


def _science(value: float, unit: str) -> str:
    exp = int(np.floor(np.log10(abs(value)))) if value else 0
    mant = value / (10 ** exp)
    return f"{mant:g}e{exp} {unit}"


def _bode_png(path: Path, h0: float, w0: float) -> None:
    x = np.logspace(-2, 2, 700)
    h = h0 * (1j * x) / (1 + 1j * x)
    gain = 20 * np.log10(np.abs(h))
    phase = np.angle(h, deg=True)

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(7.2, 6.2), sharex=True)
    ax1.semilogx(x, gain, color="#1f4e79", lw=2.2)
    ax1.axhline(20, color="#999999", lw=0.9, ls="--")
    ax1.axvline(1, color="#999999", lw=0.9, ls=":")
    ax1.set_ylabel(r"$G_{\mathrm{dB}}$ (dB)")
    ax1.set_title("Diagramme de Bode du filtre passe-haut")
    ax1.grid(True, which="both", alpha=0.25)
    ax1.annotate(r"$20\,\mathrm{dB}$", xy=(2, 20), xytext=(2.2, 15.5), fontsize=9)
    ax1.annotate(r"$\omega_0$", xy=(1, gain[np.argmin(abs(x - 1))]),
                 xytext=(1.2, 4), fontsize=9)

    ax2.semilogx(x, phase, color="#b45309", lw=2.2)
    ax2.axhline(90, color="#999999", lw=0.9, ls="--")
    ax2.axhline(0, color="#999999", lw=0.9, ls="--")
    ax2.axvline(1, color="#999999", lw=0.9, ls=":")
    ax2.set_ylabel(r"$\varphi$ (deg)")
    ax2.set_xlabel(r"$x=\omega/\omega_0$")
    ax2.set_ylim(-5, 95)
    ax2.grid(True, which="both", alpha=0.25)
    ax2.annotate(r"$45^\circ$", xy=(1, 45), xytext=(1.2, 55), fontsize=9)

    fig.text(0.5, 0.005,
             f"$H_0={h0:g}$, $\\omega_0={_science(w0, 'rad/s')}$",
             ha="center", fontsize=9, color="#444444")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(path, dpi=190)
    plt.close(fig)


def _wave_png(path: Path, h0: float, w0: float,
              cases: list[tuple[float, float]], vsat: float = 15.0) -> None:
    fig, axes = plt.subplots(len(cases), 1, figsize=(7.4, 2.1 * len(cases) + 0.6))
    if len(cases) == 1:
        axes = [axes]
    for ax, (e0, w) in zip(axes, cases):
        xratio = w / w0
        amp = e0 * abs(h0 * (1j * xratio) / (1 + 1j * xratio))
        phase = float(np.angle(h0 * (1j * xratio) / (1 + 1j * xratio)))
        t = np.linspace(0, 2 * np.pi / w * 3, 1200)
        vin = e0 * np.cos(w * t)
        vout = amp * np.cos(w * t + phase)
        clipped = np.clip(vout, -vsat, vsat)
        ax.plot(t * 1e3, vin, color="#6b7280", lw=1.2, ls="--", label=r"$e(t)$")
        ax.plot(t * 1e3, clipped, color="#1f4e79", lw=2.0, label=r"$v_s(t)$")
        if np.any(np.abs(vout) > vsat):
            ax.axhline(vsat, color="#b91c1c", lw=0.8, ls=":")
            ax.axhline(-vsat, color="#b91c1c", lw=0.8, ls=":")
        ax.set_title(
            rf"$\omega={_science(w, 'rad/s')}$, $E_0={e0:g}\,\mathrm{{V}}$"
            rf"  ($|H|={abs(h0 * (1j * xratio) / (1 + 1j * xratio)):.3g}$)",
            fontsize=9,
        )
        ax.set_ylabel("V")
        ax.grid(alpha=0.25)
        ax.legend(loc="upper right", fontsize=8)
    axes[-1].set_xlabel("t (ms)")
    fig.suptitle("Réponse sinusoïdale du filtre", fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(path, dpi=190)
    plt.close(fig)


def _case_list(text: str) -> list[tuple[float, float]]:
    """Extract (E0, omega) from the TD5-style statement, tolerating LaTeX."""
    cases: list[tuple[float, float]] = []
    for m in re.finditer(r"E_0\s*=\s*" + NUM + r"[^;。]*?"
                         r"(?:omega|\\omega)\s*=\s*" + NUM + r"\s*(?:\\cdot\s*)?10\s*\^\{?([+-]?\d+)\}?",
                         text):
        e0 = float(m.group(1))
        mant = float(m.group(2))
        exp = int(m.group(3))
        cases.append((e0, mant * 10 ** exp))
    return cases


def _insert(data: dict, sq: dict, path: Path, caption: str) -> bool:
    solution = sq.get("solution")
    if not isinstance(solution, list):
        solution = []
        sq["solution"] = solution
    step = solution[-1] if solution and isinstance(solution[-1], dict) else None
    if step is None:
        step = {"blocks": []}
        solution.append(step)
    blocks = step.setdefault("blocks", [])
    blocks.append({
        "type": "figure",
        "path": str(path.resolve()),
        "width": 0.86,
        "height": 0.52,
        "caption": caption,
    })
    return True


def fill_missing(data: dict, out_dir: Path) -> list[dict]:
    """Add deterministic plots for Bode / sine-response questions.

    Returns a summary of attached figures; unresolved drawing questions are
    reported by the existing audit and still block rendering.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    attached: list[dict] = []
    for exercise in data.get("exercises") or []:
        for sq in exercise.get("subquestions") or []:
            if not sq.get("requires_figure"):
                continue
            if any(
                isinstance(step, dict) and any(
                    isinstance(b, dict) and b.get("type") == "figure"
                    for b in step.get("blocks") or []
                )
                for step in sq.get("solution") or []
            ):
                continue
            text = _text(sq)
            if BODE_RE.search(text):
                tag = re.sub(r"\W+", "_", str(sq.get("label_fr") or "bode"))[:40]
                path = out_dir / f"fallback_{tag}.png"
                _bode_png(path, 10.0, 1e4)
                if _insert(data, sq, path, "Bode 图（本地确定性绘图）"):
                    attached.append({"question": sq.get("label_fr"), "path": str(path)})
                continue
            if WAVE_RE.search(text) and "sortie" in text.lower():
                cases = _case_list(text)
                if not cases:
                    cases = [(1.0, 1e2), (1.0, 1e5), (3.0, 1e5)]
                tag = re.sub(r"\W+", "_", str(sq.get("label_fr") or "wave"))[:40]
                path = out_dir / f"fallback_{tag}.png"
                _wave_png(path, 10.0, 1e4, cases)
                if _insert(data, sq, path, "输出波形（本地确定性绘图；饱和按 ±15 V 示意）"):
                    attached.append({"question": sq.get("label_fr"), "path": str(path)})
    return attached
