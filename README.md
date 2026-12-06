# QuArke · 夸克网盘学习助手

> 直接在夸克网盘里读学习资料，不下载视频、不保存 PDF，本地只留一份可检索的文字索引。

`Python 3.13+` · `MCP` · `SQLite FTS5` · `MIT License`

## 解决什么问题

考研、课程资料常常散落在夸克网盘：视频有文稿但没法跨课程搜索，PDF 要下载才能看，本地空间和隐私都不划算。QuArke 把「读取」和「检索」拆开：

- 原始视频、音频、PDF 始终留在云端；
- 本地只保存文字片段和出处（`data/kb.sqlite3`）；
- Claude Code 通过 MCP 调用工具，按需读取、入库、检索，回答时带出处。

## 特性

- **按需读取**：视频只读夸克导出的 `*_文稿.txt`；PDF 流式读入内存，临时文件用完即删。
- **带出处问答**：每条检索结果返回 `[夸克:来源 第 N 段]` 或 `[夸克:来源 p.42]`，可回到原文。
- **中文全文检索**：SQLite FTS5 + trigram 分词 + bm25 排序；查询不足 3 字时自动降级 `LIKE`。
- **扫描页 OCR**：PyMuPDF 抽不到文字时，用 RapidOCR 兜底，并标注「OCR 识别」。
- **隐私优先**：不保存视频、音频、PDF；登录态只在本机 `~/.config/goquark/config.json`。
- **可量化**：作者本地索引 44 份文稿、3,062 个片段、约 52 万字，用于日常跨课程检索。

## 架构

```mermaid
flowchart LR
  U[Claude Code] -- MCP stdio --> S[quark-kb MCP Server]
  S --> DB[(SQLite FTS5<br/>文本索引)]
  S -- 按需读取 --> Q[夸克网盘]
  Q --> T[*_文稿.txt]
  Q --> P[PDF]
  S -. 临时文件即用即删 .-> TMP[系统临时目录]
```

## 快速开始

### 1. 准备

- Windows 10/11（当前验证环境），Python 3.13+
- 夸克网盘账号
- `goquark`：非官方夸克网盘 CLI（AGPL），**不在本仓库内**，请自行获取后放到 `tools/goquark.exe`

### 2. 安装

```bash
git clone https://github.com/Unema975/quarke.git
cd quarke
python -m venv .venv
.venv\Scripts\activate
pip install -e .
```

### 3. 登录夸克

```bash
.\tools\goquark.exe login
```

用夸克 App 扫码；登录态保存在 `~/.config/goquark/config.json`。

### 4. 配置 MCP

```bash
copy .mcp.example.json .mcp.json
```

打开 `.mcp.json`，把 `C:\path\to\quarke` 替换成你的实际路径，然后重启 Claude Code，确认 `goquark` 和 `quark-kb` 两个 MCP 服务已加载。

> `.mcp.json` 含本机绝对路径，已在 `.gitignore` 中忽略；仓库里只保留 `.mcp.example.json`。

### 5. 开始使用

1. 在夸克播放器里对视频点「导出文稿」，云端会生成 `*_文稿.txt`；
2. 在 Claude Code 里直接说：

   - “把夸克里《第6讲 寻找原函数》的文稿入库”
   - “这节课讲了什么？原函数的经典形式有哪些？”
   - “对比第 6 讲和第 7 讲里关于积分中值定理的内容”
   - “读一下夸克里的 `/夸克网盘功能介绍.pdf` 第 1 页”
   - “搜索：逆向思维、经典形式”

## MCP 工具

| 工具 | 作用 |
|---|---|
| `quark_list_transcripts(keyword)` | 查找云端已导出的 `*_文稿.txt` |
| `quark_transcript(query)` | 按视频名/路径找到文稿，临时读取、入库、删除临时文件 |
| `pdf_read(quark_path, pages)` | 流式读取 PDF，按页抽取/OCR，入库 |
| `kb_search(query, k)` | 检索已入库的文字，返回出处 |
| `kb_read(source)` | 读取某个来源的全部已入库文字 |
| `kb_status()` | 查看已入库来源和索引大小 |

## 隐私与数据

- 本地只有 `data/kb.sqlite3`：文字片段、来源名、页码/段号。
- 不保存视频、音频、PDF、Whisper 模型。
- 下载的临时文件在 `finally` 中删除；原始资料始终在云端。
- 清空索引：关闭 Claude Code 后删除 `data/kb.sqlite3`，下次启动自动重建。

## 实现要点

- **MCP stdio 服务**：`quark_kb/mcp_server.py` 暴露 6 个工具，Claude Code 直接调用。
- **存储**：`docs` + `chunks` + `chunks_fts`（FTS5 external content），触发器同步索引；WAL 模式。
- **切块**：PDF 按页、文稿按段落，单块上限 1500 字，保留 `locator` 供引用。
- **检索**：`trigram` 分词 + `bm25()` 排序；查询短于 3 字时降级 `LIKE`。
- **PDF/OCR**：`PyMuPDF` 流式解析；文本少于 10 字符的页用 `RapidOCR` 识别。
- **夸克接口**：封装搜索、下载、文稿解析；处理编码、超时、下载稳定性与临时目录清理。

## 项目结构

```
tools/goquark.exe        # 夸克登录/浏览工具（第三方，非官方，AGPL，不随仓库分发）
quark_kb/quark_api.py    # 夸克会话、搜索、下载、文稿解析
quark_kb/pdf.py          # PDF 内存抽取 + OCR
quark_kb/store.py        # SQLite 文字索引
quark_kb/search.py       # 检索与出处格式化
quark_kb/mcp_server.py   # MCP 工具入口
data/kb.sqlite3          # 唯一的本地数据（文字索引，已 gitignore）
.mcp.example.json        # MCP 配置模板
```

## 限制

- 夸克导出的文稿**没有时间戳**，引用只能定位到「第 N 段」，不能跳到视频的 `12:34`。需要精确时间点时，只能改用本地 Whisper（本方案未启用）。
- 每个视频需要先在夸克界面手动点一次「导出文稿」。
- 夸克接口为非官方，客户端升级后可能失效；失效时先重新扫码登录，或回到手动导出文稿的方式。
- 扫描版 PDF 的 OCR 可能有错字，结果里会标注「OCR 识别」。
- 当前示例索引以视频文稿为主；PDF 阅读与 OCR 已实现，尚未在大量扫描件上验证。
- 目前只在 Windows 上验证；其他平台需要替换 `goquark` 可执行文件并调整 `.mcp.json` 路径。

## 免责声明

- 本项目与夸克官方无关联，使用的是非官方接口，仅供个人学习资料整理。
- 请遵守夸克的服务条款与版权要求，不要用本工具批量下载、传播受版权保护的内容。
- `goquark` 是独立的第三方 AGPL 项目，不在本仓库内，其使用受其自身许可证约束。

## License

本仓库代码采用 [MIT License](LICENSE)；第三方工具与学习资料不适用该许可证。