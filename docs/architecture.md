# 平台架构

```mermaid
flowchart LR
    Reader["快报读者与数据查询用户"] --> Vue["Vue 3 · 公开页面"]
    Editor["编辑人员"] --> Admin["Vue 3 · 管理后台"]
    Vue --> Public["FastAPI · 公开接口"]
    Admin --> API["FastAPI · 管理接口"]
    API --> Auth["签名会话 Cookie 与 CSRF"]
    API --> Brief["快报导入、编辑和发布"]
    API --> Registry["登记后台与采集状态"]
    Feishu["飞书多维表格"] <--> Brief
    WeChat["公众号文章、DOCX 和文本型 PDF"] --> Brief
    Client["流式 HTTP MCP 客户端"] --> MCP["MCP · 鉴权、限流与审计"]
    Admin --> MCP
    MCP --> Apps["内联卡片与工作台"]
    MCP --> Projection
    MCP --> DB
    Brief --> Dedup["候选筛选、分类与事件复核"]
    Dedup <--> Models["对话与向量模型"]
    Brief --> PDF["XeLaTeX 渲染"]
    Brief --> Files["本地附件、文档和 PDF"]
    PDF --> Files
    RegisterInputs["地区登记采集与工作簿"] --> Registry
    Registry --> Projection["字段映射与公开投影"]
    Dedup --> DB[("SQLAlchemy · SQLite 或 MySQL")]
    Brief --> DB
    Projection --> DB
    Public --> DB
    Public --> Files
```

## 快报与登记数据流

- 飞书、公众号、DOCX 和文本型 PDF 资料进入对应的导入流程。编辑端处理栏目、条目、附件和要目。发布后，公开接口返回已发布期次及其可见条目。
- 去重从 URL、DOI、标题词法、实体和向量取候选，交由对话模型复核，并记录去重组和保留条目。向量沿用 `qwen3-embedding:8b` 的 4096 维输出约定，取前 512 维后作 L2 归一化，以 little-endian float32 BLOB 存入 `brief_item_embeddings`。NumPy 批量计算余弦相似度。
- 登记采集与工作簿导入共享字段映射。数据库记录来源、任务和登记明细，公开查询通过字段投影控制可见内容。
- PDF 工作流读取同一期次的要目、概述、栏目、图片和来源链接，通过 XeLaTeX 构建文件，再更新期次的 PDF 版本。

## 主要表关系

```mermaid
erDiagram
    ISSUES ||--o{ BRIEF_ITEMS : contains
    ISSUES ||--o{ ISSUE_HIGHLIGHTS : selects
    BRIEF_ITEMS ||--o{ ISSUE_HIGHLIGHTS : referenced_by
    BRIEF_ITEMS ||--o{ ATTACHMENTS : has
    BRIEF_ITEMS ||--o| BRIEF_ITEM_EMBEDDINGS : embeds
    ISSUES ||--o{ DEDUP_GROUPS : reviews
    DEDUP_GROUPS ||--o{ DEDUP_MEMBERS : groups
    BRIEF_ITEMS ||--o{ DEDUP_MEMBERS : matches
    ISSUES ||--o{ WECHAT_IMPORT_BATCHES : imports
    WECHAT_IMPORT_BATCHES ||--o{ WECHAT_IMPORT_CANDIDATES : contains
    DATAIP_SOURCES ||--o{ DATAIP_RECORDS : yields
    DATAIP_SOURCES ||--o{ DATAIP_RUNS : tracks
    DATAIP_SOURCES ||--o{ DATAIP_SOURCE_DETAILS : describes
    DATAIP_RECORDS ||--o{ DATAIP_DETAILS : describes
```

完整列、索引和约束见 [MySQL schema](schema.mysql.sql)。模型定义位于 [快报 ORM](../backend/models.py) 和 [数据知识产权 ORM](../backend/dataip/models.py)。

## MCP 数据与交互

MCP 查询复用快报发布状态和登记公开投影。SQL 工具仅查询受控表和公开列。领取设置、密钥哈希、审计记录和个人调研篮存储在 MCP 专用表。调研篮与 SQL 书签按密钥隔离。`mcp-app/` 各自构建内联卡片和工作台，FastAPI 作为 MCP UI 资源提供构建后的 HTML。连接虚构演示数据可离线查看页面结构。

工作台底图使用 [Natural Earth Admin 1](https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-admin-1-states-provinces/) 5.1.1。仓库包含经过筛选、合并和简化的地区多边形。Natural Earth 数据属于公共领域。[使用条款](https://www.naturalearthdata.com/about/terms-of-use/)
