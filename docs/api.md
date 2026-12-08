# API

后端默认 HTTP 端口为 `8020`。本地启动后访问 `/docs` 进行交互调试，或通过 [OpenAPI JSON](openapi.json) 导入 API 客户端。

| 路径 | 方法 | 用途 |
| --- | --- | --- |
| `/api/health` | GET | 应用健康检查 |
| `/api/public/issues` · `/api/public/issues/latest` | GET | 已发布期次列表及最新期次 |
| `/api/public/issues/{number}` | GET | 期次、要目、栏目及条目 |
| `/api/public/issues/{number}/pdf` · `/api/public/issues/{number}/document` | GET | PDF 和 Word |
| `/api/public/attachments/{attachment_id}` | GET | 附件读取 |
| `/api/public/dataip/sources` · `/api/public/dataip/filters` | GET | 登记来源和筛选项 |
| `/api/public/dataip/records` · `/api/public/dataip/records/{record_id}` | GET | 登记查询和公开详情 |
| `/api/admin/login` · `/api/admin/session` · `/api/admin/logout` | POST / GET / POST | 会话建立、检查和退出 |
| `/api/admin/issues/{number}` 及其子路径 | GET / PUT / POST | 期次编辑、DOCX/PDF 导入与概述处理、审核和发布 |
| `/api/admin/imports` | GET / POST | 查看或创建飞书导入任务 |
| `/api/admin/wechat-batches` · `/api/admin/issues/{number}/wechat-batches` | GET / POST | 查看批次、创建候选导入任务，相关子路径提供审核与回写 |
| `/api/admin/embeddings/status` · `/api/admin/embeddings/backfill` | GET / POST | 向量状态和补算 |
| `/api/admin/dataip/sources` · `/api/admin/dataip/runs` | GET | 登记来源状态和采集任务 |

后台登录成功后，服务设置签名会话 Cookie，并返回 `csrf_token`。调用受保护的写接口时，需要一并携带 Cookie 和 `X-CSRF-Token` 请求头。文件上传采用 `multipart/form-data`，具体字段见 OpenAPI。

```bash
curl "http://127.0.0.1:8020/api/public/dataip/records?page=1&page_size=10"
curl "http://127.0.0.1:8020/api/public/issues/latest"
```

## PDF 上传接口

- `POST /api/admin/issues` 可独立创建草稿期次，供上传快报使用。提交期号、刊期和来源日期范围。
- `POST /api/admin/issues/{number}/pdf-preview` 接收 `file`。返回识别的概述、要目建议、新增候选和文件 SHA-256。
- `POST /api/admin/issues/{number}/pdf-apply-file` 接收同一 `file` 和 JSON 文本字段 `payload`。提交所选条目和概述时带上预览返回的 `document_sha256`、`previous_overview` 和 `previous_item_ids`。文件或期次内容变更时返回 `409`，需要重新预览。
- `GET /api/admin/issues/{number}/dedup-groups` 支持 `include_low=true`，用于展开低相似度候选。

## MCP 接口

| 路径 | 方法 | 用途 |
| --- | --- | --- |
| `/mcp` | POST | Bearer 鉴权的 MCP JSON-RPC，支持初始化、工具、资源和提示词 |
| `/mcp` | GET / DELETE | 传输探测和关闭，服务采用无状态 HTTP |
| `/api/mcp/self-service/status` · `/api/mcp/self-service/claim` | GET / POST | 查询领取状态，校验口令并领取个人密钥 |
| `/api/admin/mcp/overview` | GET | 领取设置、签发记录和审计日志 |
| `/api/admin/mcp/settings` | PUT | 配置口令、领取开关、限流和服务地址 |
| `/api/admin/mcp/tokens` · `/api/admin/mcp/tokens/{id}/revoke` | POST | 签发和撤销个人密钥 |

MCP 使用 `tools/list`、`resources/list` 和 `prompts/list` 发现能力。快报查询只返回已发布的可见内容，SQL 工具基于公开字段投影，最多返回 200 行。登记明细和字段规范通过对应工具读取。具备 MCP Apps 支持的客户端可通过 `resources/read` 加载内联卡片或工作台。签发接口只在响应中返回一次明文密钥。管理写接口沿用后台会话与 CSRF 校验。
