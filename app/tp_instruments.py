# -*- coding: utf-8 -*-
"""Lab instrument profiles for TP Radar.

The lab instruments run with a **French** user interface, so every operation in
a protocol guide must name the field exactly as it appears on screen (``Forme``,
``Amplitude``, ``Décalage``, ``Couplage``...).  This module owns that vocabulary
and the unit conventions, and hands it to the LLM as a constrained cheat sheet;
it no longer renders a generic "instrument settings" section.
"""
from __future__ import annotations

import re

GFB = "gfB"
SCOPE = "oscilloscope"

PROFILES: dict[str, dict] = {
    GFB: {
        "device": "Générateur de fonctions AFG-2225 (gfB)",
        "fields": [
            ("Forme", "Sinusoïdale / Carrée / Triangle / Rampe / Bruit", "波形选择"),
            ("Fréquence", "Hz, kHz, MHz（数字键盘 + 单位键）", "频率"),
            ("Amplitude", "Vpp（峰峰值），不是有效值也不是峰值", "幅值：峰峰值"),
            ("Décalage", "V DC（直流偏置，可正可负）", "直流偏置"),
            ("Phase", "°（两通道之间的相位差）", "相位"),
            ("Impédance", "Haute impédance / 50 Ω", "输出阻抗"),
            ("Sortie", "ON / OFF（CH1、CH2 各自独立）", "输出开关"),
        ],
        "conversions": [
            "v(t) = A + B cos(ωt + φ) → Décalage = A，Amplitude = 2B（Vpp）",
            "三角波/方波在 [min, max] → Décalage = (min+max)/2，Amplitude = max−min（Vpp）",
            "两路同频 → 先设 CH1 的 Fréquence，再把 CH2 的 Fréquence 设成同一个值",
        ],
        "cautions": [
            "Amplitude 面板填的是 Vpp：讲义给的 B 是余弦幅值，要乘 2",
            "偏置较大时（如 8,700 V 量级）先确认示波器通道档位和耦合方式再接入",
        ],
    },
    SCOPE: {
        "device": "Oscilloscope Tektronix DPO2012B",
        "fields": [
            ("CH1 / CH2", "黄色按钮 1 / 蓝色按钮 2，打开对应通道菜单", "通道菜单"),
            ("Couplage", "CC / CA / Masse", "输入耦合"),
            ("Sonde", "1× / 10×（必须与探头实际衰减一致）", "探头衰减"),
            ("Échelle verticale", "V/div 旋钮", "垂直档位"),
            ("Position", "垂直位置旋钮", "垂直位置"),
            ("Base de temps", "s/div 旋钮", "水平档位"),
            ("Déclenchement", "Source、Pente (montante/descendante)、Niveau", "触发"),
            ("Acquisition", "Moyennage / Détection de crête", "采集模式"),
            ("Mesures", "Ajouter une mesure : Moyenne, Amplitude, Crête-à-crête, Fréquence, Période", "自动测量"),
            ("Curseurs", "Type = Amplitude / Temps", "光标"),
        ],
        "conversions": [
            "Couplage CA 会去掉直流分量：观察偏置必须留在 CC",
            "Couplage Masse 把输入端接地，用来确认零电平位置",
        ],
        "cautions": [
            "测量前先核对 Sonde 的 1×/10× 与探头实际档位，否则读数差 10 倍",
            "CA 耦合相当于高通，低频或含直流的信号读数不可信",
            "自动测量前先用 Échelle verticale 让波形占 3–5 格，否则量化误差大",
        ],
    },
}

_PATTERNS = {
    GFB: re.compile(r"\b(gf\s?b|gbf|g[ée]n[ée]rateur|afg\s?-?2225|signal sinuso)", re.I),
    SCOPE: re.compile(r"\b(oscilloscope|oscillo|dpo\s?-?2012|voie\s*[12]|couplage)", re.I),
}


def detect(text: str) -> list[str]:
    """Return instrument keys mentioned in a chunk of handout text."""
    return [key for key, rx in _PATTERNS.items() if rx.search(text or "")]


def cautions_for(text: str) -> list[str]:
    """Safety/accuracy cautions for the instruments named in ``text``."""
    out: list[str] = []
    for key in detect(text):
        for c in PROFILES[key]["cautions"]:
            if c not in out:
                out.append(c)
    return out


def cheatsheet() -> str:
    """French UI vocabulary + unit rules, injected into the analysis prompt."""
    lines: list[str] = []
    for key in (GFB, SCOPE):
        p = PROFILES[key]
        lines.append(f"### {p['device']}")
        lines.append("面板字段（法语界面，写操作步骤时必须用这些名字）：")
        for name, values, zh in p["fields"]:
            lines.append(f"- `{name}`（{zh}）：{values}")
        lines.append("换算规则：")
        for rule in p["conversions"]:
            lines.append(f"- {rule}")
        lines.append("")
    return "\n".join(lines).strip()


def settings_for(text: str, with_cautions: bool = True) -> dict:
    """Kept for older callers: devices mentioned in ``text``."""
    keys = detect(text)
    if not keys:
        return {}
    devices = [{"device": PROFILES[k]["device"],
                "settings": [{"fr": n, "zh": v} for n, v, _ in PROFILES[k]["fields"]]}
               for k in keys]
    cautions: list[str] = []
    if with_cautions:
        for k in keys:
            cautions.extend(PROFILES[k]["cautions"])
    return {"devices": devices, "cautions": cautions}
