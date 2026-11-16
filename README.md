# TD Radar

**Turn Canvas TD PDFs into structured French/Chinese revision PDFs.**

[简体中文](README.zh-CN.md) | **English**

TD Radar watches Canvas courses, downloads newly published TD (travaux dirigés) files, extracts their text, checks the text layer, asks an LLM for a structured solution, and renders a compact LaTeX PDF.

> Personal project, built for the SPEIT / SJTU Canvas workflow. Not affiliated with SJTU, Canvas, or DeepSeek.
> The sample PDF in `docs/` is synthetic, not course material.

![sample page](docs/sample.png)

## What it does

- **Canvas polling** — list, poll and download TD files with a local state file.
- **Text quality gate** — catches broken PDF text layers before sending them to an LLM.
- **Structured LLM output** — French solution, Chinese translation, inline conditions, and centered key formulas.
- **LaTeX PDF rendering** — A4, Tahoma + SimHei, bold math, controlled page breaks.
- **Reusable pipeline** — `PDF -> extract -> gate -> LLM -> JSON -> PDF`.
- **Console CLI** — `tdradar doctor`, `tdradar canvas`, `tdradar generate`.
- **Packaged console build** — PyInstaller onedir executable.

## Demo

- Synthetic sample: [`docs/sample.pdf`](docs/sample.pdf)
- Preview: [`docs/sample.png`](docs/sample.png)

## Requirements

- Windows 10/11
- Python 3.12 (development)
- A LaTeX engine: Tectonic (bundled in the packaged exe; dev uses `tools/tectonic/tectonic.exe`); MiKTeX `xelatex` is the fallback
- A Canvas personal access token
- An OpenAI-compatible DeepSeek endpoint + key

## Setup

```powershell
git clone https://github.com/PlasmaPerfuma/speit-td-radar.git
cd speit-td-radar

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

copy data\llm_config.example.json data\llm_config.json
copy data\canvas_token.example.txt data\canvas_token.txt

# Optional: interactive first-run wizard (writes the two files for you)
python app\tdradar.py setup
```

Edit `data\llm_config.json`:

```json
{
  "base_url": "https://api.deepseek.com",
  "api_key": "sk-...",
  "model": "deepseek-flash",
  "max_tokens": 100000,
  "timeout": 180,
  "reasoning_effort": null
}
```

Put your Canvas token in `data\canvas_token.txt` (one line, no quotes).

Never commit `data\llm_config.json` or `data\canvas_token.txt`; both are in `.gitignore`.

## Usage

```powershell
# Check token / LLM config / LaTeX / state
python app\tdradar.py doctor

# List TD files found in the configured Canvas courses
python app\tdradar.py canvas list

# First run: mark current files as seen, do NOT bulk-download
python app\tdradar.py canvas poll --once --bootstrap

# Later: download only new/updated files
python app\tdradar.py canvas poll --once --download

# Auto download + generate the detail PDF for new sujets
python app\tdradar.py canvas poll --once --download --process

# Continuous polling (5 minutes)
python app\tdradar.py canvas poll --interval 300 --download

# Download one file by name
python app\tdradar.py canvas download --course 95175 --match TD7_e

# Manual end-to-end generation for a downloaded PDF
python app\tdradar.py generate --pdf inbox\canvas\algebre\TD7\Algèbre_TD7_e.pdf `
  --course "Algèbre I" --td TD7
```

Outputs go to `out\<course>_<td>\`:

- `llm_raw.json`
- `td_detail.json`
- `Algèbre_I_TD7_解答.pdf`（subject + TD + 解答）
- `validation.json`（本地 statement 校验结果）
- `meta.json`

Screenshots of the text statement are deliberately **not** inserted into the generated revision PDF. Genuine source diagrams, circuits and other explanatory figures are still extracted and inserted at the corresponding question. The local statement guard checks the generated statement against the source PDF's function vocabulary, and automatically retries once with column-aware source text if a formula looks invented. It never asks for manual verification.

### Broken PDF text layer fallback

Some PDFs use Type 3 fonts without a ToUnicode map; `pdftotext` then returns control characters and the quality gate refuses them. Put a human/OCR transcription at `data\manual\<course-slug>_<td>.txt` (for example `data\manual\séries_td7.txt`) and run `generate` again. The pipeline uses the transcription automatically when extraction fails. You can also bypass PDF extraction directly:

```powershell
python app\tdradar.py generate-text --text data\manual\séries_td7.txt `
  --course "Séries" --td TD7
```

The notification is marked `（文本回退）` so it is clear the source was transcribed rather than extracted.

## TP Radar

TP Radar is the lab-handout companion. It scans the Physique (1)/(2) Canvas
modules (so old TP1–TP4 releases are included), pairs `Énoncé_TPn.pdf` with
`Présentation(PPT)_TPn.pdf`, and keeps the **original PDF pages untouched**.
After each source page it inserts a Chinese annotation page, so figures,
section order and the teacher's layout stay intact.

The LLM reads the pre-class section in one call and returns:

- whether there is pre-class work (`【有课前任务】` / `【无课前任务】`);
- per-question theory translation/knowledge/solution, or a text-only software
  card for tools such as LTspice;
- per-page notes and protocol quick-reference cards.

```powershell
# Inspect everything Canvas exposes for TP
python app\tdradar.py tp-scan --download-only --no-notify

# Process new handouts (all courses, skips already-processed state)
python app\tdradar.py tp-scan

# One group only
python app\tdradar.py tp-scan --only TP4

# Daily 08:00 task (hidden VBS, no console/popup)
python app\tdradar.py tp-schedule show
python app\tdradar.py tp-schedule install
python app\tdradar.py tp-schedule status
```

TP notifications use a **separate** robot, `data\tp_notify.json`:

```json
{
  "enabled": true,
  "provider": "wecom",
  "send_file": true,
  "bot_name": "tp-radar",
  "wecom_webhook": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..."
}
```

Outputs: `out\tp\<course>\<tp>\<course>_<tp>_实验指南.pdf` and the matching
JSON. State is `data\tp_state.json`; logs are `logs\tp_scan.log`.

## Scheduling (Windows Task Scheduler)

Schedule rules live in `data\schedule.json`, not in code — change them every semester:

```powershell
python app\tdradar.py schedule show          # current effective config
python app\tdradar.py schedule set --time 08:00 --weekdays MON,WED,FRI --interval-minutes 5
python app\tdradar.py schedule install       # (re)register the task
python app\tdradar.py schedule status        # state / last run / next run
python app\tdradar.py schedule uninstall
```

Default: Monday+Tuesday from 11:30 every 5 minutes until 23:59, other days once
at 12:00. The task runs `canvas poll --once --download --process`.

## Notifications

After rendering, the PDF can be pushed to a phone. Configure `data\notify.json` (ignored by Git):

```json
{
  "enabled": true,
  "provider": "wecom",
  "send_file": true,
  "wecom_webhook": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..."
}
```

Test without regenerating anything:

```powershell
python app\tdradar.py notify test
```

The WeCom provider sends a text message and uploads the latest `*_解答.pdf` as a file message.

## Control panel

Windows shortcut: double-click `打开控制台.cmd` in the project root.

```powershell
python app\tdradar.py panel
# or: tdradar.exe panel
```

Opens a native pywebview window (no browser tabs); if pywebview is unavailable it falls back to a Chrome/Edge app window or the default browser at `http://127.0.0.1:8765/`:

- status: token/LLM/notify/schedule/last output
- edit Canvas token, DeepSeek settings, WeCom webhook
- schedule editor + reinstall
- Canvas file list
- poll log tail
- run now / send test notification

The UI is a single `panel/index.html`; adding a feature means adding a route in
`app/panel.py` and a tab in the HTML.

## Architecture

```text
Canvas API ──► app/canvas.py ──► data/canvas_state.json
                    │
                    ▼
              inbox/canvas/...
                    │
app/pipeline.py ──► extract.py ──► quality.py ──► analyze.py ──► td_render.py
                                                          │
                                                          ▼
                                                    out/.../Algèbre_I_TD7_解答.pdf
```

| Path | Role |
|---|---|
| `app/tdradar.py` | Console entrypoint: `doctor` / `canvas` / `generate` |
| `app/canvas.py` | Canvas discovery, polling, state, signed-URL download |
| `app/pipeline.py` | Reusable PDF -> quality gate -> LLM -> PDF |
| `app/extract.py` | `pdftotext` wrapper |
| `app/quality.py` | Broken text-layer metrics and gate |
| `app/analyze.py` | LLM prompt, JSON schema, normalization |
| `app/llm.py` | OpenAI-compatible client + local config |
| `app/td_render.py` | LaTeX renderer and compile wrapper |
| `app/paths.py` | Repo paths in dev; `%APPDATA%\TD Radar` when frozen |
| `app/tp_canvas.py` | TP module/file discovery, state, signed download |
| `app/tp_extract.py` | Page-numbered PDF/PPT transcript |
| `app/tp_analyze.py` | One-call pre-class detection + annotation JSON |
| `app/tp_render.py` | Original pages + interleaved Chinese annotation pages |
| `app/tp_pipeline.py` | TP download → extract → analyze → render → push |
| `app/tp_schedule.py` | Separate daily `TP Radar Daily` task |
| `packaging/` | PyInstaller build script and notes |

## Tests

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

Tests are offline and do not require a Canvas token or an API key.

## Privacy and security

- Canvas token and API key live only in local `data/` (ignored by Git).
- Downloaded course PDFs, corrigés, logs and generated PDFs are ignored by Git.
- Do not publish course materials; only the source code is licensed here.
- If a token/key was ever committed, rotate it immediately.
- Check Canvas/DeepSeek terms of service before using this with your account.
- Logs and generated files stay local.

## Current limitations

- Windows-first; paths and `xelatex` are Windows-oriented.
- Canvas course IDs are currently SJTU-specific (`app/canvas.py`).
- Tectonic is bundled in the exe; its first compile may download the bundle/cache.
- `--process` wires download to generation for **sujets**; corrigé auto-processing is not enabled.
- TP Radar scans **files/modules**, not announcements or assignments.
- TP annotation is text-based; it does not redraw diagrams or add web images.
- Full-TD generation has been validated on downloaded sujets; TP1–TP3 are still
  being processed on the first daily run.
- The packaged executable writes user data to the configured data directory;
  in this checkout the task deliberately uses the repo `data\` directory to
  avoid the known AppData write denial on this machine.

## Build

```powershell
# Put tectonic.exe at tools\tectonic\tectonic.exe first
.\packaging\build_exe.ps1
& "C:\Program Files\Inno Setup 7\ISCC.exe" packaging\tdradar.iss
```

Outputs:

- `dist\tdradar\tdradar.exe`
- `dist\TD-Radar-Setup.exe` (per-user, no admin/UAC)

## Roadmap

- [x] Wire `canvas poll --download` into `pipeline.process_pdf`
- [x] Bundle Tectonic / portable LaTeX
- [x] Inno Setup per-user installer, no UAC
- [x] Windows Task Scheduler / WeCom notifications
- [x] TP Radar: module scan, original-page annotations, daily 08:00 task
- [ ] TP control-panel tab and installer toggle for the daily task
- [ ] Generic Canvas base URL and course config
- [ ] OCR/VLM fallback for broken text layers
- [ ] Optional phone push / AI chat / workflow hooks

## License

MIT for the source code. Course PDFs, corrigés, and other teaching materials are **not** part of this project and must not be redistributed.
