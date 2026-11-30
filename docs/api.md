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
| `/api/admin/issues/{number}` 及其子路径 | GET / PUT / POST | 期次编辑、Word 和概述处理、审核、发布和 PDF |
| `/api/admin/imports` | GET / POST | 查看或创建飞书导入任务 |
| `/api/admin/wechat-batches` · `/api/admin/issues/{number}/wechat-batches` | GET / POST | 查看批次、创建候选导入任务，相关子路径提供审核与回写 |
| `/api/admin/embeddings/status` · `/api/admin/embeddings/backfill` | GET / POST | 向量状态和补算 |
| `/api/admin/dataip/sources` · `/api/admin/dataip/runs` | GET | 登记来源状态和采集任务 |

后台登录成功后，服务设置签名会话 Cookie，并返回 `csrf_token`。调用受保护的写接口时，需要一并携带 Cookie 和 `X-CSRF-Token` 请求头。文件上传采用 `multipart/form-data`，具体字段见 OpenAPI。

```bash
curl "http://127.0.0.1:8020/api/public/dataip/records?page=1&page_size=10"
curl "http://127.0.0.1:8020/api/public/issues/latest"
```
