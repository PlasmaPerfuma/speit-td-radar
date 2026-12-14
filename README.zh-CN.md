# TD Radar

**把 Canvas 上的 TD PDF 转成结构化的法/中双语详解 PDF。**

TD Radar 会轮询 Canvas 课程，下载新发布的 TD（travaux dirigés）文件，抽取文本并检查文本层质量，再让 LLM 生成结构化解答，最后用 LaTeX 渲染成紧凑的 PDF。

> 个人项目，面向 SPEIT / 上海交大 Canvas 的使用场景。与 SJTU、Canvas、DeepSeek 均无隶属关系。
> `docs/` 里的样张是合成的，不是课程材料。

[English](README.md) | **简体中文**

![样张](docs/sample.png)

## 功能

- **Canvas 轮询**：列出、轮询、下载 TD 文件，本地 state 去重。
- **文本质量门**：在送给 LLM 前识别坏掉的 PDF 文本层。
- **结构化 LLM 输出**：法语解答、中文翻译、行内条件、居中的关键公式。
- **LaTeX PDF**：A4、Tahoma + SimHei、加粗公式、受控分页。
- **可复用管线**：`PDF -> 抽取 -> 质量门 -> LLM -> JSON -> PDF`。
- **Console CLI**：`tdradar doctor`、`tdradar canvas`、`tdradar generate`。
- **可打包 console 程序**：PyInstaller onedir exe。

## 演示

- 合成样张：[`docs/sample.pdf`](docs/sample.pdf)
- 预览图：[`docs/sample.png`](docs/sample.png)

## 环境要求

- Windows 10/11
- Python 3.12（开发）
- LaTeX 引擎：Tectonic（打包 exe 内置；开发期用 `tools/tectonic/tectonic.exe`）；MiKTeX `xelatex` 作为回退
- Canvas personal access token
- OpenAI 兼容的 DeepSeek 接口 + key

## 配置

```powershell
git clone https://github.com/PlasmaPerfuma/speit-td-radar.git
cd speit-td-radar

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

copy data\llm_config.example.json data\llm_config.json
copy data\canvas_token.example.txt data\canvas_token.txt

# 可选：交互式首次配置（自动写上面两个文件）
python app\tdradar.py setup
```

编辑 `data\llm_config.json`：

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

Canvas token 放在 `data\canvas_token.txt`，一行，不要加引号。

不要把 `data\llm_config.json`、`data\canvas_token.txt` 提交到 Git；两者都在 `.gitignore` 里。

## 使用

```powershell
# 检查 token / LLM 配置 / LaTeX / state
python app\tdradar.py doctor

# 列出配置课程里的 TD 文件
python app\tdradar.py canvas list

# 第一次运行：把现有文件标记为 baseline，不批量下载
python app\tdradar.py canvas poll --once --bootstrap

# 之后：只下载新文件或更新过的文件
python app\tdradar.py canvas poll --once --download

# 自动下载 + 为新 sujet 生成详解 PDF
python app\tdradar.py canvas poll --once --download --process

# 持续轮询（5 分钟一次）
python app\tdradar.py canvas poll --interval 300 --download

# 按文件名下载单个文件
python app\tdradar.py canvas download --course 95175 --match TD7_e

# 手动跑完整管线：已下载 PDF -> 详解 PDF
python app\tdradar.py generate --pdf inbox\canvas\algebre\TD7\Algèbre_TD7_e.pdf `
  --course "Algèbre I" --td TD7
```

输出在 `out\<course>_<td>\`：

- `llm_raw.json`
- `td_detail.json`
- `Algèbre_I_TD7_解答.pdf`（学科 + TD + 解答）
- `validation.json`（本地题目校验结果）
- `meta.json`

生成稿**不插入原题的文字题干截图**；原题中的示意图、电路图等真正需要解释的图片仍会提取并插到对应题目。本地 statement guard 会把生成题干与原 PDF 的函数词表做确定性比对；若发现疑似编造的公式，自动用按栏抽取的原文重试一次，不进入人工校对。

## TP Radar（实验讲义）

TP Radar 扫描 Physique (1)/(2) 的 Canvas 模块（因此会包含旧 TP1–TP4），把 `Énoncé_TPn.pdf` 和 `Présentation(PPT)_TPn.pdf` 配对。**原始 PDF 页面完全保留**，在每页原文后插入中文注释页，因此图、章节顺序、老师排版都不变。

一次 LLM 调用同时判断：

- 有没有课前任务（`【有课前任务】` / `【无课前任务】`）；
- 理论题：翻译、知识点、解答；
- 软件操作（如 LTspice）：文字操作卡，不依赖网图或 PPT 图；
- 每页注释和 Protocole 速览卡。

```powershell
# 只检查/下载，不处理
python app\tdradar.py tp-scan --download-only --no-notify

# 处理新讲义（自动跳过已处理过的）
python app\tdradar.py tp-scan

# 只处理一组
python app\tdradar.py tp-scan --only TP4

# 每天 08:00 的隐藏任务
python app\tdradar.py tp-schedule show
python app\tdradar.py tp-schedule install
python app\tdradar.py tp-schedule status
```

TP 通知使用单独的 `data\tp_notify.json`（`bot_name: tp-radar`），不占用 TD 的机器人。输出在 `out\tp\<course>\<tp>\<course>_<tp>_实验指南.pdf`，状态在 `data\tp_state.json`。

## 计划任务（Windows Task Scheduler）

计划规则存在 `data\schedule.json`，不在代码里写死，下学期直接改配置：

```powershell
python app\tdradar.py schedule show          # 查看当前生效配置
python app\tdradar.py schedule set --time 08:00 --weekdays MON,WED,FRI --interval-minutes 5
python app\tdradar.py schedule install       # 重新注册任务
python app\tdradar.py schedule status        # 状态/上次运行/下次运行
python app\tdradar.py schedule uninstall
```

默认：周一、周二 11:30 起每 5 分钟到 23:59，其他日期 12:00 跑一次；执行
`canvas poll --once --download --process`。

`run_hidden.vbs` 会等 poll 结束（`Run ..., True`）；否则任务计划看到
`wscript.exe` 立刻退出，会在生成 PDF 期间再起一轮，造成重复推送。
`app/runlock.py` 是第二道保险：重复的 poll/scan 只会记录
`another poll is already running; skip`。

### 失败升级与健康检查

自动重试有上限。某份文件失败会先推一条“生成失败”，随后退避重试；达到
`MAX_AUTO_ATTEMPTS`（3 次）后进入 parked 状态并推一条 **“需要人工干预”**，
不再无限沉默重试。修好原因后用 `--force` 重跑，或上传新版本（会重置计数）。
升级推送以 🚨 横幅开头，并用 LLM 把报错转成一句人话；解释不了时就不写原因，
不会把堆栈直接发给你。

```powershell
python app\tdradar.py canvas health           # 上次成功轮询时间/是否陈旧
python app\tdradar.py canvas health --alert   # 超过 36 小时没成功则推送
```

每次轮询都会写 `data\heartbeat.json`。如果连续 36 小时没有一次成功运行
（exe 丢失、token 过期、任务被禁用、反复崩溃），下一次运行会推送告警，
每天最多一条。`logs\canvas_poll.log` 里也会出现 `POLLING: heartbeat=...`。

## 通知

渲染完成后可以把 PDF 推到手机。配置 `data\notify.json`（已被 Git 忽略）：

```json
{
  "enabled": true,
  "provider": "wecom",
  "send_file": true,
  "wecom_webhook": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..."
}
```

不重新生成、只测试通知：

```powershell
python app\tdradar.py notify test
```

企业微信 provider 会发一条文字，并把最新的 `*_解答.pdf` 作为文件消息上传。

## 控制台

Windows 下直接双击项目根目录的 `打开控制台.cmd`。

```powershell
python app\tdradar.py panel
# 或：tdradar.exe panel
```

打开 pywebview 原生窗口（无浏览器标签页）；pywebview 不可用时回退 Chrome/Edge app 窗口或默认浏览器 `http://127.0.0.1:8765/`：

- 状态：token / LLM / 通知 / 计划任务 / 最新 PDF
- 修改 Canvas token、DeepSeek、企业微信 webhook
- 计划任务编辑 + 重装
- Canvas 文件列表
- 轮询日志
- 立即运行 / 测试通知

UI 是单文件 `panel/index.html`；加功能 = 在 `app/panel.py` 加路由 + 在 HTML 加 tab。

## 架构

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

| 路径 | 作用 |
|---|---|
| `app/tdradar.py` | Console 入口：`doctor` / `canvas` / `generate` |
| `app/canvas.py` | Canvas 发现、轮询、state、签名 URL 下载 |
| `app/pipeline.py` | 可复用 PDF -> 质量门 -> LLM -> PDF |
| `app/extract.py` | `pdftotext` 封装 |
| `app/quality.py` | 坏文本层指标与质量门 |
| `app/analyze.py` | LLM prompt、JSON schema、normalize |
| `app/llm.py` | OpenAI 兼容客户端 + 本地配置 |
| `app/td_render.py` | LaTeX 渲染与编译封装 |
| `app/paths.py` | 开发期用 repo 路径；打包后用 `%APPDATA%\TD Radar` |
| `app/tp_canvas.py` | TP 模块/文件发现、state、签名下载 |
| `app/tp_extract.py` | 带页码的 PDF/PPT 文本 |
| `app/tp_analyze.py` | 一次调用完成课前任务判断与注释 JSON |
| `app/tp_render.py` | 原页保留 + 中文注释页插入 |
| `app/tp_pipeline.py` | TP 下载 → 提取 → 分析 → 渲染 → 推送 |
| `app/tp_schedule.py` | 独立的每日 `TP Radar Daily` 任务 |
| `packaging/` | PyInstaller 构建脚本与说明 |

## 测试

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

测试都是离线的，不需要 Canvas token 或 API key。

## 隐私与安全

- Canvas token、API key 只存在本地 `data/`，已被 Git 忽略。
- 课程 PDF、corrigé、日志、生成 PDF 都已被 Git 忽略。
- 不要发布课程材料；本仓库只授权源代码。
- 如果 token/key 曾经提交过，立刻 rotate。
- 使用前请自行确认 Canvas/DeepSeek 的服务条款。
- 日志和生成文件都留在本地。

## 当前限制

- Windows 优先；路径和 `xelatex` 是 Windows 风格。
- Canvas 课程 ID 目前硬编码为 SJTU 的（`app/canvas.py`）。
- Tectonic 已内置到 exe；第一次编译可能下载 bundle/cache。
- `--process` 已把下载和新 sujet 的生成接起来；corrigé 自动处理尚未开启。
- TP Radar 只扫 files/modules，不扫公告、作业截止时间。
- TP 注释是文字版，不重绘示意图，也不插入网图。
- 整份 TD 的端到端生成已验证下载的 sujet；TP1–TP3 会在第一次每日任务里处理。
- 打包版按配置写用户数据；本机因 AppData 写入被拒，计划任务显式使用 repo 的 `data\`。

## 构建

```powershell
# 先把 tectonic.exe 放到 tools\tectonic\tectonic.exe
.\packaging\build_exe.ps1
& "C:\Program Files\Inno Setup 7\ISCC.exe" packaging\tdradar.iss
```

输出：

- `dist\tdradar\tdradar.exe`
- `dist\TD-Radar-Setup.exe`（per-user，不弹 UAC）

## Roadmap

- [x] 把 `canvas poll --download` 接进 `pipeline.process_pdf`
- [x] 内置 Tectonic / 便携 LaTeX
- [x] Inno Setup per-user 安装包，不弹 UAC
- [x] Windows 计划任务 / 企业微信通知
- [x] TP Radar：模块扫描、原页注释、每日 08:00 任务
- [ ] 控制台 TP 页签 / 安装包里的 TP 每日任务开关
- [ ] 泛化 Canvas base URL 与课程配置
- [ ] 坏文本层的 OCR/VLM 回退
- [ ] 可选的手机推送 / AI 对话 / 工作流接口

## License

源代码 MIT。课程 PDF、corrigé 和其他教学材料**不属于**本项目，也不得随仓库分发。
