"""LaTeX flow renderer for vector-text TP annotated editions.

The source text is typeset with Latin Modern; only genuine figures are
included as cropped images.  Chinese translations sit directly below each
source paragraph without a filled box, and protocol notes are ordinary
flowing sections rather than independent cards.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import td_render
from td_render import text_escape


PREAMBLE = r"""\documentclass[UTF8,a4paper,10pt]{ctexart}
\usepackage{amsmath,amssymb}
\usepackage{graphicx}
\usepackage{xcolor}
\usepackage{enumitem}
\usepackage{needspace}
\usepackage{fancyhdr}
\usepackage[margin=20mm,top=18mm,bottom=18mm,headheight=14pt]{geometry}
\usepackage{lmodern}
\usepackage{tcolorbox}
\tcbuselibrary{breakable,skins}
\setCJKmainfont{SimSun}[BoldFont=SimHei]
\definecolor{accent}{HTML}{2F6F6B}
\definecolor{procaccent}{HTML}{8C6A32}
\definecolor{trans}{HTML}{666666}
\definecolor{taskbg}{HTML}{F5FBF7}
\definecolor{procbg}{HTML}{FAF6E7}
\definecolor{qbg}{HTML}{F7F9F8}
\definecolor{qrule}{HTML}{7FA8A3}
\newtcolorbox{taskbox}{enhanced,breakable,frame hidden,colback=taskbg,colframe=taskbg,boxrule=0pt,arc=1pt,left=6pt,right=6pt,top=4pt,bottom=4pt,before skip=5pt,after skip=5pt,before upper={\raggedright}}
\newtcolorbox{protocolbox}{enhanced,breakable,frame hidden,colback=procbg,colframe=procbg,boxrule=0pt,arc=1pt,left=6pt,right=6pt,top=4pt,bottom=4pt,before skip=5pt,after skip=5pt,fontupper=\fontsize{9.9}{12.2}\selectfont,before upper={\raggedright}}
\newtcolorbox{qbox}{enhanced,breakable,frame hidden,colback=qbg,colframe=qbg,boxrule=0pt,arc=1pt,left=7pt,right=5pt,top=3pt,bottom=3pt,before skip=2pt,after skip=5pt,fontupper=\fontsize{9.7}{12.0}\selectfont,borderline west={1.4pt}{0pt}{qrule},before upper={\raggedright}}
\setlength{\parindent}{0pt}
\setlength{\parskip}{.38em}
\linespread{1.12}
\setlength{\abovedisplayskip}{3pt}
\setlength{\belowdisplayskip}{3pt}
\pagestyle{fancy}
\fancyhf{}
\fancyhead[L]{\fontsize{8.6}{10}\selectfont PHY2301P Thermodynamique}
\fancyhead[R]{\fontsize{8.6}{10}\selectfont SPEIT}
\fancyfoot[C]{\fontsize{8.6}{10}\selectfont\thepage}
\fancyfoot[R]{\fontsize{8.6}{10}\selectfont Équipe physique-chimie}
\renewcommand{\headrulewidth}{0.4pt}
\renewcommand{\footrulewidth}{0.4pt}
\newcommand{\srcfont}{\fontsize{10.9}{13.4}\selectfont}
\newcommand{\zhfont}{\fontsize{9.5}{12.0}\selectfont}
\newcommand{\srctitle}[1]{\par\vspace{.2em}{\fontsize{24.79}{28}\selectfont\bfseries #1}\par\vspace{.4em}}
\newcommand{\srch}[1]{\par\Needspace{4.6\baselineskip}\vspace{1.2em}{\fontsize{17.22}{20.5}\selectfont\bfseries #1}\par\vspace{.35em}}
\newcommand{\srcsub}[1]{\par\Needspace{3.8\baselineskip}\vspace{.7em}{\fontsize{14.35}{17}\selectfont\bfseries #1}\par\vspace{.25em}}
\newcommand{\srcthree}[1]{\par\Needspace{3.2\baselineskip}\vspace{.55em}{\fontsize{11.96}{14.4}\selectfont\bfseries #1}\par\vspace{.15em}}
\newcommand{\zh}[1]{\par\vspace{.10em}{\color{trans}\zhfont\raggedright\leftskip=1.15em\relax\noindent #1\par}\vspace{.14em}}
\newcommand{\srclist}[1]{\par\Needspace{4\baselineskip}\vspace{.10em}\begin{itemize}[leftmargin=1.5em,itemsep=.14em,topsep=.16em,parsep=0pt]#1\end{itemize}}
\newcommand{\srcpair}[2]{\item #1\par\vspace{.02em}{\color{trans}\zhfont\leftskip=.55em\relax #2\par}}
\newcommand{\qitem}[2]{\par\Needspace{2.2\baselineskip}\noindent\hangindent=1.5em\hangafter=1\hspace*{1.5em}#1\par\qzh{#2}}
\newcommand{\qzh}[1]{\par\vspace{.10em}{\color{trans}\zhfont\raggedright\leftskip=\dimexpr\parindent+1.5em\relax\noindent #1\par}\vspace{.14em}}
\newcommand{\taskhead}[1]{\par\Needspace{3\baselineskip}\vspace{.8em}\noindent{\color{accent}\bfseries\fontsize{11.5}{14}\selectfont #1}\par\vspace{.2em}}
\newcommand{\prothead}[1]{\par\Needspace{8\baselineskip}\vspace{1.0em}\noindent{\color{procaccent}\bfseries\fontsize{12}{14.4}\selectfont #1}\par\vspace{.15em}}
\newcommand{\titlemeta}[1]{\par\vspace{.1em}{\color{trans}\fontsize{11}{13}\selectfont\bfseries #1}\par\vspace{.35em}}
\newcommand{\labhead}[2]{\par\Needspace{2.4\baselineskip}\noindent{\color{accent}\bfseries #1}\hspace{.4em}{\color{trans}\fontsize{8.8}{11}\selectfont #2}\par\vspace{.12em}}
\newcommand{\frline}[1]{\par\vspace{.1em}{\itshape #1}\par}
\newcommand{\warmrule}{\par\vspace{.18em}\noindent{\color{procaccent}\rule{\linewidth}{.7pt}}\par\vspace{.30em}}
\newcommand{\accentrule}{\par\vspace{.18em}\noindent{\color{accent}\rule{\linewidth}{.7pt}}\par\vspace{.30em}}
\begin{document}
\srcfont
"""


def esc(s: str) -> str:
    return text_escape(str(s or ""))


_CJK_CLOSE_OPEN_RE = re.compile(r"([）】》」』])([，。、；：！？])")

# lmmi 里没有 "γ" 这类字形：数学域内必须写成 \gamma，否则整条公式印成空白。
_GREEK_TEX = {
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta",
    "Δ": r"\Delta", "η": r"\eta", "θ": r"\theta", "λ": r"\lambda",
    "µ": r"\mu", "μ": r"\mu", "π": r"\pi", "ρ": r"\rho", "σ": r"\sigma",
    "Σ": r"\Sigma", "τ": r"\tau", "φ": r"\varphi", "ϕ": r"\varphi",
    "ω": r"\omega", "Ω": r"\Omega", "ℓ": r"\ell",
    "≈": r"\approx", "≪": r"\ll", "≫": r"\gg", "×": r"\times",
    "·": r"\cdot", "±": r"\pm", "∞": r"\infty", "→": r"\to",
}


def _math_tex(tex: str) -> str:
    """按数学域规则清理模型直接给的公式：字面希腊字母改命令。"""
    out = str(tex or "")
    for char, cmd in _GREEK_TEX.items():
        if char in out:
            out = out.replace(char, cmd + " ")
    return out.strip()


def zh_body(s: str) -> str:
    """Chinese body: escape, mathify, and keep punctuation off the next line.

    A full-width ``）`` can end a line and leave the following ``。`` stranded at
    the start of the next one.  ``\\nobreak`` alone does not help because xeCJK
    puts stretchable glue between the two characters, so the pair is boxed.
    """
    return _CJK_CLOSE_OPEN_RE.sub(r"\\mbox{\1\2}", mathify(s))


def _split_fields(text: str) -> list[str]:
    """面板字段被「、」串在同一行时拆开：每段都必须带箭头（→）。

    只看「→」不看「=」——正文里的 ``按 $R=1$ kΩ、$R'=20$ kΩ、$C=0,1$ µF 接好``
    也含多个等号和顿号，但那是句子，拆开就成了三截断句。
    """
    if text.count("→") >= 2 and "、" in text:
        parts = [p.strip() for p in text.split("、") if p.strip()]
        if len(parts) >= 2 and all("→" in p for p in parts):
            return parts
    return [text]


def _as_lines(value: Any) -> list[str]:
    """A translation or step may be one string or an array of lines."""
    if isinstance(value, (list, tuple)):
        raw = [str(x).strip() for x in value if str(x).strip()]
    else:
        text = str(value or "").strip()
        raw = [text] if text else []
    out: list[str] = []
    for item in raw:
        out.extend(_split_fields(item))
    return out


def _zh_tex(value: Any) -> str:
    lines = _as_lines(value)
    if not lines:
        return ""
    return r"\zh{" + zh_body("；".join(lines)) + "}"


# French instrument-panel field names are typeset in mono (as in the paper
# handout's key caps). Values such as CC/CA are left in the text font.
_FIELD_NAMES = (
    "Échelle verticale", "Base de temps", "Déclenchement", "Acquisition",
    "Couplage", "Impédance", "Décalage", "Fréquence", "Amplitude", "Position",
    "Mesures", "Curseurs", "Sortie", "Forme", "Phase", "Sonde",
    "CH1", "CH2",
)

_FIELD_POS_BEFORE = ("", "：", ":", "、", "（", "(", "；", ";")
_FIELD_POS_AFTER = ("→", "=", "：", ":")


def _mono_fields(text: str) -> str:
    """Wrap instrument field names in `...` so mathify typesets them in mono.

    Only field positions are wrapped (start of a line, after a separator, or
    before "→"/"="), so occurrences inside math such as V_{pp,CA} are kept.
    """
    out = str(text or "")
    for name in sorted(_FIELD_NAMES, key=len, reverse=True):
        pattern = re.compile(r"(?<![A-Za-zÀ-ÿ`])" + re.escape(name) + r"(?![A-Za-zÀ-ÿ`])")

        def wrap(m: re.Match) -> str:
            before = out[max(0, m.start() - 1):m.start()]
            after = out[m.end():m.end() + 1]
            if before in _FIELD_POS_BEFORE or after in _FIELD_POS_AFTER:
                return "`" + m.group(0) + "`"
            return m.group(0)

        out = pattern.sub(wrap, out)
    return out


_MATH_CMD_RE = re.compile(r"\\[A-Za-z]{2,}")
_MATH_STOP = set("。，；：、！？«»“”（）【】")
_MATH_ATOMS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


def _is_cjk(c: str) -> bool:
    """True for CJK ideographs, kana and full-width forms."""
    if not c:
        return False
    o = ord(c)
    return (0x3000 <= o <= 0x303F or 0x3040 <= o <= 0x30FF
            or 0x3400 <= o <= 0x4DBF or 0x4E00 <= o <= 0x9FFF
            or 0xF900 <= o <= 0xFAFF or 0xFF00 <= o <= 0xFF65)


def _wrap_leftover_math(s: str) -> str:
    """Wrap bare LaTeX fragments the model forgot to put in $...$.

    A solution line like ``vaut \\cos\\varphi_0=\\frac{R}{R+R_b}`` would print
    the backslashes literally, so the formula span around each stray command is
    boxed in math delimiters.  Prose words end the span, so ``on en déduit
    R_b=R(\\frac{...})`` keeps "on en déduit" outside.
    """
    if "\\" not in s:
        return s
    out: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        m = _MATH_CMD_RE.search(s, i)
        if not m:
            out.append(s[i:])
            break
        start = m.start()
        # Extend left over "X=" / "X(" prefixes that belong to the formula.
        left = start
        while left > i:
            chunk = s[i:left]
            mm = re.search(r"([A-Za-z][A-Za-z0-9]*(?:_\{[^{}]*\}|_[A-Za-z0-9]+)?"
                           r"\s*[=(]\s*)$", chunk)
            if not mm or mm.start() == 0 and left - len(mm.group(0)) <= i:
                break
            left = i + mm.start()
            break
        if s[left:start].strip() and not re.search(r"[=(]\s*$", s[left:start]):
            left = start
        # Walk right until the formula ends.
        depth = 0
        j = start
        while j < n:
            c = s[j]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
            elif depth <= 0:
                if c in _MATH_STOP or c in "$@\"'" or _is_cjk(c):
                    break
                if c == " ":
                    nxt = re.match(r"[A-Za-z]{3,}", s[j + 1:j + 12])
                    if nxt and s[j + 1:j + 2] != "\\":
                        break
                if c == "." and not re.match(r"\d", s[j + 1:j + 2] or " "):
                    break
            j += 1
        if s[start:j].count("{") != s[start:j].count("}"):
            # Unbalanced group: leave it alone rather than emit broken math.
            out.append(s[i:m.end()])
            i = m.end()
            continue
        body = s[left:j].rstrip()
        if not body:
            out.append(s[i:m.end()])
            i = m.end()
            continue
        out.append(s[i:left])
        out.append("$" + body + "$")
        i = left + len(body)
    return "".join(out)


def _resolve_in_math(s: str, tokens: list[str]) -> str:
    """Inline already-held math tokens inside a freshly wrapped span.

    A formula boxed as a whole may contain earlier placeholders whose values
    are "$U_g$"; nesting dollar signs inside math is an error, so the inner
    delimiters are dropped.
    """
    def repl(m: re.Match) -> str:
        body = m.group(1)
        if "@@" not in body:
            return m.group(0)
        for _ in range(6):
            if "@@" not in body:
                break
            body = re.sub(r"@@(\d+)@@",
                          lambda mm: tokens[int(mm.group(1))].strip("$"), body)
        return "$" + body + "$"

    return re.sub(r"\$([^$]*)\$", repl, s)


def _step_tex(step: Any) -> str:
    """Render a step that may hold several independent lines."""
    lines = _as_lines(step)
    if not lines:
        return ""
    return r"\par\vspace{.05em}".join(mathify(_mono_fields(ln)) for ln in lines)


def mathify(s: str) -> str:
    """Escape prose while wrapping simple math tokens in $...$."""
    s = str(s or "")
    tokens: list[str] = []
    # 句内公式：抽取时在原位置留了 ⟦M1⟧，这里换成高度约一个汉字的小图，
    # 句子不会被劈成“前半句 / 图 / 后半句”。
    s, inline_snips = _hold_inline(s)

    def hold(value: str) -> str:
        tokens.append(value)
        # Digits only: "M0" would later be caught by the X0 subscript rule and
        # the placeholder would be split apart.
        return f"@@{len(tokens) - 1}@@"

    # 模型常用 \( ... \) / \[ ... \] 写内联公式；这两组定界符在 text_escape 后
    # 会变成字面 "\\textbackslash{}("，所以先统一换成 $。
    s = re.sub(r"(?<!\\)\\[\(\[]", "$", s)
    s = re.sub(r"(?<!\\)\\[\)\]]", "$", s)

    # Protect existing math first, but normalise the literal Greek letters the
    # model likes to type inside $...$ (lmmi has no U+03B3 glyph).
    def _norm_math(m: re.Match) -> str:
        return hold("$" + _math_tex(m.group(0)[1:-1]) + "$")

    s = re.sub(r"\$[^$]*\$", _norm_math, s)
    # Unicode subscript digits ("f₀", "H₀") have no glyph in the Latin text font;
    # turn them into real math subscripts.
    sub_digits = "₀₁₂₃₄₅₆₇₈₉"

    def _subs(m: re.Match) -> str:
        digits = "".join(str(sub_digits.index(c)) for c in m.group(2))
        return hold(f"${m.group(1)}_{{{digits}}}$")

    s = re.sub(r"([A-Za-z])([₀₁₂₃₄₅₆₇₈₉]+)", _subs, s)
    # 上标负号（cm⁻¹、s⁻¹）在 lmroman 里没有字形，改写成数学上标。
    s = re.sub(r"([A-Za-z0-9])⁻([0-9]+)",
               lambda m: hold(f"${m.group(1)}^{{-{m.group(2)}}}$"), s)
    s = s.replace("⁻", "^-")
    # /ℓ/ only exists in Computer Modern, so keep it inside math; `mℓ` written as
    # backticks by the model would otherwise land in \texttt (no U+2113 there).
    s = re.sub(r"([A-Za-z])ℓ", lambda m: hold(f"${m.group(1)}_{{\\ell}}$"), s)

    def _mono(m: re.Match) -> str:
        inner = m.group(1)
        # `mℓ` / `T₁` are quantities, not instrument labels: drop the ticks and
        # let the normal math rules handle them.  Accented Latin letters are the
        # opposite case — panel labels such as `Fréquence` or `Échelle
        # verticale` must reach \texttt (LMMono10 has the Latin-1 glyphs), so the
        # test looks for math characters instead of any non-ASCII byte.
        if any(c in "ℓ₀₁₂₃₄₅₆₇₈₉⁻_^\\${}~" for c in inner):
            return inner
        return hold(r"\texttt{" + text_escape(inner) + "}")

    # Instrument field names are written as `Forme`; typeset them in mono.
    s = re.sub(r"`([^`\n]{1,40})`", _mono, s)
    # The LLM sometimes leaves LaTeX fragments in prose fields.  Convert the
    # few commands that occur in this course to readable inline math.
    s = re.sub(
        r"\\frac\{([^{}]+)\}\{([^{}]+)\}",
        lambda m: hold(f"$\\frac{{{m.group(1)}}}{{{m.group(2)}}}$"),
        s,
    )
    s = re.sub(r"\\text\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\mathrm\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\sqrt\{([^{}]+)\}", r"√(\1)", s)
    s = s.replace(r"\log_{10}", hold(r"$\log_{10}$"))
    s = re.sub(r"\\(varphi|phi|pi|omega|tau|sigma|Delta|delta|lambda|theta|rho|mu)"
               r"_\{?([A-Za-z0-9]+)\}?",
               lambda m: hold(f"$\\{m.group(1)}_{{{m.group(2)}}}$"), s)
    s = s.replace(r"\log", "log").replace(r"\ln", "ln")
    s = s.replace(r"\left", "").replace(r"\right", "").replace(r"\,", " ").replace(r"\quad", " ").replace("\\ ", " ")
    for cmd, value in {
        "\\gamma": "γ", "\\rho": "ρ", "\\mu": "µ", "\\Delta": "Δ",
        "\\ell": "ℓ", "\\ll": "≪", "\\gg": "≫", "\\approx": "≈",
        "\\times": "×", "\\cdot": "·", "\\pm": "±", "\\infty": "∞",
        "\\to": "→", "\\le": "≤", "\\ge": "≥", "\\neq": "≠",
        "\\alpha": "α", "\\beta": "β", "\\lambda": "λ", "\\omega": "ω",
        "\\varphi": "φ", "\\phi": "φ", "\\theta": "θ",
    }.items():
        s = s.replace(cmd, value)
    s = re.sub(r"([A-Za-z])pp,([A-Za-z]{1,3})(?![A-Za-z])",
               lambda m: hold(f"${m.group(1)}_{{pp,{m.group(2)}}}$"), s)
    for cmd in ("\\pi", "\\tau", "\\delta", "\\Omega", "\\eta", "\\sigma",
                "\\Sigma", "\\omega", "\\lambda", "\\varphi"):
        s = s.replace(cmd, hold(f"${cmd}$"))
    s = re.sub(r"([A-Za-z])_\{([^{}]+)\}",
               lambda m: hold(f"${m.group(1)}_{{{m.group(2)}}}$"), s)
    s = re.sub(r"([A-Za-z]+)\^\{([^{}]+)\}",
               lambda m: hold(f"${m.group(1)}^{{{m.group(2)}}}$"), s)
    s = re.sub(r"([A-Za-z])_([A-Za-z0-9]+)\^([A-Za-z0-9γρµ+\-]+)",
               lambda m: hold(f"${m.group(1)}_{{{m.group(2)}}}^{{{m.group(3)}}}$"), s)
    s = re.sub(r"([A-Za-z]+)\^([A-Za-z0-9γρµ+\-]+)",
               lambda m: hold(f"${m.group(1)}^{{{m.group(2)}}}$"), s)
    replacements = {
        "P V^γ": r"$PV^{\gamma}$",
        "C_p/C_v": r"$C_p/C_v$",
        "∆fus h": r"$\Delta_{\mathrm{fus}}h$",
        "Δfus h": r"$\Delta_{\mathrm{fus}}h$",
        "Δ_fus h": r"$\Delta_{\mathrm{fus}}h$",
        "∆_fus h": r"$\Delta_{\mathrm{fus}}h$",
        "(1 - x)^(-γ)": r"$(1-x)^{-\gamma}$",
        "(1 − x)^(−γ)": r"$(1-x)^{-\gamma}$",
        "γ": r"$\gamma$",
        "ρ": r"$\rho$",
        "θ": r"$\theta$",
        "ω": r"$\omega$",
        "φ": r"$\varphi$",
        "µ": r"$\mu$",
        "π": r"$\pi$",
        "τ": r"$\tau$",
        "δ": r"$\delta$",
        "η": r"$\eta$",
        "σ": r"$\sigma$",
        "Σ": r"$\Sigma$",
        "λ": r"$\lambda$",
        "Ω": r"$\Omega$",
        "≈": r"$\approx$",
        "≪": r"$\ll$",
        "≫": r"$\gg$",
        "∆": r"$\Delta$",
        "Δ": r"$\Delta$",
        "ϕ": r"$\varphi$",
        # lmroman 没有 U+2113；\ell 先被换成 ℓ，这里必须再送回数学域。
        "ℓ": r"$\ell$",
    }
    greek = {"γ": r"\gamma", "ρ": r"\rho", "µ": r"\mu", "Δ": r"\Delta"}
    s = re.sub(r"([γρµΔ])_([A-Za-z0-9]+)",
               lambda m: hold(f"${greek[m.group(1)]}_{{{m.group(2)}}}$"), s)
    for old, new in replacements.items():
        s = s.replace(old, hold(new))
    s = re.sub(
        r"(?<![A-Za-z])([A-Za-z])_([A-Za-z0-9ℓ]+)",
        lambda m: hold(f"${m.group(1)}_{{\\ell}}$" if m.group(2) == "ℓ"
                       else f"${m.group(1)}_{m.group(2)}$"),
        s,
    )
    s = re.sub(r"(?<![A-Za-z\\])([A-Za-z])0(?![0-9A-Za-z])",
               lambda m: hold(f"${m.group(1)}_0$"), s)
    # Bare "x^2" left over from prose: typeset the exponent instead of printing
    # "\textasciicircum{}".
    s = re.sub(r"\^\{?(-?[0-9]+|[A-Za-z])\}?",
               lambda m: hold(f"$^{{{m.group(1)}}}$"), s)
    # Whatever still carries a backslash is a command this course does not use
    # (e.g. \cos); box that formula so it is typeset instead of printed.
    s = _wrap_leftover_math(s)
    s = _resolve_in_math(s, tokens)
    s = re.sub(r"\$[^$]*\$", lambda m: hold(m.group(0)), s)
    s = esc(s)
    # A late rule can capture an earlier placeholder inside its own value, so
    # resolve repeatedly instead of walking the token list once.
    for _ in range(6):
        if "@@" not in s:
            break
        s = re.sub(r"@@(\d+)@@", lambda m: tokens[int(m.group(1))], s)
    # Two adjacent math spans ("$X$$Y$") are read as display math by XeTeX;
    # keep them in one span with a thin space instead.
    s = s.replace("$$", "\\,")
    s = _CJK_CLOSE_OPEN_RE.sub(r"\\mbox{\1\2}", s)
    for i, snip in enumerate(inline_snips):
        s = s.replace(f"@@INL{i}@@", snip)
    return s


_INLINE: dict[str, str] = {}
_INLINE_MARK_RE = re.compile(r"⟦M(\d+)⟧")


def _inline_tex(path: str) -> str:
    p = str(path).replace("\\", "/")
    return (r"\raisebox{-.28em}{\includegraphics[height=1.22em]{\detokenize{"
            + p + "}}}")


def _hold_inline(s: str) -> tuple[str, list[str]]:
    """Swap ⟦Mn⟧ markers for tokens that survive escaping."""
    snips: list[str] = []

    def _rep(m: re.Match) -> str:
        path = _INLINE.get(m.group(0))
        if not path:
            return ""
        snips.append(_inline_tex(path))
        return f"@@INL{len(snips) - 1}@@"

    return _INLINE_MARK_RE.sub(_rep, s), snips

def _figure(path: str, width: str = ".55\\linewidth", caption: str = "",
            height: str = ".32\\textheight") -> str:
    p = str(Path(path).resolve()).replace("\\", "/")
    body = (
        "\\begin{center}\\includegraphics[width=" + width
        + ",height=" + height + ",keepaspectratio]{\\detokenize{" + p + "}}"
    )
    if caption:
        body += ("\\par\\vspace{.15em}{\\footnotesize\\color{trans}"
                 + mathify(caption) + "}")
    return body + "\\end{center}"


def _item_figure(it: dict[str, Any]) -> str:
    path = it.get("figure") or ""
    if not path or not Path(path).exists():
        return ""
    width = it.get("figure_width") or ".70\\linewidth"
    # 图片一旦跨页会被拦腰截断，所以整块（图+题注）要求一次放下
    need = 12 if not it.get("figure_caption") else 14
    return ("\\Needspace{" + str(need) + "\\baselineskip}\\vspace{.15em}"
            + _figure(path, width, it.get("figure_caption") or "",
                      it.get("figure_height") or ".30\\textheight")
            + "\\vspace{.10em}")


def _table(rows: list[list[str]], widths: str) -> str:
    lines = [r"\begin{center}\fontsize{9.2}{11.5}\selectfont",
             r"\renewcommand{\arraystretch}{1.55}",
             r"\begin{tabular}{" + widths + "}",
             r"\hline"]
    for row in rows:
        lines.append(" & ".join(mathify(c) for c in row) + r" \\ \hline")
    lines.append(r"\end{tabular}\end{center}")
    return "\n".join(lines)


def _knowledge(items: list[Any]) -> str:
    lines = [r"\noindent{\color{accent}\bfseries 相关知识点：}"]
    lines.append(r"\begin{itemize}[leftmargin=1.8em,itemsep=.16em,topsep=.12em]")
    for item in items:
        if isinstance(item, dict):
            name = esc(item.get("name", ""))
            formula = item.get("formula", "")
            meaning = item.get("meaning", "")
            conditions = item.get("conditions", "")
            # One quantity per line: name, then formula, then what it means and
            # when it holds.  Gluing them with "；" made the point unreadable.
            body = [r"\item \textbf{" + name + r"}" if name else r"\item"]
            if formula:
                body.append(r"\par\noindent\hspace*{1.1em}$" + _math_tex(formula) + r"$")
            if meaning:
                body.append(r"\par\noindent\hspace*{1.1em}含义："
                            + mathify(meaning.rstrip("。；; ")))
            if conditions:
                body.append(r"\par\noindent\hspace*{1.1em}{\color{trans}使用条件："
                            + mathify(conditions.rstrip("。；; ")) + "}")
            lines.append("\n".join(body))
        else:
            lines.append(r"\item " + mathify(item))
    lines.append(r"\end{itemize}")
    return "\n".join(lines)


def _task(t: dict[str, Any]) -> str:
    label = esc(t.get("label", "Question"))
    lines = [r"\taskhead{" + label + "}"]
    prompt = t.get("prompt_fr") or ""
    if prompt:
        lines.append(r"{\bfseries 原题：}" + mathify(prompt) + r"\par")
    translation = t.get("translation_zh") or ""
    if translation:
        lines.append(r"\zh{" + zh_body(translation) + "}")

    knowledge = t.get("knowledge") or []
    if knowledge:
        lines.append(_knowledge(knowledge))

    approach = t.get("approach") or []
    if approach:
        lines.append(r"\noindent{\color{accent}\bfseries 解题思路：}")
        lines.append(r"\begin{enumerate}[leftmargin=1.8em,itemsep=.10em,topsep=.12em]")
        for step in approach:
            lines.append(r"\item " + mathify(step))
        lines.append(r"\end{enumerate}")

    solution = t.get("solution") or []
    if solution:
        lines.append(r"\noindent{\color{accent}\bfseries 法语解答：}")
        for block in solution:
            if isinstance(block, str):
                lines.append(r"\par " + mathify(block) + r"\par")
                continue
            if block.get("math"):
                lines.append(r"\[" + block["math"] + r"\]")
                continue
            fr = block.get("fr") or ""
            zh = block.get("zh") or ""
            if fr:
                lines.append(r"\par " + mathify(fr) + r"\par")
            if zh:
                lines.append(r"\zh{" + zh_body(zh) + "}")
    else:
        # Backward-compatible fallback for older JSON.
        steps = t.get("solution_steps") or []
        if steps:
            lines.append(r"\begin{enumerate}[leftmargin=1.8em,itemsep=.12em,topsep=.1em]")
            for step in steps:
                lines.append(r"\item " + mathify(step))
            lines.append(r"\end{enumerate}")
        if t.get("answer_zh"):
            lines.append(r"\noindent\textbf{结论：}" + mathify(t["answer_zh"]) + r"\par")
    return "{\\raggedright\n" + "\n".join(lines) + "\n}"


def _item_lines(it: dict[str, Any], width: int = 42) -> int:
    """Rough line count of a lab-answer box, used for page-break hints."""
    text = " ".join([
        str(it.get("answer_zh") or ""),
        "".join(str(x) for x in (it.get("record_zh") or [])),
        "".join(str(x) for x in (it.get("processing_zh") or [])),
        str(it.get("result_zh") or ""),
        str(it.get("conclusion_fr") or ""),
    ])
    return 2 + max(1, len(text) // width) + (2 if it.get("formula") else 0)


def _lab_item(it: dict[str, Any]) -> str:
    """Answer/record/calculation block inserted right after its question."""
    raw = str(it.get("label", "")).strip()
    num = re.match(r"^(\d+)[.、)]?$", raw)
    label = f"第 {num.group(1)} 题" if num else (raw or "题目")
    kind = it.get("kind_zh") or ""
    lines = [r"\labhead{" + esc(label) + r"}{" + esc(kind) + r"}"]
    answer = it.get("answer_zh") or ""
    if answer:
        lines.append(r"\noindent\textbf{作答：}" + mathify(_mono_fields(answer)) + r"\par")
    fig = _item_figure(it)
    if fig:
        lines.append(fig)
    record = it.get("record_zh") or []
    formula = it.get("formula") or ""
    steps = it.get("processing_zh") or []

    def _flat(text: str) -> str:
        return re.sub(r"[\s${}\\]|_|\^", "", str(text))

    if formula:
        # The relation is shown once, centred: drop a record bullet that just
        # restates it ("G=20log10(...)") instead of listing a quantity to read.
        left = formula.split("=")[0].strip()
        if left:
            record = [r for r in record
                      if not (left in str(r) and "=" in str(r) and "log" in _flat(r))]

    if record:
        if len(record) >= 3:
            lines.append(r"\noindent\textbf{记录：}")
            lines.append(r"\begin{itemize}[leftmargin=1.4em,itemsep=.02em,topsep=.04em,parsep=0pt]")
            for r in record:
                lines.append(r"\item " + mathify(r))
            lines.append(r"\end{itemize}")
        else:
            lines.append(r"\noindent\textbf{记录：}" + mathify("；".join(str(x) for x in record)) + r"\par")
    if formula:
        lines.append(r"\[" + _math_tex(formula) + r"\]")
    if steps:
        lines.append(r"\begin{enumerate}[leftmargin=1.6em,itemsep=.06em,topsep=.06em]")
        for step in steps:
            lines.append(r"\item " + _step_tex(step))
        lines.append(r"\end{enumerate}")
    result = it.get("result_zh") or ""
    if result:
        lines.append(r"\noindent\textbf{预期：}" + mathify(result) + r"\par")
    conclusion = it.get("conclusion_fr") or ""
    if conclusion:
        lines.append(r"\frline{" + mathify(conclusion) + r"}")
    conclusion_zh = it.get("conclusion_zh") or ""
    if conclusion_zh:
        lines.append(r"\zh{" + zh_body(conclusion_zh) + r"}")
    return "{\\raggedright\n" + "\n".join(lines) + "\n}"


def _protocol(p: dict[str, Any]) -> str:
    guide = p.get("guide") or {}
    name = str(p.get("name") or "").strip()
    head = (name + " · 实验解读") if name else "实验解读"
    lines = [r"\prothead{" + esc(head) + "}", r"\warmrule"]
    goal = str(guide.get("goal_zh") or p.get("goal_zh") or "").strip()
    if goal:
        lines.append(r"\noindent\textbf{实验目的：}" + mathify(goal) + r"\par")
    process = guide.get("process_zh") or p.get("process_zh") or []
    if process:
        lines.append(r"\vspace{.08em}\noindent\textbf{过程概览：}")
        for ln in _as_lines(process):
            lines.append(r"\noindent " + mathify(_mono_fields(ln)) + r"\par")
    steps = guide.get("steps_zh") or p.get("steps_zh") or []
    if steps:
        lines.append(r"\vspace{.15em}\noindent\textbf{操作步骤：}")
        lines.append(r"\begin{enumerate}[leftmargin=1.9em,itemsep=.16em,topsep=.12em,parsep=0pt]")
        for s in steps:
            lines.append(r"\item " + _step_tex(s))
        lines.append(r"\end{enumerate}")
    gfig = _item_figure({"figure": guide.get("figure") or p.get("figure"),
                         "figure_caption": guide.get("figure_caption") or p.get("figure_caption"),
                         "figure_width": guide.get("figure_width") or ".74\\linewidth",
                         "figure_height": guide.get("figure_height") or ".30\\textheight"})
    if gfig:
        lines.append(gfig)
    expected_fr = str(guide.get("expected_fr") or p.get("expected_fr") or "").strip()
    expected_zh = str(guide.get("expected_zh") or p.get("expected_zh") or "").strip()
    if expected_fr or expected_zh:
        lines.append(r"\vspace{.10em}\noindent\textbf{预期结果：}")
        if expected_fr:
            lines.append(r"\frline{" + mathify(expected_fr) + r"}")
        if expected_zh:
            lines.append(r"\zh{" + zh_body(expected_zh) + r"}")
    data = p.get("data_zh") or ""
    if isinstance(data, list):
        data = "；".join(str(x) for x in data)
    has_item_records = any((it.get("record_zh") or []) for it in (p.get("items") or []))
    if data and not has_item_records:
        lines.append(r"\noindent\textbf{要记录：}" + mathify(data) + r"\par")
    cautions = p.get("cautions_zh") or []
    if cautions:
        lines.append(r"\vspace{.10em}\noindent\textbf{注意：}")
        lines.append(r"\begin{itemize}[leftmargin=1.8em,itemsep=.06em,topsep=.06em,parsep=0pt]")
        for c in cautions:
            lines.append(r"\item " + mathify(c))
        lines.append(r"\end{itemize}")
    return "{\\raggedright\n" + "\n".join(lines) + "\n}"

    processing = p.get("processing") or {}
    if processing:
        lines.append(r"\noindent\textbf{数据处理：}")
        formula = processing.get("formula") or ""
        if formula:
            lines.append(r"\[" + _math_tex(formula) + r"\]")
        proc_steps = processing.get("steps") or []
        if proc_steps:
            lines.append(r"\begin{enumerate}[leftmargin=1.8em,itemsep=.08em,topsep=.1em]")
            for step in proc_steps:
                lines.append(r"\item " + mathify(step))
            lines.append(r"\end{enumerate}")
        sample = processing.get("sample") or ""
        if isinstance(sample, list):
            sample = "；".join(str(x) for x in sample)
        if sample:
            lines.append(r"\noindent\textbf{示例计算：}" + mathify(sample) + r"\par")
        if processing.get("result"):
            lines.append(r"\noindent\textbf{结果：}" + mathify(processing["result"]) + r"\par")
        if processing.get("conclusion"):
            lines.append(r"\noindent\textbf{结论：}" + mathify(processing["conclusion"]) + r"\par")
    return "\n".join(lines)


_DEFAULT_HEAD_SIZE = {"h1": 17.22, "h2": 14.35, "h3": 11.96}
_HEAD_NEED = {"h1": 5, "h2": 5, "h3": 4}
_HEAD_GAP = {"h1": "1.1em", "h2": ".75em", "h3": ".55em"}


def _pt(value: float) -> str:
    """12.0 -> "12", 11.96 -> "11.96"（\\fontsize 只接受数字）。"""
    text = "%.2f" % float(value)
    return text.rstrip("0").rstrip(".") if "." in text else text


def _heading_tex(b: dict[str, Any]) -> str:
    """标题字号直接取源 PDF 的实测值，层级就跟讲义一致（不套统一刻度）。"""
    kind = b["kind"]
    size = float(b.get("size") or 0) or _DEFAULT_HEAD_SIZE[kind]
    body = (
        r"\par\Needspace{%d\baselineskip}\vspace{%s}"
        r"{\fontsize{%s}{%s}\selectfont\bfseries %s}\par\vspace{.22em}"
    ) % (_HEAD_NEED[kind], _HEAD_GAP[kind], _pt(size), _pt(size * 1.16),
         mathify(b.get("fr", "")))
    return body + _zh_tex(b.get("zh"))


_TP_PREFIX_RE = __import__("re").compile(
    r"^\s*(?:TP|T\.P\.)\s*[_\-\s]?\s*(?:\d{1,2}|PHY\d{4}P)?\s*(?:PHY\d{4}P)?\s*[.:：\-–—]?\s*",
    __import__("re").I,
)
_CODE_PREFIX_RE = __import__("re").compile(r"^\s*PHY\d{4}P\s*[.:：\-–—]?\s*", __import__("re").I)


def _strip_tp_prefix(text: str) -> str:
    """大标题上方已经写出“课号 · TP n”，正文标题里不要再重复一遍。"""
    s = str(text or "")
    stripped = _TP_PREFIX_RE.sub("", s, count=1)
    if len(stripped.strip()) >= 8:
        s = stripped
    stripped = _CODE_PREFIX_RE.sub("", s, count=1)
    return stripped if len(stripped.strip()) >= 4 else s


def _block(b: dict[str, Any]) -> str:
    kind = b["kind"]
    if kind == "title":
        fr = esc(_strip_tp_prefix(b.get("fr", "")))
        title = esc(b.get("title", ""))
        meta = esc(b.get("meta", ""))
        size = float(b.get("size") or 0) or 24.79
        lines = [r"\begin{center}"]
        if meta:
            lines.append(r"\titlemeta{" + meta + r"}")
        if fr:
            lines.append(
                r"{\fontsize{%s}{%s}\selectfont\bfseries %s}"
                % (_pt(size), _pt(size * 1.13), fr))
        if title:
            lines.append(
                r"{\color{trans}\fontsize{12.5}{15.5}\selectfont\bfseries " + title + r"}"
            )
        lines.append(r"\end{center}")
        zh = b.get("zh")
        if not zh:
            return "\n".join(lines)
        # 标题的中译跟在标题下方居中，不套正文的左缩进
        return "\n".join(lines) + (
            r"\par\vspace{.05em}\begin{center}{\color{trans}\zhfont "
            + zh_body("；".join(_strip_tp_prefix(x) for x in _as_lines(zh)))
            + r"}\end{center}"
        )
    if kind in {"h1", "h2", "h3"}:
        return _heading_tex(b)
    if kind == "list":
        items = [ln.strip() for ln in str(b.get("fr", "")).split("\n") if ln.strip()]
        items = [re.sub(r"^[\s•▷►·]+", "", it) for it in items]
        # 讲义常用 “—”/“–” 当前导符（SFRM 字体里就是破折号），渲染时已在
        # \item 里画了圆点，这里把源前导符一并去掉，避免 “•  —…” 双重记号。
        items = [re.sub(r"^[—–]\s*", "", it) for it in items]
        zh_lines = _as_lines(b.get("zh"))
        if items and len(zh_lines) == len(items):
            body = "\n".join(
                r"\srcpair{" + mathify(it) + "}{" + zh_body(z) + "}"
                for it, z in zip(items, zh_lines)
            )
            return r"\srclist{" + body + "}"
        body = "\n".join(r"\item " + mathify(it) for it in items)
        out = r"\srclist{" + body + "}"
        if zh_lines:
            out += r"\zh{" + zh_body("".join(zh_lines)) + "}"
        return out
    if kind == "q":
        zh = "；".join(_as_lines(b.get("zh")))
        # 原题号已随法语原文排过，译文里再出现一次会重复标号
        zh = re.sub(r"^\s*(?:\d+|[IVX]+)\s*[.、)：:]\s*", "", zh)
        return r"\qitem{" + mathify(b.get("fr", "")) + "}{" + zh_body(zh) + "}"
    if kind == "formula":
        return r"\[" + _math_tex(b.get("tex", "")) + r"\]"
    if kind == "figure":
        return _figure(b["path"], b.get("width", ".55\\linewidth"))
    if kind == "table_image":
        p = str(Path(b["path"]).resolve()).replace("\\", "/")
        return (
            "\\begin{center}\\includegraphics[width=" + b.get("width", ".78\\linewidth")
            + ",keepaspectratio]{\\detokenize{" + p + "}}\\end{center}"
        )
    if kind == "table":
        return _table(b["rows"], b["widths"])
    if kind == "p":
        return r"\par " + mathify(b.get("fr", "")) + r"\par" + _zh_tex(b.get("zh"))
    raise ValueError(f"unknown block kind: {kind}")


_HEADING_KINDS = {"h1", "h2", "h3"}


def _heading_need(idx: int, document: list[dict[str, Any]]) -> int:
    """Baselines a heading needs so it is never orphaned at a page bottom.

    A heading followed by its bullet list is measured together: a ``Protocole``
    heading with four bullets must not be left alone on the previous page.
    """
    b = document[idx]
    if b.get("kind") not in _HEADING_KINDS:
        return 0
    need = {"h1": 5, "h2": 5, "h3": 4}.get(b.get("kind"), 0)
    nxt = document[idx + 1] if idx + 1 < len(document) else None
    if nxt and nxt.get("kind") == "list":
        items = [x for x in str(nxt.get("fr", "")).splitlines() if x.strip()]
        need += max(1, min(len(items), 4))
    return need


def _trim_blank_tail(pdf_path: Path) -> int:
    """Drop trailing pages that hold nothing but the running head/foot."""
    import pymupdf

    doc = pymupdf.open(str(pdf_path))
    removed = 0
    while len(doc) > 1:
        page = doc[len(doc) - 1]
        body = []
        for line in page.get_text().splitlines():
            text = line.strip()
            if not text or text.isdigit():
                continue
            if text in ("Physique (2)", "Physique (1)", "SPEIT"):
                continue
            body.append(text)
        # A running head draws a rule, so drawings alone do not mean content.
        if body or page.get_images():
            break
        doc.delete_page(len(doc) - 1)
        removed += 1
    if removed:
        tmp = pdf_path.with_name(pdf_path.stem + ".trim.pdf")
        doc.save(str(tmp))
        doc.close()
        tmp.replace(pdf_path)
    else:
        doc.close()
    return removed


def render(document: list[dict[str, Any]], data: dict[str, Any], out_pdf: str | Path, tex_path: str | Path,
           header_left: str = "PHY2301P Thermodynamique",
           header_right: str = "SPEIT",
           footer_right: str = "Équipe physique-chimie",
           inline_math: dict[str, str] | None = None) -> dict[str, Any]:
    global _INLINE
    _INLINE = dict(inline_math or {})
    out_pdf = Path(out_pdf).resolve()
    tex_path = Path(tex_path).resolve()
    tex_path.parent.mkdir(parents=True, exist_ok=True)
    preamble = (PREAMBLE
                .replace("PHY2301P Thermodynamique", esc(header_left))
                .replace("SPEIT", esc(header_right))
                .replace("Équipe physique-chimie", esc(footer_right)))
    chunks = [preamble]
    for idx, b in enumerate(document):
        need = _heading_need(idx, document)
        if need:
            chunks.append(r"\Needspace{" + str(need) + r"\baselineskip}")
        items = b.get("after_items") or []
        chunks.append(_block(b))
        for it in items:
            # Keep a short answer box on one page; long ones may break.
            lines = _item_lines(it)
            if lines <= 13:
                chunks.append(r"\Needspace{" + f"{lines + 1}" + r"\baselineskip}")
            chunks.append(r"\begin{qbox}")
            chunks.append(_lab_item(it))
            chunks.append(r"\end{qbox}")
        if b.get("after_tasks"):
            chunks.append(r"\accentrule")
            chunks.append(r"\srch{课前任务解答}")
            for t in data.get("preclass", {}).get("tasks", []):
                chunks.append(r"\Needspace{8\baselineskip}")
                chunks.append(r"\begin{taskbox}")
                chunks.append(_task(t))
                chunks.append(r"\end{taskbox}")
        if b.get("after_protocol") is not None:
            protocols = data.get("protocols") or []
            idx = b["after_protocol"]
            if 0 <= idx < len(protocols):
                chunks.append(r"\Needspace{8\baselineskip}")
                chunks.append(r"\begin{protocolbox}")
                chunks.append(_protocol(protocols[idx]))
                chunks.append(r"\end{protocolbox}")
    chunks.append(r"\end{document}")
    tex_path.write_text("\n".join(chunks), encoding="utf-8")
    # A local Tectonic call, same pattern as td_render.
    cmd = [td_render.LATEX_CMD, "-X", "compile", str(tex_path), "--outdir", str(tex_path.parent)]
    env = dict(__import__("os").environ)
    env["TECTONIC_CACHE_DIR"] = str(td_render.TECTONIC_CACHE)
    td_render.TECTONIC_CACHE.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(cmd, cwd=str(tex_path.parent), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, env=env)
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "tectonic failed")[-4000:])
    built = tex_path.with_suffix(".pdf")
    if built.resolve() != out_pdf.resolve():
        out_pdf.parent.mkdir(parents=True, exist_ok=True)
        if out_pdf.exists():
            out_pdf.unlink()
        built.replace(out_pdf)
    _trim_blank_tail(out_pdf)
    import pymupdf

    with pymupdf.open(str(out_pdf)) as fin:
        pages = fin.page_count
    return {"pdf": str(out_pdf), "engine": "tectonic", "pages": pages}
