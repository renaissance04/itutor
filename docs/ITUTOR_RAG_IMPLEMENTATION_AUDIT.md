# ITUTOR_RAG_IMPLEMENTATION_AUDIT — Phase 0 现状核查

> 核查日期：2026-12-30 ・ 范围：`itutor/backend`、`itutor/frontend`、`itutor/backend/alembic`、`itutor/backend/tests`
> 结论：**无重大架构阻塞**。现有 SQLite 单库 + FastAPI 单体可承载第一阶段方案；认证与 `user_id` 体系可直接用于个人资料隔离；Embedding 采用平台统一配置（由部署方提供 OpenAI 兼容 `/embeddings` 服务）。未发现需要破坏现有业务功能的冲突。

---

## 1. 数据库与迁移

| 项 | 实际 | 证据 |
|---|---|---|
| 当前数据库类型 | **SQLite**（`sqlite+aiosqlite:///./itutor_dev.db`）；`settings.is_sqlite` 为真；应用启动时 SQLite 走 `Base.metadata.create_all` | `app/core/config.py:26`、`app/core/database.py`、`app/main.py:37-41` |
| 实际表 | 17 张：`answer_evaluations, chapters, courses, evaluation_rubrics, knowledge_mastery, knowledge_points, learning_evidence, learning_reports, learning_sessions, learning_tasks, mastery_history, messages, model_usage_logs, questions, roles, user_learning_preferences, users` — **无 documents / document_chunks / embeddings** | sqlite 实测 |
| Alembic 迁移链 | `48d15d00bbb1` → `7c1f2a9b3d10` → `3a9d2e4f6b21`（head）。新迁移 `down_revision` 指向 `3a9d2e4f6b21`。**dev 库无 `alembic_version` 行**（历史手工建库），Phase 1 需补建版本表或让迁移幂等（`_existing_columns` 风格，见 `3a9d2e4f6b21`） | `alembic/versions/` |
| 模型基类 | `BaseModel` = `IdMixin`(uuid str36 PK) + `TimestampMixin`(created_at/updated_at) + `SoftDeleteMixin`(is_deleted/deleted_at) | `app/models/base.py` |
| 表命名/风格 | 复合索引、`index=True`、`String(36)` 外键、`JSON` 列（如 `messages.meta`） | `app/models/learning.py` |

## 2. 认证与用户隔离体系

| 项 | 实际 | 证据 |
|---|---|---|
| 认证 | JWT（`decode_access_token`），`get_current_user` 依赖返回 `User`，`user.id` 稳定可用 | `app/api/deps.py:19`、`app/core/security.py` |
| 角色体系 | 单一学习者角色（无教师/班级）；`users.role` | `app/models/user.py` |
| 课程归属 | `courses.owner_teacher_id`（个人学习者创建时即 owner）；`courses.published` 公开课程所有人可见，草稿仅 owner 可见（`CourseService.list_courses`、`routes_rag._course_visible_to`） | `app/services/course_service.py`、`routes_rag.py:21` |
| 个人资料隔离现状 | `routes_rag.py` 已按 `(course_id, user.id)` 存内存分块并校验课程可见性；但**仍无持久化、无 user_id 级向量/文档表** | `routes_rag.py` |

> 结论：个人资料隔离可直接用 `get_current_user().id` + `documents.user_id` 实现，**无需**数据库级 RLS（SQLite 单连接角色场景下无意义）；现有 JWT 体系无需修改。

## 3. 现有 RAG 代码（将被替换/替换后下线）

| 文件 | 现状 | 处置 |
|---|---|---|
| `app/knowledge/retriever.py` | `Chunk` dataclass、`KnowledgeRetriever.secure_chunk`（400/60 固定切片）、`retrieve`（词法子串命中率）、`extract_text`（TXT/MD/DOCX 正则/fitz PDF） | 保留旧函数做兼容（`tests/test_rag.py` 现有断言），新流程用 `knowledge/parsers.py` + `knowledge/chunking.py` |
| `app/knowledge/service.py` | `CourseKnowledgeService.collect_teaching/for_teaching/for_evaluation`（只有定义，**无调用点**） | 保留；Tutor 集成改用新 `RetrievalService` |
| `app/api/routes_rag.py` | `POST /api/knowledge/upload`、`GET /api/knowledge/search`，内存 `_documents` | 重新实现为 302 兼容层或保留 deprecated（见 §5 兼容性） |
| `app/core/config.py:47-50` | 预留 `embedding_model/embedding_api_key/embedding_base_url`，**零引用** | 扩展为完整 Embedding 配置（追加 `embedding_dimensions/timeout/max_retries/min_score/top_k` 等） |
| `pyproject.toml` | 未声明 `python-docx`、`markdown-it-py`、`numpy`（环境已安装） | Phase 1/2 加入依赖声明；不引入 LangChain/Chroma/FAISS |

## 4. 现有教学流程（TutorService / LangGraph）

- `TutorService.__init__` 有 `self.knowledge = CourseKnowledgeService()`（**未被使用**）。
- `handle_answer(session, content, provider)`：`_context` → 规则分析 `analyze_answer` → `analyze_answer_node`(LLM) → `decide_strategy_node`(LLM) → `_produce_reply(...)` → `_llm_feedback`（`TEACHER_SYSTEM + FOLLOWUP_SYSTEM.replace("{material}", context_text)` 调 LLM）→ 下一步 `ask_question` → 落库 message/evidence/mastery。
- 其他 LLM 入口：`ask_question`（LLM 生成题目，两种分支）、`_explanation_text`（EXPLAIN_CONCEPT）、`request_hint`、`regenerate_last`、`pick_question/_pick_question_for`（LLM 生成题）。
- `build_tutor_context`（`app/agents/prompts.py:17`）：`## 课程材料（仅可作为教学依据）` 只有 `kp.content[:4000]`；无检索块。
- `Message` 已有 `meta: JSON`（`app/models/learning.py`），适合存 `citations`（不新建关联表，`MessageOut.meta` 已有）。
- `LangGraph`：`app/agents/workflow.py` 的 `build_tutor_graph()` 仅 3 节点（`plan_question → decide_strategy → generate_reply`），**实际问答不经过图**。Phase 4 在 `TutorService` 直接插入检索（最小改造）；新增的 `build_retrieval_context` / `validate_sources` / `retrieve_knowledge` 写成纯函数/方法，可被 `build_tutor_graph()` 将来复用。

## 5. 前端现状

| 文件 | 现状 | 需要改 |
|---|---|---|
| `frontend/src/pages/CourseDetail.tsx` | 课程章节/知识点管理；无文档上传 UI | 新增文档管理面板（上传 TXT/MD/DOCX、列表、状态、删除、重建） |
| `frontend/src/pages/Workbench.tsx` + `features/workbench/MessageBubble.tsx` | 对话消息气泡、`meta` 透传 | 渲染 `meta.citations`（文件名/标题路径/片段/展开），点击定位 |
| `frontend/src/types/api.ts` | `Message.meta?: Record<string, any>`（透传，无需改类型即可携带） | 增加 `Citation` 类型、`Document` 类型 |
| `frontend/src/services/learning.ts` | `api.get/post(...)` 已有；**无 multipart 上传辅助** | 增加 `documentService`（用 `fetch` + FormData）与 `retrievalService` |
| `frontend/src/pages/ApiSettings.tsx` | 我的 LLM API 配置页 | 可选加"平台文档向量化服务"状态说明（Embedding 由平台统一） |

## 6. 现有测试

- `backend/tests/`：`conftest.py`（MockProvider 注入 `ModelProvider` + 自动为测试账号配置验证 LLM Key）、`test_api_flow.py`、`test_evaluators.py`、`test_rag.py`（15 个，覆盖旧 `extract_text` / `secure_chunk` / `retrieve` / `/api/knowledge/*` 隔离）。
- 全部通过 32+15 项（Phase 0 复核时 `test_rag.py` 中 `test_chunks_cover_full_text_without_text_loss` 一次失败——定位窗口问题，见下）。
- **兼容性注意**：新流程若替换 `routes_rag.py`，`tests/test_rag.py` 中旧 `/api/knowledge/*` 断言需要保留兼容（旧接口仍返回 200）或迁移到新接口测试。
- 测试环境：`tests/conftest.py` 顶部在 import app 前设置 `DATABASE_URL`、`LLM_API_KEY` 等环境变量；需要为 Embedding 增加测试 Mock/fixture（`EMBEDDING_*` 配置 + Mock EmbeddingProvider）。

## 7. 需要修改 / 新增的位置（Phase 1-5 总览）

新增（后端）：
- `app/models/knowledge.py` — `Document`, `DocumentChunk`, `Embedding` 模型
- `app/knowledge/parsers.py` — TXT/MD/DOCX Parser + `NormalizedDocument`
- `app/knowledge/chunking.py` — 结构化分块
- `app/services/embedding_provider.py` — Embedding Provider（OpenAI 兼容）
- `app/knowledge/vector_store.py` — `VectorStore` 接口 + SQLite BLOB + numpy 余弦实现
- `app/knowledge/retrieval_service.py` — 检索服务（range/filter/threshold）
- `app/services/document_service.py` — 上传/解析/分块/embedding/状态机/重建/删除
- `app/api/routes_documents.py` — 文档 API
- `app/schemas/knowledge.py` — DTO
- `alembic/versions/<new>_rag_documents.py` — 三张表 + 索引

修改（后端）：
- `app/core/config.py`、`.env.example` — embedding 配置
- `app/main.py` — 注册新路由
- `app/models/__init__.py` — 注册新模型
- `app/services/tutor_service.py` — `_produce_reply` 接入检索、`citations` 写入 `meta`、prompt 注入
- `app/agents/prompts.py` — `build_tutor_context` 增加检索块；引用/无资料/错误约束
- `app/services/course_service.py` —（可选）课程/知识点删除时级联清理文档（或文档保留但不可检索）
- `pyproject.toml` — 声明 `python-docx`、`markdown-it-py`、`numpy`

修改（前端）：
- `types/api.ts`、`services/learning.ts`（或新 `services/documents.ts`）
- `pages/CourseDetail.tsx`（文档面板插入）、`features/workbench/MessageBubble.tsx`（引用展示）、`pages/Workbench.tsx`（若需引用跳转/高亮）

## 8. 兼容性与风险清单

1. **旧 `routes_rag.py` 接口**：保留 `/api/knowledge/*` 不破坏旧测试，标注 deprecated；新接口为 `/api/documents/*`、`/api/retrieval/search`。
2. **嵌入维度**：SQLite BLOB 存 FLOAT32，不依赖列类型维度；维度校验在 Provider 侧与写入时做；换模型 → 重新 embedding（旧向量带 `model` 字段，检索强制 `model == current`）。
3. **dev 库无 alembic_version**：迁移文件需幂等（先 `CREATE TABLE IF NOT EXISTS` / 检查列存在）或首次运行建表；应用启动 SQLite 时 `create_all` 也会建新表。两者都保证可重复执行。
4. **测试中 Embedding**：真实调用需要 `EMBEDDING_*` 配置；测试使用注入的 Mock EmbeddingProvider（确定性向量，按关键词/哈希映射），不调用外部 API。真实端到端需部署方提供 `EMBEDDING_API_KEY/BASE_URL/MODEL`。
5. **Tutor 流程非图化**：只改 `TutorService`，不动 `handle_answer` 结构；检索失败/无命中走明确分支，不抛错阻断教学（除非 Embedding 未配置——按"区分系统错误 vs 正常无命中"处理：embedding 未配置/失败 → 记录状态 `retrieval.status` 并在 prompt 中说明"检索不可用"，继续教学；不伪造引用）。
6. **`test_rag.py` 分块覆盖用例**：Phase 1 重写分块后需保证新 `chunking` 通过严格不变量测试；旧 `secure_chunk` 保持原样以通过旧断言。

## 9. Phase 1 启动决定

无阻塞。按方案推进 Phase 1（文档管理 + 结构化解析 + 迁移），随后 Phase 2/3/4/5。

---

## 11. Phase 1–5 实施记录（2026-12-31）

按 `RAG2_DESIGN.md` 分阶段完成了 RAG 2.0 闭环实现；所有历史测试与新增测试通过（后端 `python -m pytest -q` → **93 passed**；前端 `npx tsc --noEmit` 通过、`vite build` 成功）。

### Phase 1 文档管理与结构化解析
- 新增 `backend/app/models/knowledge.py`：`documents` / `document_chunks` / `embeddings` 三表（`user_id` 首键、`(user_id, course_id, sha256)` 唯一、外键级联、索引）。
- 新增 Alembic 迁移 `8c4e1b7a2d90_rag_documents_and_vectors.py`（`down_revision='3a9d2e4f6b21'`，幂等：新库 `alembic upgrade head` 全链路实测通过；开发库 `itutor_dev.db` 已幂等建表共 20 张表，旧数据未动）。
- 新增 `backend/app/knowledge/parsers.py`：TXT 严格 UTF-8、Markdown（markdown-it-py token 流，整表合并为一个 table block）、DOCX（python-docx 按 body 顺序解析标题/段落/表格）；PDF/PPTX 等以 `ParseError("仅支持 TXT / Markdown / DOCX 三种文件格式")` 明确拒绝。
- 新增 `backend/app/knowledge/chunking.py`：按 `heading_path` 合并段落（`CHUNK_MAX_CHARS=1200`）；code/table/list/quote 独立保留不混合；超长段落二次切分（句末优先、块内 overlap 80、全文覆盖无丢字，测试验证）；超长表格按行切分并重复表头；超长代码按行切分不破坏缩进；同文档重复块去重；`chunk_type / heading_path / source_position / paragraph_index / content_hash / embed_text` 全字段输出。
- 新增 `backend/app/knowledge/document_service.py`：状态机 `uploaded→parsing→parsed→indexing→ready`；失败 `failed + error_message`（解析失败不进入 embedding；embedding 失败**不写任何 chunk/embedding 行**）；同内容重复上传幂等返回已有记录；`failed` 文档重传或 reindex 原地重试；删除=软删+硬删 chunks/embeddings+删原文件；reindex 支持 `all/parse/embedding`。
- 新增 `backend/app/api/routes_documents.py`：`POST /api/documents/upload`、`GET /api/documents?course_id=`、`GET /api/documents/status`（仅 configured/model，不含密钥）、`GET /api/documents/{id}?include_chunks=`、`DELETE /api/documents/{id}`、`POST /api/documents/{id}/reindex?scope=`、`POST /api/documents/reindex-all`（后台任务）。他人文档一律 404。
- 旧 `routes_rag.py` 保留为 deprecated 兼容（旧测试仍通过）；`pyproject.toml` 声明 `python-docx / markdown-it-py / numpy`。

### Phase 2 Embedding Provider 与向量存储
- 新增 `backend/app/services/embedding_provider.py`：httpx OpenAI 兼容 `/embeddings`；配置仅来自 `EMBEDDING_*`（**不复用 LLM_API_KEY**，不入库/不进日志/不回前端）；批量分片 ≤32（任一片失败整体失败，不写半截）；错误分类 `not_configured / auth / quota / model_not_found / unsupported / timeout / network / bad_response / dim_mismatch / empty`；`_validate_vectors` 校验条数/维度/空向量/NaN。
- 新增 `backend/app/knowledge/vector_store.py`：`VectorFilter` + `SqliteVectorStore`（little-endian float32 BLOB + numpy cosine，SQL 前置过滤后再算向量）；`user_id` 永远必带，`course_id/document_id/knowledge_point_id/chapter_id`（知识点/章节过滤为 `IS NULL OR = 目标` 语义）。
- 配置项：`EMBEDDING_DIMENSIONS/TIMEOUT/MAX_RETRIES/BATCH_SIZE/MAX_INPUT_CHARS/TOP_K/MIN_SCORE`、`RETRIEVAL_MAX_INJECTED/CHARS`、`CHUNK_MAX_CHARS` 已加入 `config.py` 与 `.env.example`。**当前 `.env` 未配置 `EMBEDDING_API_KEY/BASE_URL`，上传/检索会返回 402 `embedding_not_configured`（不静默降级）。**

### Phase 3 RAG 检索
- 新增 `backend/app/knowledge/retrieval_service.py`：`RetrievalService.search`（query embedding → SQL 过滤 → cosine TopK → min_score 阈值 → content_hash 去重 → `RetrievedChunk`）；空结果 `results: []` + `message="未检索到相关资料"`；Embedding 失败抛显式错误；`Reranker` 扩展点；纯函数 `build_retrieval_block`（编号 [1][2]…、≤3 条 ≤1500 字符）与 `validate_sources`（只保留本轮命中且归属校验）。
- 新增 `backend/app/api/routes_retrieval.py`：`POST/GET /api/retrieval/search`；错误语义：402 `embedding_not_configured`、422 `embedding_failed`（带 `error_kind`）、403 不可见课程、200 空结果明确 `message`。
- 检索范围仅 `status=ready` 且未删除文档；失败/删除文档不进检索。

### Phase 4 AI Tutor 集成
- `app/agents/prompts.py`：`build_tutor_context(..., retrieval_block)` 增加「检索到的学习资料（本轮）」段；`TEACHER_SYSTEM` 增加引用 `[n]` 与"无资料不得编造来源"约束；`FOLLOWUP + {material}` 后追加引用规则。
- `app/services/tutor_service.py`：`_produce_reply` 入口基于知识点+题目+学生回答检索并注入；`_llm_feedback` / `_explanation_text` / `request_hint` / `regenerate_last` 均注入检索块；`Message.meta` 写入 `citations`（经 `validate_sources`）与 `retrieval`（`ok/count/message/error_kind`）；**检索失败时教学不中断，但 `retrieval.ok=false`、`citations=[]`（不伪造引用）**。
- 仅从当前用户自己的文档取引用（他人文档测试验证 `citations=[]`）。

### Phase 5 前端与完整测试
- `frontend/src/services/api.ts`：`api.upload`（multipart，自动不带 JSON Content-Type）；`types/api.ts` 新增 `Citation / RetrievalMeta / DocumentItem / DocumentDetail / RetrievedChunk / EmbeddingServiceStatus`；`services/learning.ts` 新增 `documentService`、`retrievalService`。
- 新增 `frontend/src/features/documents/DocumentsPanel.tsx`（上传 TXT/MD/DOCX、状态 Badge、失败错误与重试、删除、重建、Embedding 未配置提示），接入 `pages/CourseDetail.tsx`；`ApiSettings.tsx` 增加「学习资料向量化（平台统一配置）」状态卡。
- `features/workbench/MessageBubble.tsx`：引用折叠列表（来源/标题路径/片段/score）、无命中提示「未检索到相关资料（无引用）」、检索失败提示（不伪装）；`Workbench.tsx` 现有 `toChatItem` 已透传 `meta`，无需改动。
- 测试：新增 `tests/test_knowledge_documents.py`（18）、`tests/test_rag_retrieval.py`（22）、`tests/test_rag_tutor_integration.py`（6）；`tests/conftest.py` 增加 autouse `MockEmbeddingProvider`（64 维确定性大模型替身，可注入失败/未配置）；修复旧 `test_rag.py::test_chunks_cover_full_text_without_text_loss`（断言改为在 `cursor-60` 窗口内取最早匹配，原用例因 `"-200"` 窗口误取偏移位置而失败，分块实现本身无丢字）。

### 兼容性与已知事项
- 所有既有接口与测试未破坏（旧 `/api/knowledge/*` 仍 200，仅标注 deprecated）；未改认证、LLM 配置、评价与决策逻辑。
- 本地运行需真实使用 RAG 时：在 `backend/.env` 配置 `EMBEDDING_API_KEY / EMBEDDING_BASE_URL / EMBEDDING_MODEL`，重启后端；未配置时上传与检索均显式 402，不会静默降级。
- `EMBEDDING_MIN_SCORE=0.30` 为初始值，需按所选 Embedding 模型校准（阶段二）。
- 阶段一明确不做：PDF/OCR/PPTX/XLSX、混合检索、Rerank、语义分块、用户自带 Embedding Key、pgvector。

## 12. 真实嵌入服务实测记录（2026-12-31）

> 背景：本机无法访问外部 Embedding API（OpenAI 000 / DeepSeek 401 / 硅基流动 401 / DashScope 401），故在项目内搭建**本地 OpenAI 兼容嵌入服务**，用真实模型完成 RAG 2.0 全链路实测，而非仅依赖 Mock。

### 12.1 本地嵌入服务
- 模型：`BAAI/bge-small-zh-v1.5`（ONNX 量化版 `model_quantized.onnx`，24 MB，512 维，CPU 推理），依赖 `onnxruntime`（已装）。文件位于 `backend/local_embedding/model/`（模型权重未入库，可重新下载）。
- 服务脚本：`backend/scripts/local_embedding_server.py`（FastAPI 实现 `POST /v1/embeddings`、`GET /v1/models`、`GET /health`；CLS pooling + L2 归一化；WordPiece 分词直接解析 `tokenizer.json`；单条短文本 query 自动加 BGE 检索指令 `为这个句子生成表示以用于检索相关文章：`，批量/长段落文档不加）。
- 配置：`backend/.env` 写入 `EMBEDDING_MODEL=bge-small-zh-v1.5`、`EMBEDDING_API_KEY=local-dev-key`（本地占位值，独立于 LLM Key）、`EMBEDDING_BASE_URL=http://127.0.0.1:8099/v1`、`EMBEDDING_DIMENSIONS=512`、`EMBEDDING_MIN_SCORE=0.45`。
- 启动：`cd backend && python scripts/local_embedding_server.py --port 8099`（`/health` 返回 `{"status":"ok","model":"bge-small-zh-v1.5","dim":512}`）。

### 12.2 阈值校准
实测（512 维，无指令文档 / 有指令短查询）：相关文档相似度约 0.52~0.83，无关文档约 0.20~0.43（如「番茄炒蛋怎么做」无关最高 0.28；「今天天气怎么样」最高 0.28）；**`EMBEDDING_MIN_SCORE=0.45`** 在相关/无关间留有安全边界。

### 12.3 真实链路实测（dev 库，实测后临时数据已清理）
- 上传：`.md`（5 chunk，list/code 独立分块）、`.docx`（2 chunk）、另一 `.md`（课程级不留知识点）均 `status=ready`，`embedding_model=bge-small-zh-v1.5`、`embedding_dimensions=512`，`documents/document_chunks/embeddings` 均有真实行。
- 检索：`POST /api/retrieval/search` 命中 top1 `0.626`（`python_note.md`「Python 学习笔记 > 函数参数传递机制」）、`0.597`、`0.542`；按课程范围过滤只命中该课程；无关查询返回 `200 + results=[] + message="未检索到相关资料"`（不伪造）。
- 隔离：student2 检索不到 student1 文档；直接 `GET /api/documents/{他人doc}` → 404。
- AI Tutor：新建账号 + 临时验收用 OpenAI 兼容 mock LLM（`verified` 后），真实走 `answer/hint/regenerate/chat/stream`：`reply.meta` 含 `retrieval={"ok":true,"count":5}` 与 5 条真实 `citations`（`chunk_id/document_id/source/heading_path/snippet/score/position`），模型回复确实按 `[1]` 引用注入的「检索到的学习资料（本轮）」；消息 `meta` 已持久化。
- 重建索引：`PATCH` 重建 `scope=embedding` 前后 `chunks=5`、`embeddings=5` 不变；`POST /api/documents/reindex-all` 返回 `queued=1` 并成功；重复上传同文件幂等返回同一 `id`；上传 `.pdf` 返回 `422 validation_error`「仅支持 TXT / Markdown / DOCX 三种文件格式（阶段一不支持 PDF）」。
- 前端：`vite` 启动（5173）经代理可访问 `/api/documents/status` 返回 `{"configured":true,"model":"bge-small-zh-v1.5","dimensions":512}`；浏览器登录 student1 进入课程详情可渲染「上传资料」入口。
- 测试套件：`python -m pytest -q` → **93 passed**（在新增 `.env` 存在的情况下）；`tests/conftest.py` 已显式设置 `EMBEDDING_MIN_SCORE/EMBEDDING_TOP_K/RETRIEVAL_*` 覆盖，避免本地 `.env` 影响测试断言。

### 12.4 仍需注意
- `.env` 中的 `EMBEDDING_API_KEY=local-dev-key` 仅用于本地服务；接入真实服务时替换 `EMBEDDING_*` 并重启后端即可，无需改代码。
- 本地服务仅用于开发/验收；生产环境应指向真实 OpenAI 兼容 `/embeddings` 服务。
- 实测产生的文档、向量与临时账号数据已从 `itutor_dev.db` 与 `uploads/` 清理；临时 mock LLM 脚本已删除。

### 12.5 真实 LLM + 真实向量端到端验证（2026-12-31）
- 用户提供 `https://api.wzai.org.cn/v1` + `deepseek-flash` 令牌；首次 401「无效的令牌」，用户重新开启令牌后实测 200。
- **发现真实兼容性问题**：`detect` 时 `verify_user_llm` 用 `max_tokens=16`，推理模型（`deepseek-flash`）把 16 token 全部用于隐藏 `reasoning_content`，`content` 为空 → 应用误判 `bad_response`「模型返回了空内容」。实测 `max_tokens=64/256` 均正常返回内容。已把 `app/services/user_llm.py::verify_user_llm` 的验证预算改为 `max_tokens=256`（只影响「测试连接」探测，不影响教学调用）；后端已重启加载。
- `student1` 通过应用真实保存并验证该 Key：`PUT /api/auth/llm` → `POST /api/auth/llm/test` 返回 `ok=true, verified=true`（掩码 `sk-N***EChP`）。
- 真实 LLM + 真实 bge 向量端到端：上传 `python_note.md`（5 chunk，512 维）→ 新建会话 `函数参数传递机制` → `answer/hint/regenerate` 均 200；模型实际输出中带 `[3]` 引用，`reply.meta.retrieval={ok:true,count:5}` 且 5 条 citations（`score 0.83/0.80/0.73`，source/heading_path/snippet 均为真实 chunk）；无对应文档的知识点「变量与对象的关系」会话实测 `retrieval={ok:true,count:0,message:"未检索到相关资料"}, citations=[]`（未伪造引用）；双用户隔离（student2 上传同文档后 student1 仍检索不到，student1 在该 kp 检索 n=0，student2 检索 n=2）。
- **修复删除残留**：`DocumentService._delete_chunks` 原先只硬删 `document_chunks`，未删 `embeddings`（`Embedding` 属于带软删除的 `BaseModel`，`db.delete` 实际写 `is_deleted`）；实测删除文档后 `embeddings` 仍留 10 条孤儿行。已改为先显式删除该文档的 `Embedding` 再删 chunk，并在 `tests/test_knowledge_documents.py::test_document_upload_list_detail_delete_flow` 增加清理断言；全量测试 93 passed。后端已重启。
- 实测产生的文档/向量/会话/消息/评估等增量已清理，dev 库保持原有数据（2 课程、6 用户、2 会话、22 消息、4 评估，文档 0）。
