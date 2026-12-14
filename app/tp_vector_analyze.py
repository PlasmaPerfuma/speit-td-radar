# -*- coding: utf-8 -*-
"""One LLM pass for the generic vector-text TP guide."""
from __future__ import annotations

import json
import re

import llm
import tp_instruments
from tp_document import TPDocument

PROMPT = r"""你是巴院卓越工程师学院（SPEIT）的实验课助教。下面是一份法语 TP 讲义的**按阅读顺序编号的块**。请只输出一个 JSON 对象，不要 Markdown，不要解释。

这份讲义会排版成“法语原文 + 紧接中文翻译”的连续标注版，另外在每道题后面就近插入中文作答提示。

请完成四件事：

一、逐块翻译
- 对每个有正文的块给中文翻译；标题、列表、题干都译。
- 忠实翻译，不概括、不重写；保留变量名、单位、公式符号和法语原文中的编号。
- **段落块**（`kind=p/h1/h2/q/title`）：整段译成**一段**中文，不要把一段话拆成一句一译。
- **列表块**（`kind=list`，含 2–8 个 `•` 条目）：译文写成**字符串数组**，一项对应一条原文条目，条数必须与原文条目数完全一致、顺序一致；每条是一句话，不要带 `•`、不要合并成一段、不要多写解释。原文用项目符号分成几条并列信息，中文就必须分成几条一一对应。
  - 例：原文 3 条 → `"p1_b3": ["了解示波器不同输入耦合的作用", "画出 CA 耦合滤波器的幅频 Bode 图", "搭出并测试一个模拟滤波器"]`。
- 原文的行数、换行、项目符号由排版负责，你只提供逐块/逐条的译文。
- 表格/图片不需要翻译（id 仍可留空）。公式块（`kind=math`）是原页面公式的截图，不必翻译，按第三节“公式转录”的要求给出 LaTeX 即可。

二、判断课前任务
- 只把“TP 前要完成/提交”的内容算作课前任务；实验课进行中才做的题不算。
- 如果有课前任务，`preclass.present=true`；把最后一道课前题所在的块 id 填到 `after_block`。
- 每个任务必须给出可直接交 Canvas 的完整内容：
  - prompt_fr：法语原题（完整抄录，不要只写定位短语）；
  - translation_zh：题干中译；
  - knowledge：知识点数组，每项含 name / formula / meaning / conditions；formula 用 LaTeX，不带 $；不要写废话；
  - approach：关键思路，只写非显然的转化/定理/易错点；
  - solution：CPGE 风格的法语解答块数组；每块可以是 {"fr":"...", "zh":"..."} 或 {"math":"LaTeX"}；法语要能直接交给老师，中文紧随其后。
- 没有课前任务时 `present=false`，tasks 为空数组。

三、公式转录（重要）
- 输入中 `kind=math` 的块是**原页面的公式截图**，不是让你翻译的文本。请结合上下文（同一段落的文字、涉及的物理量、前后公式）把它的内容**重写成 LaTeX**，填进 `math_latex`，键是块 id，值不带 `$`。
- 宁可用上下文补全、也不要把截图留在成品里：只要你能从上下文判断出这个公式在算什么，就写出 LaTeX。
- 只有完全无法判断（例如只是图上的一个刻度标注、或残缺到无法还原）时，才把该 id 的值写成空字符串，此时排版会退回截图。
- 输出里凡是公式（含正文中夹带的变量关系），一律用 LaTeX 记法：分式 `\frac{}{}`，希腊字母 `\gamma`、`\rho`、`\mu`，下标 `_{}`，函数 `\ln`、`\log_{10}`、`\exp`。
- `kind=formula` 的块是 PDF 里被拆开的公式碎片，同样整理成 LaTeX，填进 `formulas`。

四、按题号作答（本版重点）
- 每个 Protocole 下面把该方案里**每一道编号小题**单独列进 `items`，按出现顺序，不要合并、不要漏题。
- 每题填：
  - label：原题号，如 "3."；
  - after_block：这道题**题干所在块**的 id（答案会紧插在它后面，必须准确）；
  - kind：answer（只需一句判断/观察/定义）/ measure（要记录数据并计算）/ plot（要作图）/ compare（要与另一组结果比较）；
  - question_zh：题干中文要点（一句话，不必逐字）；
  - answer_zh：可直接抄到实验记录纸上的答案，1–3 句；answer 类必须有；
  - record_zh：实验中要记录的量（数组，可空）；
  - formula：该题用到的公式，LaTeX 不带 $（可空）；
  - processing_zh：计算步骤数组（measure/plot 才需要，最多 4 步）；
  - result_zh：预期结果或判断标准（可空）；
  - conclusion_fr：一句可直接交给老师的法语结论（可空）；
  - conclusion_zh：上面那句法语结论的中文对照（`conclusion_fr` 非空时必须填）。
  - figure_spec：**只有题目要求画电路图时**才填（画特性曲线/示波器截图不要填），结构固定：
    `{"kind":"chain","title":"法语图题","source":{"label":"GBF","value":"v_e(t)"},"series":[{"type":"R","label":"R","value":"1 kΩ"}],"shunt":[{"type":"C","label":"C","value":"1 µF"}],"probe":{"label":"CH1","value":"v_s(t)"}}`
    type 只能是 R/C/L；series 是沿上轨串联的元件，shunt 是下轨上的并联元件（最多一个）；不要写坐标、不要写 LaTeX 绘图命令，画图由排版程序完成。不确定元件值时留空字符串，不要编造教材以外的数值。
- 不要给每道题都硬套“数据处理”；只有 measure/plot 才需要处理步骤。
- 物理量下标一律用 LaTeX：`V_{pp,CA}`、`H_0`、`f_0`、`G=20\log_{10}H`，不要写 “Vpp,CA”、“H0”、“20log10 H”。
- 数值示例必须能核对，写成乘法或代换：“2×296 mV = 592 mV”，不要写 “2B=592 mV” 这种符号与数字混写。
- 每一处数学表达都用 LaTeX 写在 `$...$` 里：`$\gamma=\frac{c_p}{c_v}$`、`$P_i-P_0$`、`$\Delta_{\mathrm{fus}}h$`。**不要**写成 “gamma = cp/cv”“Pi−P0” 这类纯文本；正文、步骤、结论里夹带的变量关系同样处理。
- 记录物理量时必须写出它的物理意义：`record_zh` 每一条写成 “符号：是什么（单位）”，例如 `"$T_f$：混合后的平衡温度（°C）"`、`"$m_1$：冷水的质量（g）"`。宁可比题目要求多写一句解释，也不要只留一个符号。
- 每题 answer_zh 最多 3 句，先给“记什么/怎么判断”，不要复述仪器按键清单（按键写在方案解读的操作步骤里）。
- 实验操作必须写成真实按键/菜单，用讲义里出现的仪器（gfB、oscilloscope），字段名严格照下面的仪器面板表。写不出具体按键时宁可省略，不要编造型号。
- 若某题的答案是“由测量曲线读出”，明确写出“从图上读出”，不要给出具体数字。
- 数值示例必须标明“假设值”，不要伪造原始实验数据。

五、方案级解读（插在该方案介绍文字结束、题目开始之前的位置）
- 每个 Protocole 给一个 `guide`，固定四段顺序：目的 → 过程概览 → 操作步骤 → 预期结果。
- `guide.goal_zh`：这一方案要观察或验证什么，1–2 句。
- `guide.process_zh`：**约 100 字、3–4 句**，动手前让人看懂整个流程和要盯的现象——先做什么、再改什么、最后看什么。写成字符串数组，一句一行。不写按键清单（那是操作步骤的事），也不要重复目的。
- `guide.steps_zh`：3–8 条操作步骤，每条必须能照着在仪器面板上完成。**正文一律用中文**；只有仪器面板/屏幕上真实显示的字段名保留法语原文（`Amplitude`、`Fréquence`、`Échelle verticale`、`Couplage`、`Sonde`、`Base de temps`、`Déclenchement` 等），并且**必须用反引号包起来**——排版会把反引号里的词排成等宽字体；漏掉反引号就会和正文同字体，这是最容易犯的错。信号名、元件值、单位照旧（`$v_e(t)$`、1 kΩ、Vpp）。
- **一条步骤里如果含多组互不相干的信息（不同面板字段、波形定义、换算结果），必须拆成多行**：把该条写成**字符串数组**，一行只讲一件事；同一控件的原式与换算可以留在同一行。
  - 例：["AFG-2225 CH1：`Forme` → Sinusoïdale", "`Fréquence` → 5 kHz（取值建议）", "v₁(t)=A+B cos(ωt+φ)，A=8,700 V、B=296 mV", "`Décalage`=8,700 V、`Amplitude`=2×296 mV=592 mVpp"]
  - 反例（会被打回）：把所有字段用「；」挤在一行。
- **参数必须落到面板字段和具体数值**：不要写「频率为几千赫兹」「适当调节」「设置合适的幅值」这类模糊说法。
- 讲义没给具体值的参数，你选一个合理值，并在该步骤末尾标「（取值建议）」。
- 单位写清楚：`Amplitude` 用 Vpp、`Décalage` 用 V、`Fréquence` 用 kHz、`Phase` 用 °。
- 讲义用符号给出波形时，必须换算成面板值（换算规则见下方仪器面板表），并在步骤里体现换算，例如：
  「v₁(t)=A+B cos(ωt+φ)，A=8,700 V、B=296 mV → `Décalage`=8,700 V、`Amplitude`=2×296 mV=592 mVpp」。
- `guide.expected_fr`：做完应在屏幕上看到什么（波形形状、读数、数据趋势），1–3 句**法语**，可直接交给老师；`guide.expected_zh`：同一段的中文对照翻译。两者一一对应，不要只写一种。
- **位置由你判断，不要靠猜标题编号**：给每个方案填两个块 id——
  - `section_start`：这个方案真正开始的那一块（通常是 `Protocole n` 小标题块，也可能是它前面那句引入语）；
  - `first_question`：这个方案里**第一道编号小题**的块 id。
- 排版会把 `guide` 插在 `first_question` **前面那一块之后**，也就是方案介绍文字结束、题目开始之前。所以 `first_question` 必须准确：填错就会出现“解读跑到下一段”或“解读配错方案”。
- 一个方案只有一个 `first_question`；如果这一节里没有编号小题（纯操作说明），把 `first_question` 填成空字符串，`guide` 会接在 `section_start` 之后。
- 只写仪器上真的能做的操作步骤；讲义里的解释性文字由译文负责，不要重复。

严格执行：
- 所有块 id 必须来自输入；不要编造 id。
- 不知道的原文信息写“原文未给出”，不要臆造。
- 输出合法 JSON，字符串内不要出现未转义换行。
- 输出结构：
{
  "title_zh": "标题中文",
  "translations": {"p1_b4": "整段译文", "p1_b3": ["列表第 1 条译文", "列表第 2 条译文"]},
  "formulas": {"p2_b19": "\\frac{dV}{V}=\\frac{P_i-P_f}{P_i}"},
  "math_latex": {"p1_b1": "s_{\\mathrm{eff}}=\\sqrt{\\frac{1}{T}\\int_0^T s^2(t)\\,dt}", "p3_b31": ""},
  "preclass": {
    "present": true,
    "after_block": "p2_b24",
    "summary_zh": "一句话",
    "deadline_zh": "提交方式/截止；没有则写原文未给出",
    "tasks": [
      {
        "label": "Question 1",
        "prompt_fr": "完整法语题干",
        "translation_zh": "完整中译",
        "knowledge": [{"name":"", "formula":"", "meaning":"", "conditions":""}],
        "approach": ["..."],
        "solution": [{"fr":"...", "zh":"..."}, {"math":"..."}]
      }
    ]
  },
  "protocols": [
    {
      "name": "Protocole 1",
      "section_start": "p1_b13",
      "first_question": "p1_b17",
      "guide_after": "p1_b14",
      "guide": {
        "goal_zh": "",
        "process_zh": ["先按图接好电路并给运放供电。", "把信号源设成方波，接到输入端，用双通道同时看输入与输出。", "改频率和幅值，观察输出波形形状与峰峰值的变化。"],
        "steps_zh": [["AFG-2225 CH1：`Forme` → Sinusoïdale", "`Fréquence` → 5 kHz（取值建议）", "`Décalage`=8,700 V、`Amplitude`=2×296 mV=592 mVpp"], "把 CH1 输出接到示波器第 1 通道"],
        "expected_fr": "Sur CH1 on observe un créneau de 2,0 Vpp ; sur CH2 un triangle de 5 Vpp, inversé.",
        "expected_zh": "第 1 通道应看到 2,0 Vpp 的方波；第 2 通道应看到 5 Vpp 的三角波，且与输入反相。"
      },
      "data_zh": ["..."],
      "cautions_zh": ["..."],
      "items": [
        {
          "label": "1.",
          "after_block": "p1_b12",
          "kind": "answer",
          "question_zh": "",
          "answer_zh": "",
          "record_zh": [],
          "formula": "",
          "processing_zh": [],
          "result_zh": "",
          "conclusion_fr": "",
          "conclusion_zh": ""
        }
      ]
    }
  ]
}

输入：
课程：{course}
TP：{tp}

仪器面板（实验室仪器全部为法语界面，操作步骤必须使用下列字段名）：
{instruments}

{blocks}"""


KINDS = {"answer", "measure", "plot", "compare"}
KIND_ZH = {
    "answer": "直接作答",
    "measure": "记录与计算",
    "plot": "作图",
    "compare": "比较与结论",
}


def _clean_json(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    return text


def _str_list(value) -> list[str]:
    return [str(x).strip() for x in (value or []) if str(x).strip()]


def _has_cjk(text: str) -> bool:
    """True when the string carries at least one Chinese character."""
    return any(0x3400 <= ord(c) <= 0x9FFF or 0xF900 <= ord(c) <= 0xFAFF
               for c in str(text or ""))


def _clean_line(text: str) -> str:
    return re.sub(r"^[\s•▷►·]+", "", str(text).strip())


def _step_list(value) -> list:
    """Steps may be a string, or an array of lines for a multi-line step."""
    out: list = []
    for item in value or []:
        if isinstance(item, (list, tuple)):
            lines = [_clean_line(x) for x in item]
            lines = [x for x in lines if x]
            if lines:
                out.append(lines if len(lines) > 1 else lines[0])
            continue
        text = _clean_line(item)
        if not text:
            continue
        if "\n" in text:
            parts = [_clean_line(p) for p in text.split("\n")]
            parts = [p for p in parts if p]
            out.append(parts if len(parts) > 1 else (parts[0] if parts else text))
        else:
            out.append(text)
    return out


def _normalize(data: dict, document: TPDocument) -> dict:
    known = {b.id for b in document.blocks}
    order = {b.id: i for i, b in enumerate(document.blocks)}
    translations = {}
    raw_trans = data.get("translations") if isinstance(data, dict) else {}
    if isinstance(raw_trans, dict):
        for bid, value in raw_trans.items():
            if bid not in known:
                continue
            if isinstance(value, (list, tuple)):
                lines = [_clean_line(x) for x in value]
                lines = [x for x in lines if x]
                if lines:
                    translations[bid] = lines if len(lines) > 1 else lines[0]
                continue
            text = _clean_line(value or "")
            if text:
                translations[bid] = text
    data["translations"] = translations
    formulas = {}
    raw_formulas = data.get("formulas") if isinstance(data.get("formulas"), dict) else {}
    formula_ids = {b.id for b in document.blocks if b.kind == "formula"}
    for bid, value in raw_formulas.items():
        if bid in formula_ids and str(value or "").strip():
            formulas[bid] = str(value).strip().strip("$")
    data["formulas"] = formulas
    # 公式截图 → LaTeX 转录；空值表示保留截图兜底
    math_latex = {}
    math_ids = {b.id for b in document.blocks if b.kind == "math"}
    raw_math = data.get("math_latex") if isinstance(data.get("math_latex"), dict) else {}
    for bid, value in raw_math.items():
        if bid in math_ids:
            tex = str(value or "").strip().strip("$").strip()
            if tex:
                math_latex[bid] = tex
    data["math_latex"] = math_latex
    data["title_zh"] = str(data.get("title_zh") or document.tp)

    pre = data.get("preclass") if isinstance(data.get("preclass"), dict) else {}
    tasks = []
    for raw in pre.get("tasks") or []:
        if not isinstance(raw, dict):
            continue
        task = dict(raw)
        task["label"] = str(task.get("label") or "Question")
        task["prompt_fr"] = str(task.get("prompt_fr") or "")
        task["translation_zh"] = str(task.get("translation_zh") or "")
        knowledge = []
        for k in task.get("knowledge") or []:
            if isinstance(k, dict):
                knowledge.append({
                    "name": str(k.get("name") or ""),
                    "formula": str(k.get("formula") or ""),
                    "meaning": str(k.get("meaning") or ""),
                    "conditions": str(k.get("conditions") or ""),
                })
            elif str(k).strip():
                knowledge.append({"name": "", "formula": "", "meaning": str(k), "conditions": ""})
        task["knowledge"] = knowledge
        task["approach"] = _str_list(task.get("approach"))
        solution = []
        for s in task.get("solution") or []:
            if isinstance(s, dict):
                block = {}
                if str(s.get("fr") or "").strip():
                    block["fr"] = str(s["fr"]).strip()
                if str(s.get("zh") or "").strip():
                    block["zh"] = str(s["zh"]).strip()
                if str(s.get("math") or "").strip():
                    block["math"] = str(s["math"]).strip()
                if block:
                    solution.append(block)
            elif str(s).strip():
                solution.append({"fr": str(s).strip()})
        task["solution"] = solution
        tasks.append(task)
    pre["present"] = bool(pre.get("present", bool(tasks)))
    pre["after_block"] = str(pre.get("after_block") or "")
    pre["summary_zh"] = str(pre.get("summary_zh") or "")
    pre["deadline_zh"] = str(pre.get("deadline_zh") or "")
    pre["tasks"] = tasks
    data["preclass"] = pre

    protocols = []
    for raw in data.get("protocols") or []:
        if not isinstance(raw, dict):
            continue
        p = dict(raw)
        p["name"] = str(p.get("name") or "Protocole")
        guide_after = str(p.get("guide_after") or p.get("after_block") or "")
        if guide_after and guide_after not in known:
            guide_after = ""
        p["guide_after"] = guide_after
        for key in ("section_start", "first_question"):
            value = str(p.get(key) or "")
            p[key] = value if value in known else ""
        raw_guide = p.get("guide") if isinstance(p.get("guide"), dict) else {}
        # Accept the older flat fields so an old JSON still renders.  Older
        # documents put the French expected text in `expected_zh`; if it has no
        # Chinese in it, treat it as the French line and leave the translation
        # empty rather than printing French under a Chinese label.
        expected_zh = str(raw_guide.get("expected_zh") or p.get("expected_zh") or "").strip()
        expected_fr = str(raw_guide.get("expected_fr") or p.get("expected_fr") or "").strip()
        if not expected_fr and expected_zh and not _has_cjk(expected_zh):
            expected_fr, expected_zh = expected_zh, ""
        p["guide"] = {
            "goal_zh": str(raw_guide.get("goal_zh") or p.get("goal_zh") or "").strip(),
            "process_zh": _step_list(raw_guide.get("process_zh") or p.get("process_zh")),
            "steps_zh": _step_list(raw_guide.get("steps_zh") or p.get("steps_zh")),
            "expected_fr": expected_fr,
            "expected_zh": expected_zh,
        }
        p["data_zh"] = _str_list(p.get("data_zh"))
        p["cautions_zh"] = _str_list(p.get("cautions_zh"))
        items = []
        for it in p.get("items") or []:
            if not isinstance(it, dict):
                continue
            kind = str(it.get("kind") or "answer").strip().lower()
            if kind not in KINDS:
                kind = "answer"
            anchor = str(it.get("after_block") or "")
            if anchor and anchor not in known:
                anchor = ""
            item = {
                "label": str(it.get("label") or "").strip(),
                "after_block": anchor,
                "kind": kind,
                "kind_zh": KIND_ZH[kind],
                "question_zh": str(it.get("question_zh") or "").strip(),
                "answer_zh": str(it.get("answer_zh") or "").strip(),
                "record_zh": _str_list(it.get("record_zh")),
                "formula": str(it.get("formula") or "").strip().strip("$"),
                "processing_zh": _step_list(it.get("processing_zh")),
                "result_zh": str(it.get("result_zh") or "").strip(),
                "conclusion_fr": str(it.get("conclusion_fr") or "").strip(),
                "conclusion_zh": str(it.get("conclusion_zh") or "").strip(),
                "figure_spec": it.get("figure_spec") if isinstance(it.get("figure_spec"), dict) else None,
            }
            if not item["label"]:
                item["label"] = f"Q{len(items) + 1}"
            items.append(item)
        # Keep the handout order so a mis-ordered model answer does not
        # scramble the flow.
        items.sort(key=lambda x: order.get(x["after_block"], 10 ** 6))
        p["items"] = items
        protocols.append(p)
    data["protocols"] = protocols

    _attach_instruments(data, document)
    return data


def _section_text(document: TPDocument, heading: str,
                  fallback_start: int) -> str:
    """Text of the section that owns ``heading`` (or a fallback window)."""
    blocks = document.blocks
    start = None
    for i, b in enumerate(blocks):
        if b.id == heading:
            start = i
            break
    if start is None:
        start = fallback_start
    end = len(blocks)
    for j in range(start + 1, len(blocks)):
        if blocks[j].kind in {"h1", "h2"} and re.search(
                r"\bprotocole\b|\bétude\b|\bexperience\b", blocks[j].text, re.I):
            end = j
            break
    return "\n".join(b.text for b in blocks[start:end] if b.text.strip())


def _attach_instruments(data: dict, document: TPDocument) -> None:
    """Merge instrument-specific cautions into each protocol.

    The old version rendered a separate "instrument settings" block; that turned
    out to be vague and unfocused, so the concrete operations now live in
    ``guide.steps_zh`` and only the cautions are attached here.
    """
    for p in data.get("protocols") or []:
        anchor = p.get("guide_after") or ""
        idx = next((i for i, b in enumerate(document.blocks) if b.id == anchor),
                   len(document.blocks) - 1)
        text = _section_text(document, anchor, max(0, idx - 12))
        cautions = list(p.get("cautions_zh") or [])
        # Only fill in the generic instrument warnings when the model wrote none;
        # otherwise they duplicate the protocol-specific ones.
        if not cautions:
            cautions = tp_instruments.cautions_for(text)
        p["cautions_zh"] = cautions


_SCOPE_TRANS = ("\n\n【本次输出范围】只输出 translations、formulas 与 math_latex 三个键；"
                "math_latex 把每个数学截图块转录成 LaTeX；"
                "不要输出 title_zh、preclass、protocols。")
_SCOPE_TEACH = ("\n\n【本次输出范围】只输出 title_zh、preclass、protocols 三个键；"
                "translations、formulas 与 math_latex 必须完全省略。")


def _usage_add(a: dict | None, b: dict | None) -> dict:
    out = dict(a or {})
    for k, v in (b or {}).items():
        if isinstance(v, (int, float)) and isinstance(out.get(k), (int, float)):
            out[k] = out[k] + v
        else:
            out[k] = v
    return out


def _request(prompt: str, model: str | None, max_tokens: int):
    raw, usage = llm.chat(
        [
            {"role": "system", "content": "你是严谨的法语实验课助教，只输出合法 JSON。"},
            {"role": "user", "content": prompt},
        ],
        model=model,
        max_tokens=max_tokens,
        temperature=0.1,
        timeout=300,
        response_format={"type": "json_object"},
    )
    return json.loads(_clean_json(raw or "")), raw or "", usage or {}


def analyze(document: TPDocument, model: str | None = None,
            max_tokens: int | None = None) -> tuple[dict, str, dict]:
    rows = []
    for b in document.blocks:
        if b.kind in {"figure", "table", "math"}:
            rows.append(f"[{b.id}] kind={b.kind} (image)")
        elif b.text.strip():
            rows.append(f"[{b.id}] kind={b.kind}\n{b.text.strip()}")
    prompt = (PROMPT.replace("{course}", document.course)
              .replace("{tp}", document.tp)
              .replace("{instruments}", tp_instruments.cheatsheet())
              .replace("{blocks}", "\n\n".join(rows)))
    cap = max_tokens or 30000

    try:
        data, raw, usage = _request(prompt, model, cap)
        return _normalize(data, document), raw, usage
    except Exception as first:  # noqa: BLE001
        # 输出被截断时整份 JSON 不可解析：拆成“翻译”和“讲解”两次调用各自成文。
        merged: dict = {}
        raws: list[str] = []
        usage: dict = {}
        errors: list[str] = [f"single: {first}"]
        for scope, keys in ((_SCOPE_TRANS, ("translations", "formulas")),
                            (_SCOPE_TEACH, ("title_zh", "preclass", "protocols"))):
            try:
                part, raw, used = _request(prompt + scope, model, cap)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"split {scope.strip()[:12]}: {exc}")
                continue
            raws.append(raw)
            usage = _usage_add(usage, used)
            for k in keys:
                if k in part:
                    merged[k] = part[k]
        if not merged:
            raise RuntimeError("LLM returned invalid JSON (both single and split calls): "
                               + " | ".join(errors)) from first
        merged.setdefault("title_zh", "")
        merged.setdefault("preclass", {})
        merged.setdefault("protocols", [])
        merged.setdefault("translations", {})
        merged.setdefault("formulas", {})
        return _normalize(merged, document), "\n\n/* split */\n\n".join(raws), usage
