# -*- coding: utf-8 -*-
r"""TD card renderer: short Chinese lines + centered formulas, per-step solution.

2026-10-26 final corrections:
  - body ~10.5pt; Arial + Microsoft YaHei; Chinese body smaller.
  - 题干 one heading: French then Chinese.
  - 知识点 / 解题思路: short Chinese lines, formulas on their own centered lines.
  - 解答: French line -> Chinese line -> centered formula (not block-level).
  - No 速览, no keyword block, no separate answer section.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import paths
from td_figure_audit import require_figures

_BUNDLED_TECTONIC = [
    paths.RESOURCE_DIR / "tectonic" / "tectonic.exe",
    paths.RESOURCE_DIR / "tools" / "tectonic" / "tectonic.exe",
]
_BUNDLED = next((p for p in _BUNDLED_TECTONIC if p.exists()), None)
LATEX_CMD = os.environ.get("TD_RADAR_LATEX", str(_BUNDLED) if _BUNDLED else "xelatex")
LATEX_ENGINE = os.environ.get(
    "TD_RADAR_LATEX_ENGINE",
    "tectonic" if "tectonic" in Path(LATEX_CMD).name.lower() else "xelatex",
).lower()
_DEFAULT_MIKTEX = Path(r"C:\Users\admin\AppData\Local\Programs\MiKTeX\miktex\bin\x64")
LATEX_BIN_DIR = Path(os.environ.get(
    "TD_RADAR_LATEX_BIN",
    str(_DEFAULT_MIKTEX) if _DEFAULT_MIKTEX.exists() else "",
))
TECTONIC_CACHE = paths.DATA_DIR / "tectonic-cache"
TOKEN = re.compile(r"(\$[^$]+\$)")

PREAMBLE = r"""\documentclass[UTF8,a4paper,11pt,fontset=fandol]{ctexart}
\usepackage{amsmath,amssymb}
\usepackage{graphicx}
\usepackage{lmodern}
\setlength{\parindent}{0pt}
\setlength{\parskip}{.5em}
\setlength{\abovedisplayskip}{3pt}
\setlength{\belowdisplayskip}{3pt}
\setlength{\abovedisplayshortskip}{1.5pt}
\setlength{\belowdisplayshortskip}{1.5pt}
\linespread{1.36}
\raggedright
\setlength{\paperwidth}{210mm}\setlength{\paperheight}{297mm}
\setlength{\textwidth}{166mm}
\setlength{\oddsidemargin}{-3.4mm}\setlength{\evensidemargin}{-3.4mm}
\setlength{\headheight}{14pt}\setlength{\headsep}{12pt}\setlength{\footskip}{12mm}
\setlength{\topmargin}{-12.6mm}\setlength{\textheight}{243mm}
\pagestyle{plain}
\newcommand{\tdsection}[1]{\par\vspace{3mm}{\large\bfseries\sffamily #1}\par\vspace{1mm}}
\newcommand{\tdsub}[1]{\par\vspace{2.2mm}{\normalsize\bfseries\sffamily #1}\par\vspace{.8mm}}
\newcommand{\tdlabel}[1]{\textbf{#1}}
\newcommand{\tdformula}[1]{\[ \displaystyle #1 \]}
\makeatletter
\newlength{\glneedlen}
\newcommand{\glNeedspace}[1]{\par\begingroup\setlength{\glneedlen}{#1}\vskip\z@\@plus\glneedlen\penalty-100\vskip\z@\@plus-\glneedlen\vskip\glneedlen\penalty9999\vskip-\glneedlen\endgroup}
\makeatother
\begin{document}
"""


def esc(text: str) -> str:
    table = {
        "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "#": r"\#",
        "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
        "^": r"\textasciicircum{}",
        # French typography: ' must not become a smart quote / be dropped.
        "'": r"\textquotesingle{}",
        "\u2019": r"\textquotesingle{}",
    }
    # Circled digits (①②③…) do not exist in Tahoma; render them as plain
    # bracketed numbers instead of dropping the character.
    for i in range(1, 21):
        table[chr(0x245F + i)] = f"({i})"
    return "".join(table.get(ch, ch) for ch in str(text))


GREEK_NAMES = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "varepsilon",
    "ζ": "zeta", "η": "eta", "θ": "theta", "ι": "iota", "κ": "kappa",
    "λ": "lambda", "μ": "mu", "ν": "nu", "ξ": "xi", "π": "pi", "ρ": "rho",
    "σ": "sigma", "τ": "tau", "υ": "upsilon", "φ": "varphi", "χ": "chi",
    "ψ": "psi", "ω": "omega", "Γ": "Gamma", "Δ": "Delta", "Θ": "Theta",
    "Λ": "Lambda", "Ξ": "Xi", "Π": "Pi", "Σ": "Sigma", "Υ": "Upsilon",
    "Φ": "Phi", "Ψ": "Psi", "Ω": "Omega",
}


def _greek_math(text: str) -> tuple[str, list[str]]:
    """Lift bare `ρ_eau`, `πr2`, `θ^2` into math before escaping.

    The LLM often writes subscripts as plain text; `_` would be escaped to a
    literal underscore and the export silently loses the subscript structure.
    """
    saved: list[str] = []

    def keep(latex: str) -> str:
        saved.append(latex)
        return f"\x00{len(saved) - 1}\x00"

    def sub_script(match: re.Match) -> str:
        name = GREEK_NAMES[match.group(1)]
        token = match.group(2)
        body = f"\\mathrm{{{token}}}" if token.isalpha() and len(token) > 1 else token
        return keep("$\\" + name + "_{" + body + "}$")

    def sup_script(match: re.Match) -> str:
        name = GREEK_NAMES[match.group(1)]
        return keep("$\\" + name + "^{" + match.group(2) + "}$")

    def greek_letter_power(match: re.Match) -> str:
        name = GREEK_NAMES[match.group(1)]
        return keep("$\\" + name + " " + match.group(2) + "^{" + match.group(3) + "}$")

    greek = "".join(GREEK_NAMES)
    text = re.sub(rf"([{greek}])\s*_\s*\{{?([A-Za-z0-9]+)\}}?", sub_script, text)
    text = re.sub(rf"([{greek}])\s*\^\s*\{{?([0-9A-Za-z]+)\}}?", sup_script, text)
    text = re.sub(rf"([{greek}])\s*([A-Za-z])\s*\^?\s*([0-9])\b", greek_letter_power, text)
    return text, saved


def text_escape(text: str) -> str:
    text, saved = _greek_math(str(text))
    s = esc(text)
    for symbol, latex in {
        "∈": r"$\in$", "≤": r"$\le$", "≥": r"$\ge$",
        "≠": r"$\ne$", "→": r"$\to$", "∞": r"$\infty$",
        "≪": r"$\ll$", "≫": r"$\gg$",
        "⊂": r"$\subset$", "⊃": r"$\supset$", "⊕": r"$\oplus$",
        "∩": r"$\cap$", "∪": r"$\cup$", "∅": r"$\varnothing$",
        "⇒": r"$\Rightarrow$", "⇔": r"$\Leftrightarrow$",
        "∘": r"$\circ$", "⊙": r"$\odot$", "⊕": r"$\oplus$",
        "′": r"$^{\prime}$", "″": r"$^{\prime\prime}$",
        # Glyphs missing from Latin Modern text fonts: any bare Greek letter in
        # prose must go through math mode or it is silently dropped.
        "α": r"$\alpha$", "β": r"$\beta$", "γ": r"$\gamma$", "δ": r"$\delta$",
        "ε": r"$\varepsilon$", "ζ": r"$\zeta$", "η": r"$\eta$", "θ": r"$\theta$",
        "ι": r"$\iota$", "κ": r"$\kappa$", "λ": r"$\lambda$", "μ": r"$\mu$",
        "ν": r"$\nu$", "ξ": r"$\xi$", "π": r"$\pi$", "ρ": r"$\rho$",
        "σ": r"$\sigma$", "τ": r"$\tau$", "υ": r"$\upsilon$", "φ": r"$\varphi$",
        "χ": r"$\chi$", "ψ": r"$\psi$", "ω": r"$\omega$",
        "Γ": r"$\Gamma$", "Δ": r"$\Delta$", "Θ": r"$\Theta$", "Λ": r"$\Lambda$",
        "Ξ": r"$\Xi$", "Π": r"$\Pi$", "Σ": r"$\Sigma$", "Υ": r"$\Upsilon$",
        "Φ": r"$\Phi$", "Ψ": r"$\Psi$", "Ω": r"$\Omega$",
    }.items():
        s = s.replace(symbol, latex)
    if saved:
        s = re.sub(r"\x00(\d+)\x00", lambda m: saved[int(m.group(1))], s)
    return s


def _tidy_math(body: str) -> str:
    body = body.replace(r"\displaystyle", " ")
    body = re.sub(r"\s+", " ", body).strip()
    # A trailing full stop inside display math is punctuation, not a symbol.
    body = re.sub(r"\\?,?\s*\.\s*$", "", body).strip()
    return body


def _display_to_inline(text: str) -> str:
    r"""LaTeX display delimiters reach us from transcriptions and from the
    analyser.  The tokenizer below only knows $...$, so a leftover \[ ... \]
    used to be printed verbatim on the page.

    ``$$ ... $$`` was the same trap in a nastier form: the tokenizer paired the
    *second* opening dollar with the *first* closing one, shifted every later
    ``$`` by one, dumped the rest as prose and escaped the backslashes —
    producing ``\\textbackslash{}int`` and TeX's "Missing $ inserted" (TD13).
    Display math is folded to inline math before tokenizing.
    """
    text = re.sub(r"\$\$(.+?)\$\$",
                  lambda m: "$" + _tidy_math(m.group(1)) + "$", text, flags=re.S)
    text = re.sub(r"\\\[(.+?)\\\]",
                  lambda m: "$" + _tidy_math(m.group(1)) + "$", text, flags=re.S)
    text = re.sub(r"\\\((.+?)\\\)",
                  lambda m: "$" + _tidy_math(m.group(1)) + "$", text, flags=re.S)
    return text


def rich(text: str) -> str:
    text = _display_to_inline(str(text or ""))
    text = text.replace("\r", " ").replace("\n", " ")
    out: list[str] = []
    end = 0
    for match in TOKEN.finditer(text):
        out.append(text_escape(text[end:match.start()]))
        math = match.group(1).replace("\r", " ").replace("\n", " ")
        # Never let text-mode glyph commands into math mode.  A source
        # apostrophe may already have been escaped before tokenizing.
        math = math.replace(r"\textquotesingle{}", "'")
        # XeTeX/xeCJK may route an ASCII apostrophe in math through a text
        # glyph.  Turning it into an explicit prime keeps `$R'$` safe.
        math = re.sub(r"(?<=[A-Za-z])'", r"^{\\prime}", math)
        # P'' becomes P^{\prime}^{\prime}, which XeTeX rejects as a double
        # superscript; collapse the chain into one group.
        # An apostrophe right after a superscript group (`P^{\prime}'`) is a
        # second prime and also triggers "Double superscript".
        math = re.sub(r"(\^\{[^{}]*\})\s*'", lambda m: m.group(1) + r"^{\prime}", math)
        while r"^{\prime}^{\prime}" in math:
            math = math.replace(r"^{\prime}^{\prime}", r"^{\prime\prime}")
        # Three or more primes (a source `P'''`) survive the pass above as
        # `^{\prime\prime}'` — an apostrophe after a superscript group — which
        # XeTeX halts on with "Double superscript".  Fold every such trailing
        # apostrophe into the group, repeating until the chain is stable.
        _prev = None
        while _prev != math:
            _prev = math
            math = re.sub(r"\^\{([^{}]*\\prime[^{}]*)\}\s*'",
                          lambda m: "^{" + m.group(1) + r"\prime}", math)
        # `r^{\prime}^2` / `r'^2` is a double superscript and halts XeTeX.
        # Fold the exponent into the prime group: r^{\prime 2}.
        math = re.sub(
            r"\^\s*\{\s*\\prime\s*\}\s*\^\s*(\{[^{}]*\}|[A-Za-z0-9])",
            lambda m: "^{\\prime " + m.group(1).strip("{}") + "}", math)
        math = re.sub(
            r"\^\s*\{\s*\\prime\s*\}\s*([A-Za-z0-9])",
            lambda m: "^{\\prime " + m.group(1) + "}", math)
        out.append(math)
        end = match.end()
    out.append(text_escape(text[end:]))
    return "".join(out)


def zh(text: str) -> str:
    return rich(text)


def formula_tex(value: str) -> str:
    """Strip $/$$ wrappers; the LLM often returns display math already wrapped."""
    s = str(value or "").strip()
    if s.startswith("$$") and s.endswith("$$"):
        s = s[2:-2]
    elif s.startswith("$") and s.endswith("$"):
        s = s[1:-1]
    return s.strip()


def _idea_lines(steps: list) -> list[str]:
    """Prose-first rendering: only genuinely sequential work gets a number."""
    out: list[str] = []
    step_no = 0
    for block in steps or []:
        if not isinstance(block, dict):
            out.append(zh(block) + r"\par")
            continue
        kind = block.get("type") or "para"
        text = block.get("text", "")
        formula = block.get("formula", "")
        if kind == "step":
            step_no += 1
            out.append(r"\noindent\textbf{步骤 " + str(step_no) + r".} " + zh(text) + r"\par")
        elif kind == "check":
            out.append(r"\noindent\textbf{检查：}" + zh(text) + r"\par")
        else:
            out.append(zh(text) + r"\par")
        if formula:
            out.append(r"\tdformula{" + formula_tex(formula) + "}")
        out.append(r"\vspace{.5mm}")
    return out


def _solution_lines(steps: list) -> list[str]:
    out: list[str] = []
    total = len(steps)
    for idx, step in enumerate(steps, 1):
        last = idx == total
        blocks = step.get("blocks") or []
        if blocks:
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                kind = block.get("type", "text")
                if kind == "math":
                    tex = block.get("tex", "")
                    if tex:
                        out.append(r"\tdformula{" + formula_tex(tex) + "}")
                elif kind == "figure":
                    path = Path(block.get("path", ""))
                    if path.is_file():
                        out.append(r"\begin{center}")
                        fw = float(block.get("width", 0.94))
                        fh = float(block.get("height", 0.42))
                        out.append(
                            rf"\includegraphics[width={fw:.2f}\linewidth,height={fh:.2f}\textheight,"
                            r"keepaspectratio]{\detokenize{" + path.as_posix() + r"}}")
                        if block.get("caption"):
                            out.append(r"\\[.5mm]{\small\normalfont " + zh(block["caption"]) + r"}")
                        out.append(r"\end{center}")
                else:
                    fr = block.get("fr", "")
                    zh_text = block.get("zh", "")
                    if fr:
                        out.append(r"\noindent " + rich(fr) + r"\par")
                    if zh_text:
                        out.append(r"\hspace*{1em}" + zh(zh_text) + r"\par")
            if not last:
                out.append(r"\vspace{.6mm}")
            continue

        out.append(rich(step.get("fr", "")) + r"\par")
        out.append(r"\hspace*{1em}" + zh(step.get("zh", "")) + r"\par")
        if step.get("formula"):
            out.append(r"\tdformula{" + formula_tex(step["formula"]) + "}")
        if not last:
            out.append(r"\vspace{.8mm}")
    return out


def _statement_key(text: str) -> str:
    """Whitespace-insensitive key used to drop a statement printed twice."""
    s = str(text or "").replace("\\,", "").replace("\\;", "").replace("\\ ", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def _short_solution_label(label: str, idx: int) -> str:
    """Heading of one 法语解答 block: the question number, nothing else.

    The sentence itself is already printed in the 题目 block; reusing label_fr
    here printed every question a second time (Séries TD12, 2026-12-07).
    """
    raw = str(label or "").strip()
    m = re.match(r"^\s*(?:Question\s*)?(\d+)\s*[.)、]", raw)
    if m:
        return m.group(1) + "."
    m = re.match(r"^\s*\(([0-9a-zA-Z]+)\)", raw)
    if m:
        return "(" + m.group(1) + ")"
    if raw and len(raw) <= 6:
        return raw
    return f"{idx}."


def build_latex(data: dict) -> str:
    lines = [PREAMBLE]
    lines.append(r"\begin{center}")
    lines.append(r"{\large\bfseries\sffamily " + rich(data.get("course", "")) + " / " + rich(data.get("td", "")) + r"}\\[.8mm]")
    lines.append(r"{\normalsize\bfseries " + rich(data.get("title", "")) + r"}")
    lines.append(r"\end{center}")
    lines.append(r"\vspace{1mm}\hrule")

    # --- Short course intro only.  Per-topic cards used to be dumped here as a
    # single wall of text; knowledge now lives next to each exercise (same
    # layout as the physics TDs). -------------------------------------------
    if data.get("lecture_zh"):
        lines.append(r"\glNeedspace{6\baselineskip}")
        lines.append(r"\tdsection{本节内容}")
        lines.append(zh(data["lecture_zh"]) + r"\par")
        lines.append(r"\vspace{1.5mm}\hrule")

    for exercise in data.get("exercises", []):
        lines.append(r"\glNeedspace{8\baselineskip}")
        lines.append(r"\tdsection{" + rich(exercise.get("no", "")) + " / " + rich(exercise.get("theme_zh", "")) + "}")
        lines.append(r"\tdsub{题目}")
        items = exercise.get("statement_items") or []
        # The analyser sometimes fills BOTH statement_intro_fr and statement_fr
        # with the same sentence (every exercises-without-items case); printing
        # both put the question on the page twice (seen on Séries TD12).
        printed_statements: set[str] = set()
        statement_parts = [
            (exercise.get("statement_intro_fr", ""), exercise.get("statement_intro_zh", ""))
        ]
        if not items:
            statement_parts.append(
                (exercise.get("statement_fr", ""), exercise.get("statement_zh", ""))
            )
        for part_fr, part_zh in statement_parts:
            key = _statement_key(part_fr)
            if key and key in printed_statements:
                continue
            if key:
                printed_statements.add(key)
            if part_fr:
                lines.append(rich(part_fr) + r"\par")
            if part_zh:
                lines.append(r"\hspace*{1em}" + zh(part_zh) + r"\par")

        if items:
            lines.append(r"\begin{itemize}")
            lines.append(r"\setlength{\itemsep}{.9mm}\setlength{\parsep}{0pt}\setlength{\topsep}{.4mm}")
            for idx, item in enumerate(items, 1):
                label = (item.get("label_fr") or f"{idx}.").strip()
                match = re.match(r"^\s*([0-9]+[.)]|\([a-z0-9]+\)|[a-zA-Z][.)])", label)
                if match:
                    # Keep short qualifiers ("3. (suite)") so two halves of one
                    # source question don't both print as "3.".  Long labels are
                    # copies of the question and would duplicate the statement.
                    label = label if len(label) <= 16 else match.group(1)
                else:
                    label = f"{idx}."
                lines.append(r"\item[\textbf{" + esc(label) + r"}] " + rich(item.get("text_fr", "")) + r"\par")
                if item.get("text_zh"):
                    lines.append(r"\hspace*{.4em}" + zh(item["text_zh"]))
            lines.append(r"\end{itemize}")

        hints = exercise.get("reading_hints") or []
        if hints:
            lines.append(r"\vspace{.4mm}{\small\bfseries 读题提示}\par")
            for hint in hints:
                term = hint.get("term_fr", "")
                note = hint.get("note_zh", "")
                prefix = r"{\small\itshape " + rich(term) + r"}：" if term else ""
                lines.append(r"{\small " + prefix + zh(note) + r"}\par")
        elif exercise.get("statement_notes"):
            for note in exercise["statement_notes"]:
                lines.append(r"\hspace*{1em}· " + zh(note) + r"\par")

        seen_figures: set[str] = set()
        for fig in exercise.get("figures") or []:
            path = Path(fig.get("path", ""))
            key = str(path.resolve()) if path.exists() else str(path)
            if not path.is_file() or key in seen_figures:
                continue
            seen_figures.add(key)
            lines.append(r"\begin{center}")
            lines.append(
                r"\includegraphics[width=.88\linewidth,height=.36\textheight,"
                r"keepaspectratio]{\detokenize{" + path.as_posix() + r"}}")
            if fig.get("caption"):
                lines.append(r"\\[.5mm]{\small\normalfont " + zh(fig["caption"]) + r"}")
            lines.append(r"\end{center}")


        preview = str(exercise.get("preview_zh") or "").strip()
        if preview:
            lines.append(r"\glNeedspace{5\baselineskip}")
            lines.append(r"\tdsub{全题思路预告}")
            lines.append(zh(preview) + r"\par")
        strategy = str(exercise.get("strategy_zh") or "").strip()
        if strategy:
            lines.append(r"\tdlabel{整体路线：}" + zh(strategy) + r"\par")
        subquestions = exercise.get("subquestions") or []
        if subquestions:
            if any(sq.get("idea") for sq in subquestions):
                lines.append(r"\glNeedspace{10\baselineskip}")
                lines.append(r"\tdsub{解题思路}")
                for sq in subquestions:
                    if not sq.get("idea"):
                        continue
                    lines.append(r"\glNeedspace{7\baselineskip}")
                    lines.append(r"\noindent\textbf{" + rich(sq.get("label_zh") or sq.get("label", "")) + r"}\par")
                    lines.extend(_idea_lines(sq["idea"]))
            if any(sq.get("solution") for sq in subquestions):
                lines.append(r"\glNeedspace{8\baselineskip}")
                lines.append(r"\tdsub{法语解答}")
                for sq_idx, sq in enumerate(subquestions, 1):
                    if not sq.get("solution"):
                        continue
                    lines.append(r"\glNeedspace{3\baselineskip}")
                    label = _short_solution_label(
                        sq.get("label_fr") or sq.get("label", ""), sq_idx)
                    lines.append(r"\noindent\textbf{" + rich(label) + r"}\par")
                    lines.extend(_solution_lines(sq["solution"]))
        else:
            if exercise.get("idea"):
                lines.append(r"\glNeedspace{4\baselineskip}")
                lines.append(r"\tdsub{解题思路}")
                lines.extend(_idea_lines(exercise["idea"]))

            if exercise.get("solution"):
                lines.append(r"\glNeedspace{5\baselineskip}")
                lines.append(r"\tdsub{法语解答}")
                lines.extend(_solution_lines(exercise["solution"]))
        knowledge = exercise.get("knowledge") or []
        if knowledge:
            lines.append(r"\glNeedspace{4\baselineskip}")
            lines.append(r"\tdsub{复盘：这题的可迁移套路}")
            for idx, item in enumerate(knowledge, 1):
                title = item.get("term_zh") or item.get("title") or ""
                head = r"\hspace*{.5em}\textbf{（" + str(idx) + r"）" + rich(title) + "}"
                lines.append(head + r"\par")
                if item.get("why_zh"):
                    lines.append(r"\hspace*{1em}" + zh(item["why_zh"]) + r"\par")
                for paragraph in item.get("body") or []:
                    lines.append(r"\hspace*{1em}" + zh(paragraph) + r"\par")
                for formula in item.get("formulas") or []:
                    lines.append(r"\tdformula{" + formula_tex(formula) + "}")
                lines.append(r"\vspace{.6mm}")

    lines.append(r"\end{document}")
    return "\n".join(lines)


def _run(cmd: list[str], out_file: Path, cwd: Path, env: dict) -> int:
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with out_file.open("w", encoding="utf-8", errors="replace") as handle:
        proc = subprocess.run(cmd, cwd=str(cwd), env=env, stdout=handle,
                              stderr=subprocess.STDOUT)
    return proc.returncode


def compile_tex(tex: Path, pdf: Path) -> dict:
    tex, pdf = Path(tex), Path(pdf)
    build = tex.parent / "_build_sample"
    if build.exists():
        shutil.rmtree(build, ignore_errors=True)
    build.mkdir(parents=True, exist_ok=True)
    study = build / "study.tex"
    shutil.copyfile(tex, study)
    env = os.environ.copy()
    env["PATH"] = str(LATEX_BIN_DIR) + os.pathsep + env.get("PATH", "")
    if LATEX_ENGINE == "tectonic":
        TECTONIC_CACHE.mkdir(parents=True, exist_ok=True)
        env["TECTONIC_CACHE_DIR"] = str(TECTONIC_CACHE)
        code = _run([LATEX_CMD, "-k", "--keep-logs", "-o", ".", "study.tex"],
                    build / "tectonic.out", build, env)
        if code:
            tail = (build / "tectonic.out").read_text(encoding="utf-8", errors="replace")[-3000:]
            raise RuntimeError(f"tectonic failed ({code}):\n{tail}")
    else:
        for pass_no in (1, 2):
            code = _run([LATEX_CMD, "-interaction=nonstopmode", "-halt-on-error", "study.tex"],
                        build / f"p{pass_no}.out", build, env)
            if code:
                tail = (build / f"p{pass_no}.out").read_text(encoding="utf-8", errors="replace")[-3000:]
                raise RuntimeError(f"xelatex pass {pass_no} failed ({code}):\n{tail}")
    if not (build / "study.pdf").exists():
        raise RuntimeError(f"{LATEX_ENGINE} produced no study.pdf")
    pdf.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(build / "study.pdf", pdf)
    log = (build / "study.log").read_text(encoding="utf-8", errors="replace")
    # A literal newline inside text mode is reported by XeTeX as a missing
    # U+000A glyph; it is not a visible missing character, so keep the metric
    # meaningful while still counting real glyphs.
    missing = max(0, log.count("Missing character") - log.count("U+000A"))
    match = re.search(r"Output written on .*?\((\d+) pages?", log)
    pages = int(match.group(1)) if match else None
    return {"pdf": str(pdf), "pages": pages, "missing_chars": missing, "engine": LATEX_ENGINE}


def render_json(json_path: Path, pdf_path: Path, tex_path: Path | None = None) -> dict:
    data = json.loads(Path(json_path).read_text(encoding="utf-8"))
    require_figures(data)
    tex_path = Path(tex_path) if tex_path else Path(pdf_path).with_suffix(".tex")
    tex_path.write_text(build_latex(data), encoding="utf-8")
    return compile_tex(tex_path, Path(pdf_path))


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("json")
    parser.add_argument("pdf")
    parser.add_argument("--tex")
    args = parser.parse_args()
    print(json.dumps(render_json(Path(args.json), Path(args.pdf),
                                 Path(args.tex) if args.tex else None),
                     ensure_ascii=False, indent=2))
