# ITutor RAG 2.0 架构设计与代码影响分析

> **性质**：设计文档，仅分析，不实施代码改造。
> 依据：`itutor/backend`（FastAPI + SQLAlchemy async + SQLite）、`itutor/frontend`（React + Vite）当前真实代码。
> 前提：第 0 章的事实均经本次复核；`ITUTOR_HANDOFF.md`（RAG 审计）已列过的事实不再重复展开。

---

## 0. 现状复核（与任务描述及审计报告的差异）

任务描述中的"现状"与最新代码**并非完全一致**，先说明差异：

| 项 | 审计报告（`ITUTOR_HANDOFF.md`） | 本次复核的最新代码 |
|---|---|---|
| 跨用户隔离 | 存在跨用户检索泄露（`/api/knowledge/search` 只校验登录） | **已修复**：`routes_rag.py` 现在按 `(course_id, user.id)` 存内存分块，并在 search/upload 前校验课程可见性（`_course_visible_to`：公开课程所有人可见，草稿仅 owner） |
| RAG 相关测试 | 0 个 | **已新增** `backend/tests/test_rag.py`（15 个用例：文本提取、分块不变量、检索、跨用户隔离） |
| RAG 基础能力 | 无 Embedding、无向量库、无检索接入教学 | **未变**（仍无这些能力） |

其余复核结果：

- **数据库**：当前实际是 **SQLite**（`database_url = sqlite+aiosqlite:///./itutor_dev.db`），`is_sqlite` 属性存在；`pyproject.toml` 只有 `postgres` 可选依赖，`pgvector` 代码零引用。开发库 `itutor_dev.db` 共 17 张表（无 documents/chunks/embeddings）。
- **认证**：JWT（`get_current_user` 依赖），`users.llm_*` 为每账号自带的加密 LLM Key，`require_llm_configured` 守卫 AI 端点。
- **课程体系**：`courses`（`owner_teacher_id` 归属、`published` 可见性）→ `chapters`（`course_id`, `order_index`）→ `knowledge_points`（`chapter_id`, `course_id`, `content`, `summary`）；`questions`、`evaluation_rubrics` 挂在知识点下。
- **LangGraph**：`backend/app/agents/workflow.py` 只编译了 `plan_question → decide_strategy → generate_reply` 三个节点；`TutorService` 实际走的是直接方法调用（`handle_answer` / `pick_question` / `_produce_reply`），其中 `TutorService.knowledge = CourseKnowledgeService()` 被赋值但**从未使用**；全仓 grep 无 `for_teaching` / `for_evaluation` 调用点。
- **前端**：已存在 `ApiSettings.tsx`（`/settings/api`）、`Workbench.tsx`（未配置 Key 时阻断卡片）、`ReportDetail.tsx`；**无**文档管理页面、无上传入口、无引用展示。
- **依赖可用性**（当前环境已安装，但 `pyproject.toml` 未声明）：`markdown_it`（Markdown 解析器）、`docx`（python-docx）、`pymupdf`、`numpy`、`openai`、`pgvector`（仅作为 Python 包，SQLite 用不上）；**未安装** `jieba`、`langchain`、`chromadb`、`faiss`。
- **配置项**：`settings.embedding_model = "text-embedding-3-small"`、`embedding_api_key = ""`、`embedding_base_url = ""` 已预留但无任何代码引用；`upload_max_mb = 20`、`upload_dir = "./uploads"` 未被使用（上传原件不落盘）。

---

## 1. 架构总览（Mermaid）

```mermaid
flowchart TB
  subgraph FE["① 前端文档管理层 (React, 复用现有 Vite + TanStack Query + Zustand)"]
    A1["课程详情页 · 文档列表/上传/状态轮询"]
    A2["对话页 · 引用来源展示 (点击定位文档+位置)"]
  end

  subgraph API["② 上传与权限校验层 (现有 FastAPI 单体, app/api)"]
    B1["POST /api/documents/upload"]
    B2["GET /api/documents?course_id="]
    B3["DELETE /api/documents/{id}"]
    B4["POST /api/documents/{id}/reindex"]
    B5["权限: get_current_user + user_id 归属 + 课程可见性"]
  end

  subgraph PARSE["③ 解析层 (app/knowledge/parsers)"]
    C1["TxtParser"]
    C2["MarkdownParser (markdown-it-py, 现有依赖)"]
    C3["DocxParser (python-docx, 现有依赖)"]
    C4["统一输出 NormalizedDocument (blocks)"]
  end

  subgraph CHUNK["④ 清洗与结构化分块层"]
    D1["标准化: 空白/实体统一 (不丢内容)"]
    D2["结构化分块: 按 heading_path / 段落 / 表格 / 代码块"]
  end

  subgraph EMB["⑤ Embedding Provider 层 (app/services/embedding_provider.py)"]
    E1[" EmbeddingProvider 接口<br/>embed_text / embed_batch / health_check"]
    E2["OpenAICompatibleEmbedding<br/>POST {base_url}/embeddings"]
    E3["(独立于 LLM Provider；不复用 chat key)"]
  end

  subgraph STORE["⑥ 持久化层 (SQLAlchemy + Alembic, 当前 SQLite)"]
    F1[("documents<br/>id, user_id, course_id, filename, sha256,<br/>status, parse/embed error, model, dim")]
    F2[("document_chunks<br/>id, document_id, user_id, course_id,<br/>chunk_index, content, heading_path,<br/>chunk_type, source_position, chapter_id/KP 关联")]
    F3[("embeddings<br/>chunk_id, model_name, dim, vector(BLOB/JSON)"]
    F4[("uploads/ 原文件 (upload_dir 已配置)"]
  end

  subgraph RET["⑦ 检索服务层 (app/knowledge/retrieval_service.py)"]
    G1["query embedding"]
    G2["Metadata Filtering: user_id/course_id/<br/>chapter_id/knowledge_point_id/document_id"]
    G3["向量相似度 TopK (cosine) + 阈值"]
    G4["可选关键词/混合 (阶段二)"]
    G5["Reranker 接口 (阶段三, 可插拔)"]
  end

  subgraph TUTOR["⑧ AI Tutor 教学集成层 (TutorService / LangGraph)"]
    H1["retrieve_knowledge 节点<br/>(复用现有 workflow 节点风格)"]
    H2["build_retrieval_context: 命中片段 + 仅真实命中来源"]
    H3["注入 Tutor Prompt (build_tutor_context / FOLLOWUP_SYSTEM)"]
    H4["validate_sources: 引用必须是本轮检索命中"]
  end

  subgraph CITE["⑨ 引用与评价层"]
    I1["Message.meta.citations: document_id, source,<br/>heading_path, snippet, score"]
    I2["Evaluation / Report 可附带引用"]
  end

  A1 --> B1 & B2 & B3 & B4
  B1 --> B5 --> C1 & C2 & C3 --> C4 --> D1 --> D2
  D2 --> E1 --> E2
  E2 -.失败即标记failed，不落向量.-> F2
  D2 --> F2
  B1 --> F4
  B1 --> F1
  E2 --> F3
  F1 --> F2

  A2 --> H3
  H3 --> H1 --> G1 --> G2 --> G3 --> G4 --> G5 --> G2
  G2 --> F2 & F3
  H2 --> H3
  H3 --> H4 --> H2
  H2 --> I1 --> A2
  H4 --> I2
```

**分阶段落地的执行序**（第 9 章展开）：阶段一打通 ①—⑨ 的最小闭环（TXT/MD/DOCX 解析 → 结构化分块 → Embedding → SQLite 持久化 → 纯向量检索 → AI Tutor 注入与引用展示）；阶段二再做混合检索、用户自带 Embedding Key、阈值校准；阶段三做 Rerank、PDF、pgvector 迁移。

---

> 阶段一新增文档管理 API 清单见 §8；本节流程图中的 `POST /api/documents/upload` 等即 §8 所列端点。

## 2. 各层职责、输入/输出与依赖

| 层 | 落到现有代码的位置 | 职责 | 输入 | 输出 | 依赖 / 约束 |
|---|---|---|---|---|---|
| ① 前端文档管理层 | `frontend/src/pages/CourseDetail.tsx` 扩展 + 新 `DocumentsPanel`；`Workbench.tsx` 展示引用 | 选择文件、上传、轮询状态、展示解析/索引错误、列出文档、删除、重建索引；对话页展示引用 | 用户文件、JWT token | 文档列表、状态、引用列表 | 不换框架：沿用 Vite + TanStack Query + Zustand（现有项目栈）；不引入新的 UI 库 |
| ② 上传与权限校验层 | 新 `app/api/routes_documents.py`；复用 `app/api/deps.py` 的 `get_current_user`、`app/core/errors.py` | 格式/大小校验、课程归属校验、创建 `documents` 记录、落盘、触发处理、按 `user_id` 执行删除/重建 | multipart 文件 + `course_id`（+ 可选 `knowledge_point_id`/`chapter_id`） | `DocumentOut`（状态含 uploaded/parsing/parsed/embedding/indexed/failed） | 不新建用户体系；权限**以 `user_id` 为第一隔离键**，`course_id` 仅作范围过滤（见 §3.5） |
| ③ 解析层 | 新 `app/knowledge/parsers.py`（或包） | TXT/MD/DOCX → 统一 `NormalizedDocument`；明确失败（不静默吞错） | 原始字节 + 文件名 | `NormalizedDocument(sections/blocks)` | 复用已装依赖 `markdown_it`（markdown-it-py）解析 MD，`python-docx` 解析 DOCX；TXT 严格 UTF-8 解码（`errors="strict"`，失败 → `ParseError` 明确报错，不丢字符） |
| ④ 清洗与结构化分块层 | 扩充 `app/knowledge/chunking.py`（新文件，保留 `retriever.py` 的 `secure_chunk` 供旧调用） | 标准化 + 按 heading_path/段落/表格/代码块分块；输出 `chunk_index / heading_path / chunk_type / source_position / paragraph_index` | `NormalizedDocument` | `list[ChunkDraft]`（带完整源信息） | 不实现复杂语义分块（阶段一明确不做） |
| ⑤ Embedding Provider 层 | 新 `app/services/embedding_provider.py`（与 `model_provider.py` 并列） | 独立接口：`embed_text / embed_batch / model_name / dimensions / provider_name / health_check` | 文本列表 | 向量列表 + 元数据 | **不复用 LLM Key**（`user_llm` 的 Key 是 chat 用的）；Provider 来源 A/B 待决策（§5.3 给出了两种方案对比与推荐） |
| ⑥ 持久化层 | 新 `app/models/knowledge.py` + Alembic 迁移（新版本，当前 head=`3a9d2e4f6b21`）；`settings.upload_dir` 落盘 | 存 documents / chunks / embeddings / 原文件 | 解析/分块/向量结果 | 可检索数据 | 当前是 **SQLite**：向量用 BLOB(FLOAT32 打包) 或 JSON 文本存；纯 Python 余弦计算（numpy 可用）在阶段一规模（单用户千级分块）完全够用；迁移到 PostgreSQL + pgvector 留到阶段三（§9） |
| ⑦ 检索服务层 | 新 `app/knowledge/retrieval_service.py`，保留 `retriever.py` 的旧接口做向后兼容 | 给 query 做 embedding → metadata filtering → 向量 TopK + 阈值 → 去重 → 返回带来源结果；预留 reranker 钩子 | query 文本 + 当前用户/课程/知识点范围 | `list[RetrievedChunk]`（含 document_id, source, heading_path, score, snippet） | **无检测结果就返回空列表**，上层必须走"无资料"分支，不得伪造引用 |
| ⑧ AI Tutor 集成层 | `app/services/tutor_service.py`（`_context`, `_produce_reply`, `_llm_feedback`）、`app/agents/prompts.py`、`app/agents/workflow.py` | 在 `_produce_reply` 前检索、把片段注入 `build_tutor_context` 的"课程材料"、校验引用来自本轮命中、写回 `Message.meta.citations` | 会话（含 kp/course）、本轮学生回答/问题 | 带引用的反馈消息 | 现有 `TutorService.knowledge` 仍是占位；不重写教学流程，只在现有方法链插入检索与引用 |
| ⑨ 引用与评价层 | `Message.meta`（现有 JSON 字段）增加 `citations`；`schemas/learning.py` 的 `MessageOut` 扩展；`ReportDetail`/`Workbench` 前端渲染 | 引用结构：`{document_id, source, heading_path, snippet, score, chunk_id}`；仅写入本轮真实命中 | 检索结果 | 前端可点击的引用 | 引用仅来自本轮检索；检索为空则不渲染引用并提示"未检索到相关资料" |

**冲突点（明确列出，不自行重构）**：

1. **课程可见性 vs 个人文档隔离**：`courses.published` 公开课程对所有人可见（`CourseService.list_courses`、`routes_rag._course_visible_to`）。若 RAG 允许"检索课程资料"含公开课程，则必须区分「自己的上传文档（按 user_id 严格私有）」与「课程内置知识点（公共）」。设计中 `documents.user_id` 一律必填，检索默认**只查当前用户自己的文档**，公共知识点材料保持走现有 `kp.content` 路径，不混入个人向量检索。
2. **`owner_teacher_id` 命名**：课程归属字段叫 `owner_teacher_id` 但已无教师体系（个人学习者），设计不重命名，沿用该字段做课程归属判断。
3. **每账号 LLM Key vs Embedding 配置**：现有 `require_llm_configured` 强制每账号自己的 chat key，Embedding 必须独立配置（§5.3）。
4. **LangGraph 与 TutorService 现状**：workflow 的 `build_tutor_graph()` 只有 3 个节点，实际问答走 `TutorService` 直接调用。设计**不要求迁移整个教学流程到 LangGraph**；阶段一在 `TutorService` 内插入检索（最稳，改动最小），同时把 `retrieve_knowledge` / `build_retrieval_context` / `validate_sources` 写成纯函数（放在 `knowledge/` 下），供 `TutorService` 与 LangGraph 的 `build_tutor_graph()` 共同调用；阶段三再考虑把检索节点真正挂进图编排。

---

## 3. 数据库设计（基于当前 SQLite + SQLAlchemy 体系）

### 3.1 `documents`（文档元数据）

| 字段 | 类型 | 必需 | 说明 |
|---|---|---|---|
| `id` | str(36) PK | ✅ | 沿用 `BaseModel` 的 UUID / 时间戳 / 软删风格（`app/models/base.py`） |
| `user_id` | str(36) FK `users.id`，index | ✅ | **第一隔离键**，所有读/删/检索都带 `user_id == current_user.id` |
| `course_id` | str(36) FK `courses.id`，nullable, index | ✅（业务需绑定课程） | 允许后代关联多个 course 时再改，阶段一直接绑定 |
| `knowledge_point_id` / `chapter_id` | str(36) FK, nullable | 否 | 可选：用户上传时指定的挂载范围；**不替代 chunk 关联**（§3.2） |
| `filename` | str(255) | ✅ | 原始文件名（展示用） |
| `content_type` | str(128) | ✅ | 推断的 MIME（不信任前端） |
| `file_size` | int | ✅ | 字节数，校验上限 `upload_max_mb` |
| `storage_path` | str(500) | ✅ | 本地：`{upload_dir}/{user_id}/{document_id}/{sanitized_name}`；不存原始文件名直接拼路径 |
| `sha256` | str(64), index | ✅ | **防重**：同 `user_id + course_id + sha256` 重复上传返回 409 / 复用已有文档 |
| `status` | str(32) | ✅ | 见 §4.5（uploaded/parsing/parsed/embedding/indexed/failed） |
| `parse_error` / `embed_error` | text, nullable | 否 | 可排查的错误信息（截断 1000 字，不写 Key） |
| `embedding_model` | str(128) | 否 | 当前生效的 embedding 模型标识 |
| `embedding_dim` | int | 否 | 实际向量维度（写入时必须等于模型返回维度，写入前校验） |
| `created_at / updated_at / is_deleted / deleted_at` | — | ✅ | 沿用 `BaseModel`；**软删后检索必须排除**（检索 SQL/内存查询统一 `is_deleted == False`） |

- 原文件持久化：复用现有 `settings.upload_dir`（目前未使用）落本地文件系统；不引入对象存储（当前是单体 + SQLite，无对象存储基础设施）。
- 删除文档：`is_deleted = True` + 删除 `document_chunks` 关联行（或保留 chunk 但检索时排除——见 §3.4 级联策略：**硬删 chunk 与 embedding 行**，避免"软删后还留向量"导致误检索）。

### 3.2 `document_chunks`（结构化分块）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | str(36) PK | |
| `document_id` | str(36) FK `documents.id` ON DELETE CASCADE | |
| `user_id` | str(36) FK `users.id`, index | **冗余但必须**：所有检索查询直接 `user_id` 过滤，不依赖 join documents |
| `course_id` | str(36), index | 冗余课程键，避免检索 join |
| `chunk_index` | int | 文档内顺序，唯一约束 `(document_id, chunk_index)` |
| `content` | text | 分块正文（含标题前缀，见 §4.3 标题是否入正文） |
| `heading_path` | str(500) | 例：`计算机网络 > TCP/IP > TCP 三次握手` |
| `chunk_type` | str(32) | `paragraph / code / table / list / heading / mixed` |
| `char_count` | int | 字符数（阶段一不做 token 计数） |
| `source_position` | JSON | 结构化位置：`{"block_index": n, "paragraph_index": m, "start": i, "end": j}`；为 PDF 预留 `{"page": n}` |
| `paragraph_index` | int | 文档内段落序号 |
| `content_hash` | str(64) | 去重用（同文档重复段落检测，§4.3） |
| `chapter_id` / `knowledge_point_id` | str(36), nullable, index | **阶段一按文档级回填**：用户上传时若指定了知识点的文档，则整文档 chunks 都继承；若未指定 → NULL |
| `meta` | JSON | 扩展 |
| `created_at` | — | |

**关于章节/知识点关联方式（重点）**：

- 现有模型：`knowledge_points.course_id` 存在、`chapters.course_id` 存在、`learning_sessions.knowledge_point_id` 存在。分块可同时挂 `chapter_id`、`knowledge_point_id`。
- **不建独立关联表（阶段一）**：一条分块在当前业务里只属于一个知识点范围（上传时用户选定挂载或继承文档）。若未来需要"一个分块关联多个知识点"，再迁移到 `chunk_knowledge_points` 多对多表；当前设计避免过度设计。
- **空值语义**：`knowledge_point_id IS NULL` 的分块属于"课程级资料"，在**知识点范围的检索里应被包含**（见 §6.2 检索范围规则），而不是被排除——这点必须在查询条件里显式写清楚（`kp_id IS NULL OR kp_id == X`，或按 `document` 级挂载继承）。

### 3.3 `embeddings`（向量存储）

```sql
-- 概念表结构（Alembic 迁移生成，当前 SQLite 目标）
id            str(36) PK
chunk_id      str(36) FK document_chunks.id ON DELETE CASCADE, unique
user_id       str(36) index            -- 隔离用，冗余
document_id   str(36) index
model_name    str(128)                 -- 例 text-embedding-3-small / bge-m3
dim           int                      -- 必须 == len(vector)
vector        BLOB / JSON              -- SQLite: BLOB(FLOAT32 array bytes) 或 JSON 文本
content_hash  str(64)                  -- 内容未变可跳过重复 embed
created_at
```

**存储选型分析**（基于当前实际）：

- 当前运行库是 **SQLite**（`database_url` 默认值 + `is_sqlite` 分支），`pgvector` 不可用（它是 PostgreSQL 扩展，Python 包已安装但库不支持）。
- 阶段一规模（个人学习者、单文档几百到几千 chunk）用 SQLite + BLOB 向量 + Python 余弦计算足够，延迟在几十毫秒级；不需要引入 Chroma/FAISS。
- 若未来切换 PostgreSQL：`pgvector` 已在 `pyproject.toml` 的 `postgres` 可选依赖中，可把 `vector BLOB` 换成 `vector(dim)` 并建 HNSW 索引；**数据迁移路径**：新建 `embeddings_pg` 表或直接 Alembic 迁移，按 `model_name` 分区重算（换库时重新 embedding，不从 SQLite 迁移二进制向量，更稳妥）。
- **不同模型/维度不得混用**：检索 SQL 必须带 `model_name = current_model AND dim = current_dim`；换模型时所有旧向量失效（状态回退到 `embedding`/`failed` 并触发重建，见 §4.6）。
- 向量字段类型与维度：维度以实际 Provider 返回为准（OpenAI `text-embedding-3-small` 默认 1536），**写入前校验 `len(vec) == dim`**；不一致直接 error，不存半截数据。
- HNSW / IVFFlat：**阶段一不建**（SQLite 无原生支持）；迁 PostgreSQL 时按数据量决定（<10 万向量 IVFFlat 或 HNSW 均可，先用无索引暴力算小规模）。

### 3.4 索引、外键、约束与级联

| 表 | 主键 | 唯一 | 普通索引 | 外键级联 |
|---|---|---|---|---|
| documents | id | `(user_id, course_id, sha256)` | `(user_id, course_id)`, `(user_id, status)` | `user_id → users.id`（防删除用户后残留；无原级联则应用层保证） |
| document_chunks | id | `(document_id, chunk_index)` | `(user_id, course_id)`, `(user_id, document_id)`, `(document_id)`, `(knowledge_point_id)` | `document_id → documents.id ON DELETE CASCADE` |
| embeddings | id | `(chunk_id)` | `(user_id)`, `(model_name, dim)`, `(document_id)` | `chunk_id → document_chunks.id ON DELETE CASCADE` |

- 用户隔离相关索引：`documents(user_id, course_id)`、`document_chunks(user_id, course_id)`、`embeddings(user_id)`。
- 向量索引：阶段一 SQLite 无；迁 PostgreSQL 后 `CREATE INDEX ON embeddings USING hnsw (vector vector_cosine_ops)`（需 `vector` 列类型）。
- 级联删除：**文档删除时硬删 chunks + embeddings**（应用层 + FK CASCADE 双保险），软删只用于保留审计，不参与检索。这样保证"删除文档后不能继续检索其历史向量"。

### 3.5 数据隔离设计

**不需要数据库级 Row Level Security**（当前为 SQLite 单写者模型、无多租户数据库角色；且 FastAPI 应用只有单一数据库连接角色，RLS 在 SQLite 上无意义，PostgreSQL 也需额外角色管理成本）。改由三层守住：

1. **服务层**：所有文档/chunk/embedding 的读取、更新、删除都走 `DocumentService`/`RetrievalService` 的统一入口，入口参数强制 `user_id: str`（来自 `get_current_user().id`，**不接受前端传入的 user_id**）。
2. **查询条件**：每条查询都带 `WHERE user_id = :current_user_id AND is_deleted = FALSE`；文档更新/删除先 `SELECT ... WHERE id=:id AND user_id=:uid`，404/403 一律返回"无权访问"（不泄露存在性）。
3. **数据库约束**：`user_id NOT NULL` 强约束 + 复合唯一 `(user_id, course_id, sha256)`；`document_chunks.user_id` 冗余存，检索不依赖 join 也能过滤。

**关键规则**：
- 用户修改 `course_id` 调 `PATCH /api/documents/{id}` 时，新 `course_id` 必须属于该用户可见范围；**分块/向量里的 `user_id` 与 `course_id` 同步更新或禁止改 course_id（建议阶段一禁止修改 course_id，只允许删除重建）**。
- 检索接口即使收到别人的 `course_id`/`document_id`，也因 `user_id` 条件返回空结果，不会命中别人资料。
- 不同用户的检索结果不可能在同一结果中混合：一次查询的 `WHERE user_id = :uid` 保证单用户集合。

---

## 4. 文档处理与索引流程

### 4.1 上传流程

```
前端选择文件 → POST /api/documents/upload (multipart: file, course_id, 可选 knowledge_point_id)
  1. 认证: get_current_user → user.id
  2. 校验格式: 仅 .txt / .md / .docx（阶段一；.pdf 明确拒绝并提示"暂不支持"），检查 content_type
  3. 校验大小: 0 < size ≤ settings.upload_max_mb (20MB)
  4. 课程归属: CourseRepository.get_plain(course_id)；不可见 → 403
  5. 计算 sha256；同 (user_id, course_id, sha256) 已存在 → 409 返回已有文档（防重复上传）
  6. 落盘: {upload_dir}/{user_id}/{document_id}/{safe_name}
  7. INSERT documents(status='uploaded', 元数据, sha256)
  8. 返回 202 + DocumentOut(status='uploaded')；后台异步处理（见下）
  9. 后台任务（FastAPI BackgroundTasks 或 asyncio task；阶段一不引入 Celery/Redis）:
       parsing → 解析 → parsed → embedding → indexed / failed
       任一失败: status='failed' + error 字段，前端可查看/删除/重试
```

- 失败时不产生"看起来成功"的文档：解析失败 → `status=failed, parse_error=...`；embedding 失败 → `status=failed, embed_error=...`；**不写半截向量**。
- 重复上传：返回 409（附已有 document_id）或幂等返回已有记录，不重复创建（推荐幂等返回已有记录，避免用户困惑）。

### 4.2 标准化解析（统一输出）

三种 Parser 统一输出 `NormalizedDocument`：

```python
@dataclass
class Block:
    block_type: str          # heading / paragraph / code / list / table / quote
    text: str                # 该块文本（表格为 TSV 或简单拼接）
    heading_level: int | None = None   # heading 块用
    heading_path: list[str] = field(default_factory=list)  # 该块所在标题路径
    paragraph_index: int = 0
    position: dict = field(default_factory=dict)  # {"block_index": n, "start": s, "end": e}；PDF 未来加 "page"

@dataclass
class NormalizedDocument:
    blocks: list[Block]
    title: str | None = None
    meta: dict = field(default_factory=dict)   # 文件名/格式/字符数等
```

后续分块、Embedding、持久化、检索**只依赖 `NormalizedDocument`**，不关心原始格式——不为 txt/md/docx 建三套 RAG 流程。

| Parser | 规则 |
|---|---|
| **TXT** | `raw.decode("utf-8")` **strict**（解码失败抛 `ParseError("文件不是有效的 UTF-8 文本")`）；按空行分段 → 每段一个 `paragraph` block；保留原始段落顺序与 `paragraph_index`；不做任何字符丢弃 |
| **Markdown** | 用现有依赖 **`markdown_it`（markdown-it-py）** 的 token 流（比手写正则可靠）：`heading_open/heading_close` → `heading` block（记录 level 与文本）；`paragraph`、`fence/code_block` → `code` block；列表、引用、表格（`table_open`…）→ `list/quote/table` block；实时维护 `heading_path`（`#`→level1 … `######`→level6）；**代码块保持完整**，不在其间切分 |
| **DOCX** | 用现有依赖 **`python-docx`**：按 `document.element.body` 顺序遍历子元素（段落与表格交替），段落按 `style.name` 判定标题级别（`Heading 1`…`Heading 6` / 中文样式 `标题 1` 等，按 outline level 兜底）；列表段落（`style` 含 `List`）→ `list` block；表格 → `table` block（行→tab 分隔文本）；**不把整个文档拼成一段** |

> 说明：`python-docx` 已在当前环境安装（`docx`），`markdown_it` 也在；两者写入 `pyproject.toml` 依赖列表（阶段一实施时加，本次设计不改依赖文件）。

### 4.3 结构化分块（替换固定 400 字符切片为主策略）

优先级：**Markdown 按标题层级 → DOCX 按标题/段落/表格 → TXT 按自然段落 → 超长再二次切分**。

- 同一 `heading_path` 下的连续段落 → 合并成一个候选块，直到字符数上限。
- 长度：`CHUNK_MAX_CHARS = 1200`（约 400–600 中文 token 的保守估计；可配置）；**超长块**（单段 > 1200 字符，如长代码/长段）→ 二次切分，切点优先句末标点，`overlap = 80` 字符（仅超长块内使用；正常块间不重叠）。
- **代码块**：尽量整块保留；超过上限时按行切分，不破坏缩进。
- **表格**：整表一个 `table` block，转 `|a|b|` 或多行 `col1\tcol2` 文本；超长时按行切分，重复表头。
- **标题是否入正文**：`content` 写入 `"# 标题路径\n" + 正文`（或 `heading_path` 单独存 + 检索时拼接），**推荐正文前加一级标题路径文本**——这样 embedding 能感知语义归属，同时 `heading_path` 字段保留结构化查询。
- **空内容/重复内容**：空 block 丢弃；`content_hash` 相同的块（同文档内连续重复段落）合并保留一份（de-dup）；跨文档不合并。
- 分块输出必须带 `heading_path / chunk_type / source_position / paragraph_index`，`document_id` 由持久化层赋值。

**阶段一不做**：语义分块、滑动窗口 overlap（除超长块）、父块/子块检索、多粒度摘要。

### 4.4 Embedding 生成

- 上传处理后同步调用 `EmbeddingProvider.embed_batch(texts, batch_size=32)`；每批 ≤ 32 条、单条截断 ≤ 2000 字符（Embedding 模型 token 上限内），批间 sleep/限流重试（429/5xx：指数退避，最多 `EMBEDDING_MAX_RETRIES` 次）。
- 批量结果与 chunk 一一对应；**返回条数不符、维度不符、空向量、非数字** → 整个文档 `failed`（不部分写入）。
- 避免重复生成：写入前比对 `embeddings.content_hash`（或 chunk 的 `content_hash` + `model_name`）一致则跳过；重建时 `DELETE` 旧行再写入。
- 失败恢复：`documents.status='failed'` 保留错误，`POST /api/documents/{id}/reindex` 重新跑「解析 → 分块 → embedding」；阶段一无自动重试队列，用户可手动重试。
- 记录 `embedding_model`、`embedding_dim`（写入 documents 行）。

### 4.5 状态机与可见性

```
uploaded → parsing → parsed → embedding → indexed
              ↘ 任何一步失败 → failed（带 error 字段）
```

- 每个状态都可观察：前端轮询 `GET /api/documents?course_id=` 显示状态 Badge；`indexed` 才算"可检索"。
- **不能把上传成功当作索引成功**：`status != 'indexed'` 的文档不进检索（检索 SQL 带 `documents.status='indexed' AND is_deleted=false`）。
- `failed` 文档：不参与检索、显示错误、可重试或删除。

### 4.6 索引重建

| 能力 | 接口/实现 | 说明 |
|---|---|---|
| 单文档重新解析 | `POST /api/documents/{id}/reindex?scope=parse` | 删旧 chunks/embeddings → 重新解析+分块+embedding |
| 单文档重新生成 Embedding | `scope=embedding` | 仅对已有 chunks 重算向量（模型切换时用） |
| 单文档重新索引 | `scope=all`（默认） | 全流程 |
| Embedding 模型变更后批量重建 | `POST /api/documents/reindex-all`（仅管理员或当前用户的范围） | 按 `user_id` 过滤，异步；旧模型向量全部失效 |
| 失败任务重试 | 同 reindex | — |

**重建期间一致性**：先建新 chunks/embeddings（`embedding_model` 新值），确认成功后在一个事务里删除旧行并切换 documents 的 `embedding_model`；或者更简单：重建期间把文档 `status='embedding'`（不可检索），完成再回 `indexed`。**禁止新旧模型向量混用**——检索永远带 `model_name = 当前生效模型` 条件。阶段一简化：重建 = 删除旧 chunk/embedding + 重跑 + 成功后 status=indexed；期间该文档不参与检索（短暂不可用可接受），避免复杂双版本表。

---

## 5. Embedding Provider 设计

### 5.1 接口（与现有 `ModelProvider` 并列，不复用 LLM Key）

```python
# app/services/embedding_provider.py（新增）
class EmbeddingResult:
    vectors: list[list[float]]
    model: str
    dim: int
    latency_ms: int
    status: str            # ok | error | timeout
    error_kind: str | None  # auth | quota | model_not_found | unsupported | timeout | network | bad_response | dim_mismatch | empty
    error_message: str | None

@dataclass
class EmbeddingProvider:
    api_key: str
    base_url: str
    model: str
    dimensions: int | None = None
    timeout: float = 30.0
    max_retries: int = 2

    @property
    def provider_name(self) -> str: ...
    async def embed_text(self, text: str) -> EmbeddingResult: ...
    async def embed_batch(self, texts: list[str], batch_size: int = 32) -> EmbeddingResult: ...
    async def health_check(self) -> EmbeddingResult: ...   # 发一条短文本验证 key/base_url/model/维度
```

- 用现成 **`openai` SDK**（已装，`AsyncOpenAI(base_url=..., api_key=...).embeddings.create`）或与 `ModelProvider` 一致的 `httpx.AsyncClient.post(f"{base_url}/embeddings", ...)` 手写（推荐手写 httpx，复用 `classify_http_status` 的错误分类思路；无需依赖 `openai` SDK 的接口差异）。
- 返回校验：`len(vectors) == len(texts)`；每条长度一致；`dim` 记录实际值；空/非数字 → `bad_response`。
- `embed_batch` 内部按 `batch_size` 分片，逐片请求；任一片失败整体失败（不写半截）。

### 5.2 配置项（追加到 `Settings` + `.env.example`）

| 配置 | 说明 | 默认 |
|---|---|---|
| `EMBEDDING_API_KEY` | Embedding 专用 Key（**独立于 LLM key**） | `""` |
| `EMBEDDING_BASE_URL` | Embedding 服务地址（OpenAI 兼容 `/embeddings`） | `""`（不默认复用 `llm_base_url`） |
| `EMBEDDING_MODEL` | 已存在于 `config.py:48`，沿用 | `text-embedding-3-small` |
| `EMBEDDING_DIMENSIONS` | 可选：期望维度，用于校验；0=不校验 | 0 |
| `EMBEDDING_TIMEOUT` | 单次请求超时秒 | 30 |
| `EMBEDDING_MAX_RETRIES` | 限流/5xx 重试次数 | 2 |

> 现有 `config.py:47-50` 已有 `embedding_model / embedding_api_key / embedding_base_url` 三个，补齐 `embedding_dimensions / embedding_timeout / embedding_max_retries` 即可。

### 5.3 账号级 Embedding Key：A（平台统一） vs B（用户自带）

| 维度 | **A. 平台统一 Embedding Key（推荐** | B. 用户自带 Embedding Key |
|---|---|---|
| 成本 | 平台承担 embedding 费用（上传量大时需额度控制） | 用户自付；与现有"每账号自带 LLM Key"理念一致 |
| 安全性 | Key 只存服务端环境变量，不落库、不进前端；风险集中在平台 | Key 需按账号加密存储（复用 `users.llm_*` 的 `encrypt_secret` 模式，新列 `users.embedding_*`）；泄露面扩大 |
| 用户体验 | 用户无需额外配置，上传即用；**与"必须配 Key 才能用"的强校验理念冲突**（embedding 是隐式消耗） | 用户需再建一个 API Key；部分用户只有 DeepSeek（DeepSeek 官方 API 暂无 embedding 模型），需引导换服务商 |
| 维护复杂度 | 低（一套 Key、一个 Provider）；但换模型/额度时影响所有人 | 高（需要新增配置端点、测试连接端点、加密存储、维度兼容矩阵） |
| 与现有约束 | 现有 `require_llm_configured` 只守 chat；embedding 走平台 key 时必须明确"embedding 失败→文档失败，不静默" | 完全对齐"每账号自带凭证"原则；`/api/auth/embedding` 与 `/api/auth/llm` 同构，402 语义一致 |
| 风险 | 平台额度被滥用（需上传频率/大小配额）；Key 轮换影响全局 | 用户配了不兼容的模型（如 deepseek-chat 非 embedding 模型）→ 需 health_check 拦住 |

**推荐：阶段一采用 A（平台统一），但必须做到**：
1. `EMBEDDING_API_KEY` 仅从环境变量读取，**不入库、不进日志、不返回前端**；
2. **绝不默认复用 `LLM_API_KEY`**；未配置时上传接口返回明确错误（`embedding_not_configured`，非静默跳过）；
3. 在「我的 API 配置」页明确说明"文档向量化由平台统一配置"，并显示 Embedding 是否就绪（health check 结果）；
4. 若用户希望自带，阶段二加 B 作为可选覆盖（`users.embedding_*` 列 + `provider_for_embedding(user)`，与 `provider_for_user` 同构）。

### 5.4 错误处理映射

| 场景 | 触发 | 文档状态 | 用户提示（不伪装成功） |
|---|---|---|---|
| Key 无效 | 401/403 | failed（embed_error） | "Embedding 服务鉴权失败，请检查 EMBEDDING_API_KEY" |
| Base URL 不可用 | 网络错误/DNS | failed | "无法连接 Embedding 服务，请检查 EMBEDDING_BASE_URL" |
| 模型不存在 | 404 | failed | "Embedding 模型不存在，请检查 EMBEDDING_MODEL" |
| 服务不支持 Embedding | 404/400 且响应体含 unsupported | failed | "该服务不支持 Embedding，请更换服务商/模型" |
| 超时 | timeout | failed | "Embedding 请求超时，请稍后重试" |
| 限流 | 429 | failed（重试后仍失败） | "Embedding 服务限流，请稍后重试" |
| 维度不一致 | len != 期望/兄弟向量 | failed | "Embedding 返回维度与配置不一致（期望 X，实际 Y）" |
| 返回空向量 | [] 或空串 | failed | "Embedding 返回了空向量" |
| 返回格式错误 | 非 JSON/缺 data | failed | "Embedding 响应格式错误" |

**硬性规则**：任何错误都**不生成假向量、不用随机向量、不静默回退到关键词检索并声称 RAG 成功**；失败文档不会进入检索。检索时 query embedding 失败 → 返回明确错误（`embedding_failed`），AI 教学侧降级为"本轮未检索到资料"（不编造引用）。

---

## 6. 检索流程设计

### 6.1 步骤

```
1. 接收 query（学生当前回答/问题/追问）
2. 取当前用户：user = get_current_user() → user_id（不接受前端传 user_id）
3. 取范围上下文：course_id（必须）、可选 knowledge_point_id / chapter_id（来自当前学习会话/知识点）
4. Query Embedding：EmbeddingProvider.embed_text(query) → 失败则返回 RetrievalResult(ok=False, error=...)，不继续
5. Metadata Filtering（在 SQL / 内存查询条件里，不是检索后过滤！见 §6.2）
6. 向量相似度检索：cosine(q_vec, chunk_vec) 排序（阶段一：Python 计算 + 排序；SQLite 无向量索引）
7. Top-K 候选（K=6 可配置，最终进 prompt 的取 K_inject=3~4）
8. 阈值：score < EMBEDDING_MIN_SCORE（默认 0.25~0.35，**可调、需按模型校准**，见 §6.4）→ 丢弃
9. 去重：content_hash 相同只留最高分；相邻 chunk_index 合并展示可保留
10. 返回 RetrievedChunk 列表：{chunk_id, document_id, source(文件名), heading_path, chunk_type, snippet(≤500字), score, position}
```

### 6.2 Metadata Filtering 规则（空值处理是关键）

检索条件构造（SQL 层面）：

```
WHERE c.user_id = :user_id AND d.is_deleted = false AND d.status = 'indexed'
  AND e.model_name = :current_model AND e.dim = :current_dim
  AND (:course_id IS NULL OR c.course_id = :course_id)
  AND (:chapter_id IS NULL OR c.chapter_id IS NULL OR c.chapter_id = :chapter_id)
  AND (:kp_id IS NULL OR c.knowledge_point_id IS NULL OR c.knowledge_point_id = :kp_id)
  AND (:document_id IS NULL OR c.document_id = :document_id)
```

规则：
- **`user_id` 永远必需**（不可为 NULL/不可被前端覆盖）。
- **`course_id` 是范围限定**：AI 教学场景一定传；"全局个人资料"空查询（如个人资料库搜索）时允许 `course_id IS NULL` 表示该用户全部课程下的文档。**不与"课程范围"混淆**。
- **`chapter_id` / `knowledge_point_id` 可为 NULL 的语义**：分块没有标注所属章节/知识点（NULL）时，它属于「课程级资料」——**在限定到某章节/知识点的检索中，NULL 的分块应当被包含**（`IS NULL OR = 目标`），**不能**因为"未指定知识点"就把检索范围限制为 `NULL`（即不能 `WHERE kp_id IS NULL`）。当前会话没有知识点（`learning_sessions.knowledge_point_id` 为空）→ 只按 `course_id` 过滤，不按 kp 过滤。
- `document_id` 过滤用于"仅检索指定文档"或重建校验，普通教学不传。
- 任何过滤都在向量计算前（SQL 过滤出候选 chunk，再算相似度），避免跨用户数据进入计算。

### 6.3 混合检索分析

| 方案 | 阶段一是否做 | 理由 |
|---|---|---|
| 纯向量 | ✅ 做 | 语义检索主路径；对"换个说法的概念问题"更有效 |
| 纯关键词（现有 `KnowledgeRetriever.retrieve`） | 🔶 保留但不作为 RAG 声称 | 作为调试/字段精确匹配兜底；**不得**在 embedding 失败时悄悄用它顶替并称之为成功 |
| 向量+关键词混合 | ❌ 阶段一不做；阶段二评估 | 向量检索对**代码符号、专有名词、中文短查询**可能召回差（embedding 对精确 token 不敏感）。阶段二可做 RRF 融合：`score = w1*vec_rank + w2*kw_rank`，仅当向量和关键词都可用时启用 |

**向量检索的已知局限必须写进文档**：
- 代码/函数名/报错信息类精确查询：embedding 语义相近但字面不匹配 → 召回差；此时保留一个"关键词过滤 + 向量"的候选补丁（阶段二）。
- 中文短句、缩写（如 "TCP" 单独一个词）向量化后的区分度不稳定，TopK 可能错位。
- 文档为混合语言时 embedding 模型的语言覆盖度决定效果。

### 6.4 Top-K 与相似度阈值

- `EMBEDDING_TOP_K`（候选）= **6**（配置项）；进 prompt 的 `RETRIEVAL_INJECT_K` = **3**（按 token 预算确定，见 §7.2）。
- 阈值：**不拍脑袋给"0.75"这类看起来精确的魔数**。做法：
  - 配置项 `EMBEDDING_MIN_SCORE` 默认给一个**保守初值 0.30**，且明确标注"需按模型校准"；
  - 上线前用一组真实课程问答做**离线校准**（例如 20 条 query → 人工判断命中/未命中 → 选使"低相关不进入上下文"与"不过度丢召回"平衡的值）；
  - 阈值可按 `model_name` 分档存（`embeddings.model_name` 与配置的当前模型一致；换模型时重新校准）。
- 低相关度不进上下文：TopK 后先阈值过滤，再截断 `RETRIEVAL_INJECT_K`；最终为空 → 走"无资料"分支（§7.2 的空结果处理），不把低分片段硬塞给模型。

### 6.5 Rerank 扩展

- `RetrievalService` 内保留钩子：`reranker: Callable[[query, list[RetrievedChunk]], list[RetrievedChunk]] | None = None`；默认无（score 不变）。
- 阶段二/三接入（如 bge-reranker 或 LLM listwise）时：实现 `Reranker` 接口，`retrieve()` 结果先向量 TopK（K=20）→ rerank → 取 top 3~4 → 阈值。**不改调用方签名**（`RetrievalService.search(...) -> RetrievalResult` 保持稳定）。

---

## 7. AI Tutor 与 LangGraph 集成

### 7.1 工作流设计（在现有 TutorService 上最小改动）

现有问答主链（`backend/app/services/tutor_service.py::handle_answer`，约 line 358 起）：
`_context(session)` → `analyze_answer_node` → `decide_strategy_node` → `_produce_reply(...)` → `_llm_feedback(...)` → 下一题 `ask_question/pick_question` → 落库 message/evidence/mastery。

**阶段一：检索放在 `_produce_reply` 的入口处**（不重排整个 handle_answer）：

```
handle_answer:
  session -> _context(session) -> kp/course
  analysis = analyze_answer_node(...)          (现有)
  decision = decide_strategy_node(...)         (现有)
  → 【新增】retrieved = await retrieval_service.search(query=学生本轮输入 + 知识点标题/摘要, user=session.user_id,
                                                         course_id=session.course_id,
                                                         knowledge_point_id=session.knowledge_point_id)
  → 【新增】retrieval_block = build_retrieval_context(retrieved)   # 无命中 → 空串
  → _produce_reply(..., retrieval_block=retrieval_block, retrieved=retrieved)
      _llm_feedback / _explanation_text / request_hint 的 prompt 中注入 retrieval_block
  → reply_msg.meta["citations"] = validate_sources(retrieved, used_in_prompt=retrieved[:K])
  → 现有 mastery/evidence 存档不变
```

**节点设计：不要求把 LangGraph 重写成检索图**。建议：
- `retrieve_knowledge`：**抽成纯函数/独立方法**（如 `TutorService.retrieve_for_turn(session, query) -> RetrievalResult`），`_produce_reply` 和未来的 LangGraph 节点共用；
- `build_retrieval_context`：纯函数，输入 `list[RetrievedChunk]` 输出 prompt 片段字符串（带编号 [1][2]）；无命中输出空串；
- `validate_sources`：纯函数，过滤 `citations` 只保留 `chunk_id ∈ 本轮检索结果` 且来源文档归属当前 `user_id`（防模型幻觉出假引用）。
- 未来若迁移到 LangGraph：在 `build_tutor_graph()` 的 `plan_question → decide_strategy` 间插入 `retrieve_knowledge` 节点即可复用上述函数，**不改设计**（属于阶段三，阶段一不做）。

### 7.2 上下文注入（区分四类信息）

| 信息的类型 | 现状来源 | 注入方式 | RAG 后 |
|---|---|---|---|
| 当前对话上下文 | `recent_messages`（`HISTORY_WINDOW=12`，取最近 6 条进 context） | `build_tutor_context` 的 `## 最近对话` | 不变 |
| 当前知识点信息 | `kp.title/summary/content/learning_objective`（`kp.content[:4000]` 截断） | `build_tutor_context` 的「当前学习情境」+「课程材料（仅可作为教学依据）」 | 保留为"知识点自带材料"；**新增「检索到的文档资料」块**，两者明确分头 |
| 用户学习历史 | `mastery` 五维、`misconception_history`（evidence）、答题数/提示等级 | `build_tutor_context` 的 `学生当前掌握情况` | 不变 |
| RAG 检索资料 | 新增 `retrieval_block` | 注入 `FOLLOWUP_SYSTEM` 的 `{material}` 之后，单独一节：`## 检索到的学习资料（本轮）\n[1] 来源：文件名 · 标题路径\n片段…\n[2] …`；**前缀编号与 citations 对应** | — |

Token 预算：`_llm_feedback` 目前 `max_tokens=600`（回复），prompt 侧现有 `kp.content[:4000]`；给检索块预留 **≤ 1500 字符**（3 条 × 500 字 snippet），超出按分数截断；`citations` 与**实际注入 prompt 的条目**一一对应（被截掉的条目不进 citations）。
- 提示词文案：在 `TEACHER_SYSTEM` 增加约束「若本轮提供了检索资料，优先基于资料回答，并在用到时引用 [1] 形式；**没有检索资料时必须明说"当前没有检索到你的资料"**，不得编造资料内容」。保留现有"必须基于给出的课程材料"。
- 检索结果为空时：`retrieval_block = ""`，并在 prompt 中加入一行「本轮未检索到与问题相关的用户资料（不代表课程知识点内容不存在）」；`meta.citations = []`；前端显示"未检索到相关资料"提示，**不显示引用**。

### 7.3 引用来源与定位

`Message.meta`（现有 JSON 列，`messages.meta`）新增：

```json
"citations": [
  {"chunk_id": "...", "document_id": "...", "source": "note.md", "heading_path": "数组 > 排序", "snippet": "…", "score": 0.71}
]
```

- 仅放入 `validate_sources` 通过的条目（必须是本轮 `retrieved` 里的）；`score` 可展示为"相关度"。
- 前端 `Workbench` 消息气泡下渲染引用列表；点击 → 后续可打开文档（`GET /api/documents/{id}` 返回 chunks 可按 `source_position` 定位；**页码仅 PDF 才有，阶段一不支持 PDF，所以定位到"文档 + 标题路径 + 片段"**，不承诺页码）。
- 评价/报告：`ReportOut` 可附"本轮引用的资料清单"（阶段二可选）。

### 7.4 需要修改的现有文件（代码影响清单）

| 文件 | 改动 | 影响面 |
|---|---|---|
| `backend/app/services/tutor_service.py` | `_produce_reply` 增加 `retrieval_block/retrieved` 参数；`_llm_feedback` / `_explanation_text` / `request_hint` prompt 注入检索块；写 `meta["citations"]`；`self.knowledge` 替换为 `RetrievalService` | 中：只加参数与提示块，不改判定/决策逻辑 |
| `backend/app/agents/prompts.py` | `build_tutor_context` 加 `retrieval_block` 段；`TEACHER_SYSTEM` 加引用/无资料约束 | 低 |
| `backend/app/agents/workflow.py` | 新增纯函数 `build_retrieval_context()`、`validate_sources()`（可放 `knowledge/` 下模块）；`TutorContext` 增加 `retrieved` 可选字段 | 低 |
| `backend/app/knowledge/*` | 新 `parsers.py`、`chunking.py`、`retrieval_service.py`；`retriever.py` 保留旧接口（`secure_chunk`/`retrieve`）兼容旧测试 | 新增为主 |
| `backend/app/models/knowledge.py`（新）+ `models/__init__.py` 注册 + 新 Alembic 迁移（head=`3a9d2e4f6b21`） | 三张表 + 索引 | 新表，不影响现有表 |
| `backend/app/api/routes_rag.py` | 被新 `routes_documents.py` 取代/重定向；`_documents` 内存字典下线（或保留兼容路径） | 需更新 `tests/test_rag.py` 中旧接口断言；该文件本次之前刚做过隔离修复（按 `(course_id, user.id)` 存分块 + 课程可见性校验），迁移时这部分行为要保留到新接口 |
| `backend/app/services/embedding_provider.py`（新） | 见 §5 | 新文件 |
| `backend/app/schemas/learning.py` | `MessageOut` 增加 `citations: list[Citation] | None` | 向后兼容（可选字段） |
| `backend/app/core/config.py` / `.env.example` | 新增 embedding 配置项 | 配置默认值确保旧部署不报错 |
| `frontend/src/pages/CourseDetail.tsx`（+ 新 `DocumentsPanel`） | 上传/列表/状态/删除/重试 | 新 UI 区块 |
| `frontend/src/pages/Workbench.tsx` | 消息引用渲染、"未检索到资料"提示 | 小 |
| `frontend/src/services/learning.ts` | 新增 `documentService`、`ChunkCitation` 类型 | 小 |
| `backend/tests/test_rag.py` | 保留现有用例（提取/分块/隔离）并扩展：上传→解析→embedding→检索闭环、空结果、embedding 失败不落库、跨用户隔离、中文/代码查询 | 测试 |

---

## 8. API 变更清单（新增路由，不改现有业务端点）

| 端点 | 方法 | 请求 | 响应 | 说明 |
|---|---|---|---|---|
| `/api/documents/upload` | POST | multipart `file`, `course_id`, 可选 `knowledge_point_id` | 202 `DocumentOut` | 替代 `routes_rag.py` 的内存上传；`.pdf` 阶段一明确拒绝 |
| `/api/documents` | GET | `course_id` 查询参数（必填） | `list[DocumentOut]` | 只返回 `user_id == 当前用户` 的文档 |
| `/api/documents/{id}` | GET | — | `DocumentOut` + `chunks` 摘要（可选 `include_chunks`） | 非本人 → 404 |
| `/api/documents/{id}` | DELETE | — | 200 | 软删文档 + 硬删 chunks/embeddings + 删原文件 |
| `/api/documents/{id}/reindex` | POST | `scope=all|parse|embedding` | 202 `DocumentOut` | 重建索引 |
| `/api/documents/reindex-all` | POST | — | `{queued: n}` | 仅当前用户文档；模型切换时用 |
| `/api/retrieval/search` | POST/GET | `{query, course_id, knowledge_point_id?, chapter_id?, top_k?}` | `{results: [...], ok: bool, error?: ...}` | 调试/前端预览用；与 AI 教学共用 `RetrievalService` |
| `/api/auth/embedding`（阶段二，若采用 B） | GET/PUT/DELETE | — | 状态/测试连接 | 与 `/api/auth/llm` 同构（见 §5.3） |

- 现有 `routes_rag.py` 的 `/api/knowledge/upload`、`/api/knowledge/search`：迁移期保留但标记 deprecated；**检索结果不进入 AI 之前，不得在 UI 宣传"已支持 RAG"**。
- 响应 DTO（新增，放 `app/schemas/knowledge.py`）：

```python
class DocumentOut(BaseModel):
    id: str; filename: str; course_id: str; knowledge_point_id: str | None
    file_size: int; status: str  # uploaded/parsing/parsed/embedding/indexed/failed
    parse_error: str | None; embed_error: str | None
    embedding_model: str | None; embedding_dim: int | None
    chunk_count: int = 0; created_at: datetime

class RetrievedChunkOut(BaseModel):
    chunk_id: str; document_id: str; source: str; heading_path: str
    chunk_type: str; snippet: str; score: float; position: dict
```

- **检索接口的错误语义**（与 LLM 强制校验保持一致，绝不伪装成功）：

| 情况 | HTTP / code | 说明 |
|---|---|---|
| 用户未配置/未通过 Embedding（采用 B 时） | 402 `embedding_not_configured` | 与 `llm_not_configured` 同构 |
| Embedding API 调用失败 | 422 `embedding_failed`（并带 `error_kind`） | 不返回空结果伪装成功 |
| 检索无命中 | 200，`{"results": [], "message": "未检索到相关资料"}` | 明确空结果，不编造 |
| 文档未索引完成 | 400 `document_not_indexed` | 上传成功 ≠ 可检索 |

---

## 9. 分阶段实施计划

### 阶段一（MVP：可用的真实向量 RAG，不含 PDF/OCR/混合/Rerank）

1. 新增 `app/models/knowledge.py` 三张表 + Alembic 迁移（新 revision，`down_revision='3a9d2e4f6b21'`，即当前 head）。
2. 新增解析器 `parsers.py`（TXT strict / MD 用 markdown-it-py / DOCX 用 python-docx）+ 统一 `NormalizedDocument`。
3. 新增结构化分块 `chunking.py`（heading_path / paragraph / table / code），保留 `secure_chunk` 兼容。
4. 新增 `embedding_provider.py` + 配置项 + `health-check`。
5. 新增 `routes_documents.py`（上传/列表/删除/重建）+ 后台处理（解析→分块→embedding→写库）。
6. 新增 `retrieval_service.py`（query embedding → metadata filtering → cosine TopK → 阈值 → 返回带来源）。
7. `tutor_service.py` 的 `_produce_reply` 接入检索 + prompt 注入 + `meta.citations`；`validate_sources`。
8. 前端：CourseDetail 文档面板（上传/状态/删除/重试）；Workbench 引用展示与"未检索到资料"提示。
9. 测试：`tests/test_rag.py` 扩为完整闭环（见 §7.4）。

**阶段一明确不做**：PDF/OCR/PPTX/XLSX、混合检索、Rerank、语义分块、多路召回、用户自带 Embedding（用平台统一 key）、LangGraph 全流程重构。

### 阶段二（增强）

- 混合检索（向量 + 现有子串关键词 RRF 融合），仅当两者都可用时启用；代码符号类查询的精确匹配补丁。
- 用户自带 Embedding Key（`/api/auth/embedding` + `users.embedding_*`，与 LLM 同构的 402 强制校验）。
- Embedding 模型切换自动重建 + 批量重建任务的持久化重试（简单任务表或用现有 SQLite 记录失败文档）。
- 相似度阈值按模型分档配置与离线校准脚本。
- 报告/评价引用。

### 阶段三（扩展）

- PDF 解析（`pymupdf` 已有；仅文本层，页码入 `source_position.page`）、扫描件/OCR 暂缓。
- Rerank 接口接入。
- PostgreSQL 迁移评估（`pgvector` + HNSW），向量列类型切换与重算。
- LangGraph 全流程编排（把 `retrieve_knowledge` 等纯函数挂回图）。

---

## 10. 风险与不做什么（边界重申）

- **不做**：不引入 LangChain（现有 LangGraph 已足够，且项目无该依赖）；不引入 Chroma/FAISS（SQLite + numpy 够用）；不换前端框架；不重写认证与 LLM 配置；不删除 `routes_rag.py` 旧接口（先标记 deprecated + 兼容测试）。
- **必须坚持**：Embedding 失败 → 文档 failed，绝不生成假向量/静默回退并声称 RAG 成功；检索为空 → 明确空结果且不伪造引用；`user_id` 是所有文档/分块/向量检索的硬过滤条件；`EMBEDDING_API_KEY` 不入库不进日志不回前端，且不复用 `LLM_API_KEY`。
- **已知取舍**：阶段一用 SQLite 存 BLOB 向量、暴力余弦排序——单用户 1 万 chunk 以内可接受（约 1 万×1536 浮点 × 4B ≈ 60MB，单次查询 ~几十 ms 级）；超过再迁 pgvector。
- **对既有测试的影响**：`tests/test_rag.py` 里旧 `/api/knowledge/*` 路由的断言需随 `routes_rag` 下线/重定向调整；其余测试不受影响（新表不影响旧表结构）。
- **前置依赖决策（需你确认后再进入实施）**：
  1. Embedding Key 方案 A（平台统一，推荐阶段一）还是 B（用户自带）？
  2. Embedding 服务/模型选择（如 OpenAI `text-embedding-3-small`、硅基流动 BGE、DashScope text-embedding-v3 等——需支持 OpenAI 兼容 `/embeddings` 接口）。
  3. 文档是否只允许绑定当前用户自己的课程（公开课程是否允许个人上传资料仅供自己检索？设计中默认"个人上传资料永远只进个人检索，与课程公开性无关"）。
