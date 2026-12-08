# AI4S 快报展示与监测平台

面向 AI for Science 动向监测的编辑与展示平台。Vue 3 前端和 FastAPI 后端覆盖资料导入、编辑审核、快报发布、PDF 导出、数据知识产权登记查询及 MCP 接入。

## 功能

| 模块 | 功能 |
| --- | --- |
| 快报展示 | 浏览已发布期次、栏目与条目，查看本期要目、动向概述、图片及多个来源链接，下载已生成的 PDF |
| 快报编辑 | 登录后管理期次、栏目、条目和附件，编辑概述与要目，审核并发布快报 |
| 资料导入 | 按日期窗口导入飞书多维表格，审核公众号文章候选并回写飞书，从 DOCX 或文本型 PDF 预览并导入条目、要目和概述 |
| 模型辅助 | 配置主备对话模型与向量模型，辅助分类、公众号文章筛选、概述生成和重复事件复核 |
| 去重 | 结合 URL、DOI、标题词法、实体和向量相似度筛选候选，由模型复核并支持人工调整和恢复 |
| 数据知识产权 | 按地区、日期、状态、行业和关键词检索登记记录，查看公开字段。后台可查看来源和采集状态 |

| MCP | 通过 HTTP 检索已发布快报和可见登记，领取和管理访问密钥，使用内联卡片与研究工作台 |

[架构与数据流](docs/architecture.md) · [API 说明](docs/api.md) · [OpenAPI 规范](docs/openapi.json) · [MySQL schema](docs/schema.mysql.sql)

## 本地运行

需要 Python 3.11、Node.js 22.12+ 和 npm。以下命令在仓库根目录运行，Windows 下也可使用 Python 虚拟环境的 `.venv\Scripts\python.exe`。

```bash
python -m venv .venv
# Linux / macOS：source .venv/bin/activate
# PowerShell：.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
npm --prefix mcp-app ci
npm --prefix mcp-app run build
```

用 `.env.example` 创建本地 `.env`，填入下列命令生成的值。密码由命令交互读取。需要后台登录时，设置管理员账号及密码哈希。

```bash
python -c "from secrets import token_urlsafe; print(token_urlsafe(48))"
python -c "from getpass import getpass; from backend.passwords import hash_password; print(hash_password(getpass('Admin password: ')))"
python -m examples.seed_demo
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8020
```

`examples.seed_demo` 可选，向默认本地 SQLite 写入虚构快报和登记记录。演示可离线浏览。跳过该命令时，应用会初始化空数据库。

| 地址 | 内容 |
| --- | --- |
| [/](http://127.0.0.1:8020/) | 快报首页 |
| [/admin](http://127.0.0.1:8020/admin) | 快报编辑后台 |
| [/data-ip](http://127.0.0.1:8020/data-ip) | 数据知识产权查询 |
| [/admin/dataip](http://127.0.0.1:8020/admin/dataip) | 数据来源及采集任务后台 |
| [/mcp-key](http://127.0.0.1:8020/mcp-key) | MCP 领取与配置指南 |
| [/admin/mcp](http://127.0.0.1:8020/admin/mcp) | MCP 密钥和审计管理 |
| [/docs](http://127.0.0.1:8020/docs) | Swagger UI |

开发前端时可运行 `npm --prefix frontend run dev`，访问 [Vite 开发服务](http://127.0.0.1:5181/)。开发服务会把 `/api` 转发到本地 FastAPI。

## PDF 导入

在后台选择已有期次，或在“导入指定期次”中创建草稿后，用“从 Word / PDF 导入”选择文件。预览后选择要补入的条目，核对本期要目和概述，再确认保存。PDF 导入适用于与快报模板类似的文本型 PDF，大小上限为 50 MB。缺少可用 Unicode 映射的字体可选装 Poppler，并通过 PATH 提供 `pdftotext`。已有条目保留，预览和保存需要使用同一文件。可用[虚构快报 PDF](examples/sample-brief-26.pdf)体验第 26 期的预览和导入。

## MCP 接入

在 `/admin/mcp` 中登录，设置领取口令或手动签发密钥。在 `/mcp-key` 查看 Codex、Claude Code、Antigravity、WorkBuddy 和 DeepSeek Harness 的配置示例。MCP 客户端使用 Streamable HTTP 访问 `/mcp`，请求头为 `Authorization: Bearer <个人密钥>`。初始实例需设置领取口令后方可自助领取。自托管的公开地址可在后台设置，或在初始化前通过 `MCP_PUBLIC_ENDPOINT_URL` 指定。

MCP Apps 构建生成内联卡片和工作台的两个 HTML 资源。支持 MCP Apps 的宿主可加载交互界面。也可运行 `npm --prefix mcp-app run dev:workbench` 或 `npm --prefix mcp-app run dev:lite`，使用界面自带的虚构示例进行本地预览。

## 可选集成

| 集成 | 配置 |
| --- | --- |
| 飞书多维表格 | 使用自己的应用和表。公众号回写如需固定供稿人，可设置 `FEISHU_WECHAT_CONTRIBUTOR`。连接时设置 `FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`FEISHU_BITABLE_APP_TOKEN`、`FEISHU_BITABLE_TABLE_ID` |
| OpenAI 兼容模型 | 在后台模型配置页填写主模型、备用模型和向量模型，或以 `LLM_*`、`QWEN_*`、`EMBEDDING_*` 环境变量初始化 |
| Word 发行单位 | 用 `WORD_PUBLISHERS` 填写 DOCX 封面的发行单位名称，多个名称以 `\|` 分隔 |
| PDF | 安装 XeLaTeX 和包含 ctex、Fandol 字体及模板所用宏包的 TeX 发行版，可用 `XELATEX_PATH` 指定可执行文件 |
| MySQL 5.7 | 使用自行创建的空数据库与项目账号，通过 `DATABASE_URL` 连接。表结构见 [schema](docs/schema.mysql.sql)，应用也可初始化空库 |
| 地区采集 | 用 `python -m backend.dataip.collectors.run --list-sources` 查看适配器。加密来源需自行提供有权使用的 PEM 文件，分别通过 `DATAIP_HEBEI_KEY_FILE` 和 `DATAIP_JIANGSU_KEY_FILE` 指定 |

使用 `python -m backend.dataip.import_cli --help` 查看登记工作簿导入选项，使用 `python -m backend.cli --help` 查看快报维护命令。历史刊期日期回退规则可通过 `ISSUE_CALENDAR_START` 指定起始月份。

## 目录

- `frontend/` 包含 Vue 页面、API 客户端及 Vite 构建入口。
- `backend/routers/` 提供快报公开与管理接口。
- `backend/services/` 实现导入、去重、模型调用、Word 和 PDF 工作流。
- `backend/mcp/` 提供 MCP 协议、查询、密钥与审计。
- `mcp-app/` 包含内联卡片、工作台源码和构建入口。
- `backend/dataip/` 实现登记记录导入、地区采集、字段投影及接口。
- `templates/` 包含使用通用字体的 XeLaTeX 排版模板。
- `docs/` 和 `examples/` 分别提供接口与结构文档，以及可选的虚构数据。
