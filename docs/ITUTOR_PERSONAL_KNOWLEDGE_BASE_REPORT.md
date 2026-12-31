# ITutor 个人知识库功能扩展报告（Personal Knowledge Base）

- 完成日期：2026-12-31
- 范围：在现有 ITutor RAG 2.0 上扩展「个人知识库」，不重写解析器 / Embedding Provider / VectorStore / TutorService，不新建文档表或向量表，不改认证体系。
- 结论：全部 6 个 Phase 完成；后端 **105 passed（含新增 12 个用例）**；前端 `tsc` 与 `vite build` 通过；已用真实 Embedding（`bge-small-zh-v1.5`，512 维）与真实 LLM（`deepseek-flash`）完成端到端验证，并用内置浏览器确认「我的知识库」页面与引用作用域标签渲染正常。

## 1. 数据库改动

### 1.1 复用现有表，仅扩展列

未创建任何新表、新向量表。`documents` / `document_chunks` / `embeddings` 沿用 RAG 2.0 结构，改动如下：

| 表 | 字段 | 变更 | 说明 |
|---|---|---|---|
| `documents` | `scope_type` | 新增 `VARCHAR(24) NOT NULL DEFAULT 'course'` | `personal` / `course` / `knowledge_point` |
| `documents` | `course_id` | `NOT NULL` → 可空 | `NULL` 表示个人通用知识库（不隶属任何课程） |
| `documents` | `ix_documents_user_scope` | 新增索引 `(user_id, scope_type)` | 按用户+作用域过滤 |
| `document_chunks` | `scope_type` | 新增 `VARCHAR(24) NOT NULL DEFAULT 'course'` | 从文档冗余下来，供 `SqliteVectorStore` 在 SQL 中直接过滤 |
| `document_chunks` | `course_id` | 可空 | 镜像个人文档的 `NULL` |

- 模型文件：`itutor/backend/app/models/knowledge.py`（`Document.scope_type/course_id`、`DocumentChunk.scope_type/course_id`）。写入分块时 `DocumentService._chunk_from_draft` 把 `doc.scope_type` 复制到分块。
- 作用域常量与展示名：`itutor/backend/app/knowledge/scope.py`（`SCOPE_PERSONAL/COURSE/KNOWLEDGE_POINT`、`SCOPE_LABELS`、`SCOPE_PRIORITY`）。

### 1.2 Alembic 迁移

- 文件：`itutor/backend/alembic/versions/a1c2b3d4e5f6_personal_knowledge_base.py`（`down_revision = 8c4e1b7a2d90`）。
- `upgrade()`：
  1. 为 `documents` / `document_chunks` 添加 `scope_type`（`server_default='course'`）；
  2. SQLite 用 batch 模式重建表，把 `course_id` 改为可空；
  3. 建 `ix_documents_user_scope`；
  4. 回填旧数据：`knowledge_point_id IS NOT NULL` → `scope_type='knowledge_point'`，其余保持 `'course'`；分块的 `scope_type` 从所属文档回填；
  5. 全部步骤幂等（列/索引已存在则跳过）。
- `downgrade()` 可逆：删除 `scope_type`、恢复 `course_id NOT NULL`。
- 开发库原本没有 `alembic_version`（之前由 `Base.metadata.create_all` 建表），本次先 `alembic stamp 8c4e1b7a2d90` 再 `alembic upgrade head`，当前版本：`a1c2b3d4e5f6 (head)`。已在副本库上单独演练 `stamp → upgrade` 成功。

### 1.3 为什么不会复制多份向量

- 个人通用知识库文档 `course_id=NULL`，只存一条 `documents` 行、一份分块、一份向量；跨课程检索时通过统一 `RetrievalService` 的候选范围把 `scope_type='personal'` 加入，**不复制向量**。
- 同一内容在同一「所有者 + 课程」下重复上传保持幂等（`(user_id, course_id, sha256)` 唯一约束 + `_find_by_hash` 对 `course_id IS NULL` 显式判断）。

## 2. API 改动

| 方法 | 路径 | 变更 |
|---|---|---|
| POST | `/api/documents/upload` | `course_id` 由必填改为可选；新增可选 `scope_type`；不传 `course_id` 默认 `personal`；`scope_type=personal` 与 `course_id` 互斥（422）；`knowledge_point_id` 必须带 `course_id`（422）。响应新增 `scope_type`、`course_title`、`knowledge_point_title`（`course_id` 可空） |
| GET | `/api/documents` | 新增 `scope=personal\|course\|knowledge_point` 过滤（非法值 422）；保持 `course_id` 过滤兼容；响应新增 `scope_type/course_title/knowledge_point_title` |
| GET | `/api/documents/summary` | **新增**：知识库首页统计 `{document_count, chunk_count, ready_count, processing_count, failed_count, status_counts, scope_counts, recent[≤5]}` |
| GET | `/api/documents/{id}` | 响应新增 `scope_type` 与作用域名称字段 |
| POST | `/api/documents/{id}/reindex` | 无破坏性变更（重索引保留 `scope_type`） |
| POST | `/api/retrieval/search`（及 GET） | 新增可选 `min_score`（0~1，请求级阈值）、`include_personal`（默认 `false`，保持旧行为）；响应结果项新增 `scope_type / scope_label / course_title / knowledge_point_title`，响应新增 `scopes`、`scope_counts`；对 `document_id` 归属做显式校验（他人文档 404） |
| AI 会话 | `/api/sessions/{id}/answer`、`/hint`、`/regenerate` | `meta.retrieval` 增加 `scopes` / `scope_counts`；`meta.citations[]` 增加 `scope_type / scope_label / course_id / course_title / knowledge_point_title`；Tutor 检索启用 `include_personal=True` |
| 课程删除 | `DELETE /api/courses/{id}` | 行为不变（仅软删除课程），`CourseService.delete_course` 增加注释明确不删除任何用户文档；个人通用资料无 `course_id` 不受影响，课程/知识点资料行与向量也不会被自动删除 |

相关文件：`app/api/routes_documents.py`、`app/api/routes_retrieval.py`、`app/schemas/knowledge.py`、`app/services/course_service.py`、`app/knowledge/document_service.py`（`upload` 作用域解析、`list_documents(scope=)`、`knowledge_base_summary`、`_find_by_hash` 兼容空课程）。

## 3. 前端改动

- 导航：`src/layouts/AppLayout.tsx` 在「学习」分组新增「我的知识库」（`/knowledge-base`，`Library` 图标）。
- 新增页面：`src/pages/KnowledgeBase.tsx`，路由注册于 `src/App.tsx`。
  - 首页统计：文档总数、Chunk 总数、已完成索引、处理中、失败（`StatCard`，来自 `/api/documents/summary`）。
  - 上传：支持**单文件/多文件**（`multiple`）、**拖拽**（`onDragOver/onDrop`）、**文件类型校验**（`.txt/.md/.markdown/.docx`）与**大小校验**（20MB、空文件），**资料作用域选择**默认「个人通用知识库」，可切「课程知识库」选课程或「知识点资料」选课程下的知识点；逐文件显示「正在处理 i/n」。
  - 最近上传：取 `summary.recent` 展示名称、状态、作用域、大小/分块。
  - 文档管理：按作用域筛选（全部/个人通用/课程/知识点）；每行展示文件名、格式、大小、上传时间、归属范围、Chunk 数量、索引状态（`StatusBadge`：已上传/正在解析/已解析/正在生成向量/索引完成/处理失败）、失败原因；操作：查看解析结果与分块（`DocumentDetailModal`，展示元数据 + 可展开的 chunk 列表含 `chunk_type` 与 `heading_path`）、重新建立索引、删除（二次确认）。
- 课程详情页资料面板：`src/features/documents/DocumentsPanel.tsx` 重写为共享组件（`DocumentRow / StatusBadge / ScopeBadge / DocumentDetailModal / KnowledgePointSelect`），课程页上传可选择「课程知识库」或「知识点资料」，支持多选、查看解析结果与分块、归属范围徽标。
- 引用作用域展示：`src/features/workbench/MessageBubble.tsx` 的 `Citations` 为每条引用增加作用域标签（知识点资料 / 课程知识库 / 个人知识库）并显示 `课程 / 知识点` 名称。
- 服务与类型：`src/services/learning.ts`（`documentService.list(courseId?, scope?)`、`summary()`、`upload(file, {scope, courseId, knowledgePointId})`、`retrievalService.search` 支持 `min_score/include_personal`）；`src/types/api.ts` 增加 `ScopeType`、引用的 scope 字段与 `KnowledgeBaseSummary`。
- 验证：`npm run typecheck` 通过；`npm run build` 通过；内置浏览器登录 `student1` 打开 `/knowledge-base`，确认统计卡、拖拽上传区、作用域下拉、最近上传、文档管理列表与「解析结果」弹窗正常；打开 AI 工作台旧会话确认引用显示 `[1] 知识点资料 kb_kp_2026.txt · Python 编程基础 / 函数参数传递机制`、`[2] 个人知识库 kb_personal_2026.txt`、`[3] 课程知识库 kb_course_2026.txt · Python 编程基础`。

## 4. 检索范围设计

统一入口 `RetrievalService.search`（`app/knowledge/retrieval_service.py`），Tutor 的 `_retrieve_for_session` 调用它并传 `include_personal=True`，不存在三个独立请求后拼接：

| 上下文 | 统一候选范围（单次 search 内按范围执行 SQL 过滤后合并） |
|---|---|
| 课程 + 知识点（Tutor 默认） | ① 当前知识点资料：`scope_type=knowledge_point AND knowledge_point_id=当前知识点`；② 当前课程级资料：`scope_type=course AND course_id=本课程 AND (knowledge_point_id=当前知识点 OR knowledge_point_id IS NULL)`（沿用继承规则：课程级资料对该课程知识点可见）；③ 个人通用知识库：`scope_type=personal`（`include_personal=True` 时）；同一课程其他知识点的资料不进入本知识点检索 |
| 仅课程 | `course_id=本课程` 的全部课程内资料（课程级 + 本课程知识点资料，与 RAG 2.0 行为一致）+ 个人通用（仅 `include_personal=True`） |
| 章节 / 文档（调试检索） | 维持既有显式过滤语义：章节 = 该章节下知识点资料 + 课程级资料；`document_id` = 限定该文档（且先校验归属） |
| 无课程（调试检索） | 该用户自己的全部资料 |

合并规则：

1. 每个范围各自 SQL 预过滤（`user_id` 三重等值 + `status='ready'` + 未删除），候选上限 `k*3`（至少 12）。
2. 阈值过滤 `score < threshold(默认 EMBEDDING_MIN_SCORE，可被请求 min_score 覆盖)`。
3. 去重键 `(content_hash, scope_type)`：同一范围内重复内容合并，同一文本在不同作用域保留并带不同来源。
4. 排序：知识点上下文下 `scope_type=knowledge_point 且 knowledge_point_id=当前知识点` 的块**优先填充**（“优先服务指定知识点的学习”），其余按分数降序；最终截断到 `top_k`。
5. 每条结果带 `scope_type / scope_label / course_id / course_title / knowledge_point_id / knowledge_point_title`；`outcome.scopes`、`outcome.scope_counts` 写入 `retrieval` meta。
6. 无命中：`message="未检索到相关资料"`、`citations=[]`（沿用原策略，不伪造）；Embedding 失败时 `retrieval.ok=false`、`citations=[]`，Tutor 继续教学并明确提示未引用资料。
7. 注入 LLM 的材料块 `build_retrieval_block` 在每个来源后追加作用域（如 `notes.md · 章节 · 个人知识库`），保持原 `[n] 来源：...` 格式兼容旧测试。

## 5. 权限隔离实现

全部在后端：

- `document_service._owned_document`：所有文档详情/分块/删除/重索引按 `id + user_id + is_deleted=false` 查询，他人文档一律 404（不确认存在性）。
- `vector_store.SqliteVectorStore.search`：SQL `WHERE` 强制 `embeddings.user_id = document_chunks.user_id = documents.user_id = :current_user`，个人知识库同样只按 `user_id` 过滤；`scope_type` 只缩小范围，不放大。
- `retrieval` 路由：`document_id` 不配课程时先用 `get_owned` 校验归属（他人文档 404）；`course_id` 校验课程可见性（不可见 403/不存在 404）；`include_personal` 只加入**当前登录用户**的 personal 分块。
- 课程删除：`CourseService.delete_course` 只软删课程，不触碰 `documents/document_chunks/embeddings`；个人通用知识库无 `course_id`，永远不受课程删除影响。
- 文档删除：`DocumentService.delete` → `_delete_chunks` 先删 `Embedding` 再删 `DocumentChunk`（硬删），随后软删文档并重置 `chunk_count`；无孤儿向量。
- 上传作用域校验：不存在的/不可见的课程拒绝；知识点必须属于所选课程；`personal` 不允许携带 `course_id`；`knowledge_point_id` 不允许不带 `course_id`。

## 6. 测试结果

### 6.1 自动化测试

- 后端：`cd itutor/backend && python -m pytest -q` → **105 passed, 1 warning**（原 93 + 新增 12），warning 仍为无关的 `fitz` 弃用提示。
- 新增 `tests/test_personal_knowledge_base.py` 12 个用例，覆盖要求：

| 要求 | 用例 |
|---|---|
| 上传不关联课程的个人资料 | `test_upload_personal_document_without_course`（含 DB 落库、分块/向量作用域、重复上传幂等） |
| 上传关联课程的资料 | `test_upload_course_and_knowledge_point_documents` |
| 上传关联知识点的资料 | 同上（含非法组合 422） |
| 个人通用资料可以跨课程检索 | `test_personal_document_retrievable_across_courses` |
| 课程资料不能跨课程检索 | `test_course_document_not_retrievable_in_other_course` |
| 知识点资料遵循作用域继承规则 | `test_knowledge_point_scope_inheritance_rules`（kp1/kp2/章节/课程/个人 五视角 + 优先级） |
| 用户 B 无法读取用户 A 的个人知识库 | `test_user_b_cannot_read_user_a_personal_knowledge_base` |
| 删除课程不会删除个人通用资料 | `test_delete_course_does_not_delete_personal_documents` |
| 删除文档同步删除向量 | `test_delete_personal_document_removes_chunks_and_embeddings` |
| AI Tutor 可以检索个人通用知识库 | `test_ai_tutor_retrieves_personal_knowledge_base` |
| AI Tutor 引用能区分资料作用域 | `test_ai_tutor_citations_distinguish_scope_types`（三类来源 + hint 也带作用域） |
| 原有 RAG 测试全部通过 | 原 93 个全通过 |
| （附加）知识库统计与 scope 过滤 | `test_knowledge_base_summary_and_scope_filter` |
| （附加）请求级 `min_score` | `test_request_level_min_score_overrides_threshold` |

- 前端：`npm run typecheck` 通过、`npm run build` 通过；项目未配置前端测试框架（沿用现状，无前端自动化测试）。

### 6.2 真实端到端验收（真实 Embedding + 真实 LLM）

在运行中的后端（`127.0.0.1:8000`）+ 本地真实 `bge-small-zh-v1.5` 服务（`127.0.0.1:8099`，512 维）+ 真实 `deepseek-flash` 上执行：

1. **三类作用域上传**（student1，真实向量 512 维，每条 `ready`、1 个分块、`embedding_status=done`）：
   - `kb_personal_2026.txt` → `scope_type=personal, course_id=NULL`；
   - `kb_course_2026.txt` → `scope_type=course, course_title=Python 编程基础`；
   - `kb_kp_2026.txt` → `scope_type=knowledge_point, knowledge_point_title=函数参数传递机制`；
   - 非法组合：`kp` 无课程 → 422「关联知识点时必须同时选择所属课程」；`course_id + scope_type=personal` → 422「个人通用知识库资料不能关联课程…」。数据库 `documents` 与 `document_chunks` 的 `scope_type/course_id` 均正确落库。
2. **跨课程个人检索**：`course=数据结构`（另一课程）+ `include_personal=true` 返回 `kb_personal_2026.txt (personal)`，不返回 Python 课程的 `course`/`knowledge_point` 文档；不传 `include_personal` 时为空；`include_personal=true` 且带 Python 课程时返回三类文档，`scopes=['knowledge_point','course','personal']`、`scope_counts={'knowledge_point':1,'course':1,'personal':1}`。
3. **知识点继承**：kp 上下文（`函数参数传递机制`）→ `kb_kp_2026.txt` + `kb_course_2026.txt`；换另一知识点（`变量与对象的关系`）→ 仅 `kb_course_2026.txt`；课程上下文 → `course` + `knowledge_point`；个人资料只在 `include_personal=true` 时出现。
4. **真实 AI Tutor 引用**（真实 LLM）：会话 `函数参数传递机制` 的 feedback 消息 `meta.retrieval = {ok:true, count:3, scopes:['knowledge_point','course','personal'], scope_counts:{knowledge_point:1, course:1, personal:1}}`，3 条 citations 分别来自 `kb_kp_2026.txt`（知识点资料 · Python 编程基础 · 函数参数传递机制，0.4508）、`kb_personal_2026.txt`（个人知识库，0.4829）、`kb_course_2026.txt`（课程知识库 · Python 编程基础，0.4699），`chunk_id/document_id/snippet` 均与数据库一致；`hint` 也返回了 `scopes:['personal']` 的个人资料引用。前端 AI 工作台实机打开该会话可看到作用域标签与课程/知识点名称。
5. **知识库统计**：`GET /api/documents/summary` 返回 `document_count=3, chunk_count=3, ready_count=3, processing_count=0, failed_count=0, scope_counts={personal:1, course:1, knowledge_point:1}`；`?scope=personal/course/knowledge_point` 过滤正确。
6. **删除课程**：student1 创建临时课程并上传课程资料后删除该课程 → 个人通用资料仍 `ready` 且可检索；课程资料行仍存在（未被静默删除）。
7. **用户 B 隔离**（真实注册独立用户）：B 的列表为空；`GET/删除/reindex` A 的个人文档全部 404；用 A 的 `document_id` 检索 404；带 A 的 `course_id`/`include_personal=true` 检索结果为空；`summary.document_count=0`。
8. **迁移**：开发库 `alembic stamp 8c4e1b7a2d90` → `alembic upgrade head` 成功，当前 `a1c2b3d4e5f6 (head)`。

> 实测产生的文档、分块、向量、会话、消息、评估、掌握度增量、临时用户与临时课程已全部清理，`itutor_dev.db` 回到基线（documents/chunks/embeddings=0，users=6，courses=2，sessions=2，messages=22，evaluations=4，evidence=7，mastery=1，mastery_history=5，model_usage_logs=10）。

## 7. 已知问题与限制

1. **前端仍无自动化测试**：`KnowledgeBase` 页面与引用作用域标签仅经 `tsc`、`vite build` 与内置浏览器人工验证，沿用之前验收的缺口。
2. **全局检索（不带 course/knowledge_point）返回该用户自己的全部资料**（含课程/知识点/个人）：`POST /api/retrieval/search {query}` 作为调试接口如此；Tutor 始终带 `course_id`，不受影响。如需严格“仅个人资料”，传 `include_personal=true` 且不传课程时仍会覆盖全量，后续可加 `scope=personal` 参数。
3. **知识点上下文不包含同课程其他知识点的资料**（按 RAG 2.0 继承规则：知识点资料只在所属知识点内可见；课程上下文仍可见全部）。若产品希望知识点会话也能按分数引用全课程资料，需要产品确认后调整。
4. **两处微小行为变化**：`include_personal` 默认 `false` 保持旧接口兼容，Tutor 内部固定 `true`；`build_retrieval_block` 来源末尾追加作用域文字（如 `· 个人知识库`），不影响 `[n]` 编号与 `validate_sources` 校验。
5. **`min_score` 现为请求级可选参数**（此前请求体传了会被忽略），默认仍取 `EMBEDDING_MIN_SCORE=0.45`（本机 bge 模型校准值；换模型需重校）。
6. **向量仍为 SQLite float32 BLOB + numpy 余弦**（沿用 RAG 2.0 `SqliteVectorStore`），数据量大时需迁移 pgvector（不在本次范围）。
7. **本地 Embedding 服务**（`scripts/local_embedding_server.py`）仅用于开发验收；生产替换 `.env` 的 `EMBEDDING_*` 即可。
8. **重排 `reranker` 仍未启用**（沿用 RAG 2.0 预留 hook）。
9. **知识库文档“处理中”状态**：上传接口为同步处理，正常情况下请求结束时已进入 `ready/failed`；若后续改为后台任务，前端 `uploaded/parsing/parsed/indexing` 徽标与 `processing_count` 已就绪。
10. **迁移必须在旧库上执行 `alembic upgrade head`**；旧库若无 `alembic_version` 需先 `alembic stamp 8c4e1b7a2d90`（本次已对开发库执行）。

## 8. 变更文件清单

后端：
- `app/models/knowledge.py`
- `app/knowledge/scope.py`（新增）
- `app/knowledge/document_service.py`
- `app/knowledge/vector_store.py`
- `app/knowledge/retrieval_service.py`
- `app/services/tutor_service.py`
- `app/services/course_service.py`
- `app/api/routes_documents.py`
- `app/api/routes_retrieval.py`
- `app/schemas/knowledge.py`
- `alembic/versions/a1c2b3d4e5f6_personal_knowledge_base.py`（新增）
- `tests/test_personal_knowledge_base.py`（新增）

前端：
- `src/pages/KnowledgeBase.tsx`（新增）
- `src/features/documents/DocumentsPanel.tsx`（重写为共享文档组件）
- `src/features/workbench/MessageBubble.tsx`
- `src/layouts/AppLayout.tsx`
- `src/App.tsx`
- `src/services/learning.ts`
- `src/types/api.ts`
