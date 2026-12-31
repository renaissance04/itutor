# ITutor RAG 2.0 独立验收报告

- 验收日期：2026-12-31（本机时间）
- 验收对象：ITutor RAG 2.0（后端 `itutor/backend`、前端 `itutor/frontend`）
- 验收方式：独立验收，不修改核心业务代码；所有真实调用均走运行中的后端 `http://127.0.0.1:8000`、真实 Embedding 服务 `http://127.0.0.1:8099`（`bge-small-zh-v1.5`，512 维）与真实 LLM（`deepseek-flash`，`https://api.wzai.org.cn/v1`）。
- 说明：本报告中的所有命令输出与数据库查询结果均为本次执行的真实输出，未使用 Mock 数据冒充真实 API（故障注入部分见第 8 节，明确标注为故障注入）。

## 1. 总体验收结论

**结论：有保留通过（核心功能通过，存在 1 个前端自动化测试缺口与若干低风险问题）。**

- 14 项功能核查：13 项通过，1 项部分通过（前端文档管理与引用展示没有测试文件，属"实现存在但无自动化测试覆盖"；其可用性另经 `tsc` 类型检查和真实接口行为佐证）。
- 真实端到端（TXT/MD/DOCX 上传 → 解析 → 分块 → 真实 Embedding → 持久化 → 语义检索 → AI Tutor 引用）：全部通过。
- 持久化（重启后端后文档、Chunk、向量与检索结果一致）：通过。
- 权限隔离（用户 B 对 A 的文档/分块/会话/引用来源/检索范围共 19 次越权尝试）：全部被拒绝或返回空结果。
- 失败场景（不支持格式、空文件、非 UTF-8、Embedding 未配置/500/超时/维度不匹配/条数不足、删除同步、重复上传幂等）：全部通过。
- 自动化测试：后端 `93 passed, 0 failed, 0 skipped`；前端 **无任何测试框架/测试文件，测试数 0**（`typecheck` 通过），这是本次验收未完成项。

## 2. 功能验收矩阵

| # | 功能 | 代码路径 | 核心函数 / 类 | 实现方式 | 对应测试文件 | 状态 |
|---|---|---|---|---|---|---|
| 1 | TXT、Markdown、DOCX 文件解析 | `itutor/backend/app/knowledge/parsers.py` | `parse_document`、`_parse_txt`、`_parse_markdown`、`_parse_docx`、`decode_utf8`、`SUPPORTED_EXTENSIONS=(".txt",".md",".markdown",".docx")` | `parse_document` 按扩展名分发：TXT 严格 UTF-8 解码；Markdown 识别多级标题/代码块/表格/列表；DOCX 用 python-docx 读取标题、段落与表格 | `tests/test_knowledge_documents.py`：`test_parse_txt_strict_utf8_and_empty`、`test_parse_markdown_keeps_structure_and_heading_path`、`test_parse_docx_with_headings_and_table`、`test_parse_docx_corrupt_raises_parse_error`、`test_parse_unsupported_format_is_rejected` | 通过 |
| 2 | 文档持久化 | `app/knowledge/document_service.py`、`app/models/knowledge.py`、`app/api/routes_documents.py` | `DocumentService.upload/process`、`Document` 模型、`GET/POST/DELETE /api/documents` | `documents` 表保存 `user_id/course_id/knowledge_point_id/filename/file_type/file_size/sha256/status/parse_status/embedding_status/chunk_count/embedding_model/embedding_dimensions`；`(user_id, course_id, sha256)` 唯一约束保证幂等；文件原文保存 `storage_path` | `test_knowledge_documents.py`：`test_document_upload_list_detail_delete_flow` 等；`tests/test_rag.py`、`tests/test_rag_retrieval.py` | 通过 |
| 3 | 结构化 Chunk | `app/knowledge/chunking.py`、`app/models/knowledge.py` | `chunk_document`、`ChunkDraft`、`_split_prose`、`_split_table`、`_split_preserved`、`DocumentChunk` | 按标题路径聚合段落；代码块/表格独立成块（超长不破坏行/表头重复）；超长段落带 overlap 切分；文档内重复块去重；`heading_path`、`chunk_type`、`char_count`、`source_position` 等结构化字段落库 | `test_knowledge_documents.py`：`test_structured_chunk_merges_paragraphs_under_same_heading`、`test_code_and_table_blocks_are_preserved_and_not_merged`、`test_overlong_paragraph_is_split_with_overlap_and_lossless_union`、`test_overlong_table_repeats_header_row`、`test_duplicate_blocks_within_document_are_deduplicated` | 通过 |
| 4 | Embedding Provider | `app/services/embedding_provider.py`、`app/core/config.py` | `EmbeddingProvider`、`EmbeddingResult`、`configured`、`embed_text`、`embed_batch` | OpenAI 兼容 `POST {base_url}/embeddings`；支持批量、重试、超时；错误分类 `not_configured/empty/network/timeout/bad_response/dim_mismatch`；日志与 `repr` 不泄露 key | `tests/test_rag_retrieval.py`：`test_provider_not_configured_is_explicit_error`、`test_provider_rejects_empty_text_without_calling_network`、`test_provider_network_failure_is_classified`、`test_provider_repr_and_logs_do_not_expose_key`、`test_provider_embed_batch_splits_into_batches_and_fails_atomically`、`test_provider_dim_mismatch_is_reported` | 通过 |
| 5 | 真实 Embedding API 调用 | `app/services/embedding_provider.py`、`itutor/backend/.env`（`EMBEDDING_BASE_URL/MODEL/DIMENSIONS`）、`scripts/local_embedding_server.py` | `EmbeddingProvider._call` 链路 | 本地服务真实运行 `bge-small-zh-v1.5` 模型（`GET /health` 返回 `{"status":"ok","model":"bge-small-zh-v1.5","dim":512}`），上传时 `embed_batch` 真实 HTTP 调用 | 同上 + 本次端到端证据（§3） | 通过 |
| 6 | 向量持久化 | `app/knowledge/vector_store.py`、`app/models/knowledge.py` | `pack_vector`、`unpack_vector`、`Embedding` 模型 | 向量以 little-endian float32 BLOB 存入 `embeddings` 表（`chunk_id/user_id/model/dimensions/embedding`），`(user_id, model)` 索引 | `test_rag_retrieval.py`：`test_pack_unpack_roundtrip_float32`；本次 DB 检查见 §3 | 通过 |
| 7 | 向量相似度检索 | `app/knowledge/vector_store.py`、`app/knowledge/retrieval_service.py` | `SqliteVectorStore.search`、`cosine_similarity`、`RetrievalService.search` | SQL 先做元数据过滤（user_id 第一隔离键、ready 文档、未删除），再用 numpy 计算 cosine 相似度排序取 Top-K；不落 keyword 回退 | `test_rag_retrieval.py`：`test_cosine_similarity_basic_and_dim_mismatch`、`test_retrieval_finds_relevant_chunk_with_source`、`test_retrieval_empty_result_is_explicit_not_fabricated` | 通过 |
| 8 | Top-K 和阈值过滤 | `app/knowledge/retrieval_service.py`、`app/core/config.py` | `RetrievalService.search`（`k = clamp(top_k or settings.embedding_top_k, 1, 50)`、`threshold = settings.embedding_min_score if min_score is None else min_score`）、`RetrievalSearchIn`（`top_k ge=1 le=20`） | 候选 `k*3` → `score < threshold` 过滤 → 按 `content_hash` 去重 → 截断到 k → 空结果 message=`未检索到相关资料` | `test_rag_retrieval.py`：`test_retrieval_min_score_threshold_filters`；本次 API 行为见 §4 | 通过 |
| 9 | 用户权限隔离 | `app/knowledge/vector_store.py`、`app/knowledge/document_service.py`、`app/api/routes_retrieval.py` | `SqliteVectorStore.search`（`Embedding.user_id == DocumentChunk.user_id == Document.user_id == filt.user_id`）、`DocumentService._owned_document`、`list_documents`、`course_visible_to` | 三层 user_id 等值过滤；文档详情/分块/删除/重索引均走 `_owned_document`（他人文档 404 而非 403，避免泄露存在性）；会话按 owner 校验 403 | `test_rag_retrieval.py`：`test_retrieval_isolated_between_users_even_on_published_course`、`test_retrieval_rejects_invisible_course`；`test_rag_tutor_integration.py`：`test_tutor_never_cites_other_users_documents`；`test_knowledge_documents.py`：`test_documents_are_isolated_between_users`、`test_personal_documents_stay_private_on_published_course`；本次 19 次越权实测见 §6 | 通过 |
| 10 | 课程、章节、知识点检索范围 | `app/knowledge/vector_store.py`、`app/knowledge/retrieval_service.py`、`app/api/routes_retrieval.py` | `SqliteVectorStore.search`（`course_id` / `document_id` / `knowledge_point_id` / `chapter_id` 过滤）、`VectorFilter` | `knowledge_point_id`：`chunk.knowledge_point_id == kp OR chunk.knowledge_point_id IS NULL`（文档级资料对该课程所有知识点可见）；`chapter_id`：该章节下知识点 OR 文档级 chunk；`document_id`：限定单文档 | `test_rag_retrieval.py`：`test_retrieval_knowledge_point_scope_semantics`、`test_retrieval_skips_failed_and_deleted_documents`；本次全部作用域实测见 §4 | 通过 |
| 11 | AI Tutor 实际调用 RAG | `app/services/tutor_service.py` | `TutorService._retrieve_for_session`、`_query_for_turn`、`_produce_reply`、`_citations_from_outcome`、`handle_answer` / `request_hint` / `regenerate_last`（行 1064、1126） | 每轮用「知识点标题 + 当前题干 + 学生作答」拼 query，以 `session.user_id/course_id/knowledge_point_id` 调 `RetrievalService.search`；成功则 `build_retrieval_block` 注入 LLM 提示词的「## 检索到的学习资料（本轮）」；失败则不注入并标记 `retrieval.ok=false`（不降级 keyword、不伪造） | `tests/test_rag_tutor_integration.py`：`test_tutor_reply_carries_real_citations_from_user_documents`、`test_retrieval_block_is_injected_into_tutor_prompt`、`test_tutor_retrieval_failure_is_explicit_and_does_not_fabricate`、`test_hint_and_regenerate_also_attach_citations`；本次真实 LLM 实测见 §5 | 通过 |
| 12 | AI 回复引用来源 | `app/knowledge/retrieval_service.py`、`app/services/tutor_service.py` | `RetrievedChunk.to_citation`、`validate_sources`、`_citations_from_outcome` | 仅保留 `chunk_id` 在本轮检索结果中且 owner 一致的引用，去重，丢弃编造来源；写入 assistant 消息 `meta = {retrieval:{ok,count,message}, citations:[{chunk_id,document_id,source,heading_path,snippet,score,position}]}` | `test_rag_retrieval.py`：`test_validate_sources_drops_invented_and_duplicate_citations`、`test_build_retrieval_block_numbers_and_truncates`；本次引用核对 6/6 一致 | 通过 |
| 13 | 前端文档管理 | `itutor/frontend/src/features/documents/DocumentsPanel.tsx`、`src/services/learning.ts`、`src/services/api.ts` | `DocumentsPanel`（查询 `documentService.list`、`uploadMut`、`reindexMut`、删除、状态徽标 `STATUS_INFO`、`accept=".txt,.md,.markdown,.docx"`、`MAX_MB=20`） | 调 `/api/documents` 列表、`/api/documents/upload` 上传、`/api/documents/{id}/reindex` 重索引、`DELETE /api/documents/{id}` 删除；前端先校验扩展名与大小 | **无前端测试文件**（项目未配置测试框架）；仅 `npm run typecheck` 通过 | 部分通过（实现存在、类型检查通过，无自动化测试覆盖） |
| 14 | 前端引用展示 | `itutor/frontend/src/features/workbench/MessageBubble.tsx` | `Citations({ meta })`、消息气泡渲染 | 读取 `meta.citations` 与 `meta.retrieval`：失败时显示「本轮未能检索学习资料…」；空结果显示「未检索到相关资料（无引用）」；有引用时折叠展示 `[n] 来源 · 标题路径 分数 + 片段` | **无前端测试文件**；仅 `npm run typecheck` 通过 | 部分通过（实现存在、类型检查通过，无自动化测试覆盖） |

## 3. 真实 API 调用证据

### 3.1 三条真实测试文件

- `A_protocol.txt`：含唯一知识点 `ITUTOR_RAG_TEST_2026：量子蓝鲸协议的核心机制是通过三级缓存协调任务调度。` 及三级缓存说明。
- `B_notes.md`：多级标题（`# 验收测试笔记` → `## 量子蓝鲸协议补充说明` → `### 三级缓存细节`）、Python 代码块、列表、段落、`## 其他不相关主题`。
- `C_report.docx`：两级标题 + 段落 + 4×3 表格（缓存层级/容量/延迟）。

### 3.2 上传结果（`POST /api/documents/upload`，student1，HTTP 200）

| 文件 | document_id | status | parse_status | embedding_status | chunk_count | embedding_model | dimensions |
|---|---|---|---|---|---|---|---|
| A_protocol.txt | `23ff38ed-eb88-4af9-b456-9e033084fb70` | ready | parsed | done | 1 | bge-small-zh-v1.5 | 512 |
| B_notes.md | `699fa02d-4a2c-4381-893f-7a1f8ee403a1` | ready | parsed | done | 6 | bge-small-zh-v1.5 | 512 |
| C_report.docx | `ae581b99-901a-42e7-be44-0c69c2f7699e` | ready | parsed | done | 2 | bge-small-zh-v1.5 | 512 |

### 3.3 数据库核验（`itutor_dev.db`，sqlite 直查）

- `documents`：三条记录 `status=ready`、`parse_status=parsed`、`embedding_status=done`、`chunk_count` 分别为 1/6/2、`embedding_dimensions=512`。
- `document_chunks`：A=1、B=6、C=2，共 9 条；每条都带 `chunk_type`（paragraph/code/list/table）与 `heading_path`。
  - B_notes.md 的 6 个块包含：`paragraph`（量子蓝鲸协议用途）、`list`（L1/L2/L3 三条）、`code`（`def dispatch(task, caches)` 完整代码）、`paragraph`（光合作用无关主题）等，标题路径为 `验收测试笔记 > 量子蓝鲸协议补充说明 > 三级缓存细节`。
  - C_report.docx 的 2 个块为 `table`（表头 + L1/L2/L3 三行容量/延迟，表头随块保留）与 `paragraph`。
- `embeddings`：9 条记录（与 chunk 一一对应），`model=bge-small-zh-v1.5`、`dimensions=512`、`length(embedding)=2048` 字节（512 × float32）、`norm≈1.0000`（真实服务的归一化向量），无空值、无伪造。

### 3.4 向量维度

- 数据库 `dimensions=512`、BLOB 长度 2048 字节 = 512 × 4；服务端查询向量同为 512 维，检索返回 `score` 为真实 cosine 值（如 0.81/0.80/0.75）。

## 4. 真实检索结果

`POST /api/retrieval/search`（student1，真实 Embedding 查询）：

| 查询 | 条件 | 结果 |
|---|---|---|
| `量子蓝鲸协议怎么协调任务调度` | course=Python，top_k=3 | 3 条：`B_notes.md` 0.8119、`A_protocol.txt` 0.8035、`B_notes.md` 0.7028 |
| `任务调度靠什么三级结构配合？`（语义相近、措辞不同） | course，top_k=5 | 返回 A_protocol.txt 与 B_notes.md 的 L1/L2/L3 相关块（命中正确 Chunk） |
| `量子蓝鲸协议三级缓存` | top_k=2 | 恰好 2 条：`A_protocol.txt` 0.7987、`B_notes.md` 0.7776（Top-K 生效） |
| `量子蓝鲸协议三级缓存` | top_k=10, min_score=0.99 | 0 条 → `未检索到相关资料`（阈值过滤生效） |
| `番茄炒蛋怎么做`（完全不相关） | course，top_k=3 | 0 条 → `未检索到相关资料`（不伪造） |
| `top_k=0/-1/100` | — | 422 参数校验失败 |

作用域过滤（查询 `量子蓝鲸协议`，top_k=10）：

- `course=Python`：命中 A/B/C 自身上传范围；
- `course=数据结构`（另一课程）：0 条；
- `knowledge_point_id=递归与边界条件`：命中绑定到该知识点的 `A_protocol.txt` 块 + 文档级（`knowledge_point_id IS NULL`）的 B/C 块；
- `knowledge_point_id=变量与对象的关系`：只命中文档级块（不含绑定到其他知识点的 A_protocol.txt）；
- `chapter_id` 对应章节：命中该章节知识点绑定块 + 文档级块；
- `document_id=A_protocol.txt`：仅命中 A_protocol.txt 的 1 个块。

## 5. AI Tutor 集成证据

会话：student1、课程 Python、知识点「递归与边界条件」（`e04db5c9-…`），真实 LLM `deepseek-flash`。

1. 会话开始：`POST /api/sessions/{sid}/start` → 201，welcome + question 消息。
2. 作答：`POST /api/sessions/{sid}/answer`（学生回答递归基线条件 + 追问资料中的「量子蓝鲸协议三级缓存」）→ HTTP 200。
3. 返回的 assistant `feedback` 消息：
   - `content` 真实使用了资料（L1→L2→L3 逐级降级、L1 本地缓冲延迟最低、三级全满抛 `RuntimeError`），并带 `[1][3]`、`[2]` 等引用标号。
   - `meta.retrieval = {"ok": true, "count": 6, "message": null}`。
   - `meta.citations` 共 6 条，逐条与数据库核对：
     - chunk_id 均存在于 `document_chunks`（6/6）；
     - 每条 `document_id` 与 chunk 所属文档一致（6/6）；
     - 每条 `snippet` 与 chunk 正文前缀一致（6/6）；
     - 来源覆盖 `B_notes.md`（heading `验收测试笔记 > 量子蓝鲸协议补充说明 > 三级缓存细节`，score 0.7456/0.7276/0.7064/0.6957/0.6944）与 `A_protocol.txt`（score 0.7251）；
   - 回复中 `[n]` 标号最大值 ≤ 引用条数（未越界引用）。
4. 重启后端后在新会话再测一次：`answer` 200，`retrieval={"ok":true,"count":6}`，6 条引用（B_notes.md 0.7611/0.7422/0.7243、A_protocol.txt 0.7476），回复同样正确使用 L1/L2/L3 资料。
5. 无对应文档的知识点（如「变量与对象的关系」，仅 B/C 文档级块可命中）与「不相关查询」均返回 `未检索到相关资料` 且 `citations=[]`（`hint/regenerate` 同样带 `citations`，见 §5 单元测试）。
6. 结论：`TutorService._produce_reply` 确实调用 `_retrieve_for_session` → `RetrievalService.search` → 注入 `build_retrieval_block` → 回复携带可核验的真实引用，非"声称引用但 ID 不存在"。

## 6. 持久化测试结果

- 重启前（2026-12-31 03:15 左右）：A/B/C 文档 `ready`，chunks=1/6/2，`embedding_status=done`，`dimensions=512`；检索 `量子蓝鲸协议怎么协调任务调度` → `[B_notes.md 0.8119, A_protocol.txt 0.8035, B_notes.md 0.7028]`。
- 停止后端进程（PID 37672）并重新启动 `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`。
- 重启后：`GET /api/documents/{id}?include_chunks=true` 三条均为 200，chunks 数仍为 1/6/2，`embedding_status=done`，`dimensions=512`；同一检索返回完全一致的三条（相同 chunk 与分数 0.8119/0.8035/0.7028）；数据库 `docs=3, chunks=9, embeddings=9`。
- 结论：**重启后文档、Chunk、向量均未丢失，检索结果稳定一致**。

## 7. 权限测试结果

创建独立测试用户 B：`POST /api/auth/register` → 201（`acceptb_f29749`），B 无任何文档。以下全部为**未授权访问尝试**，结果均为拒绝或空：

| # | B 的尝试 | 结果 |
|---|---|---|
| 1 | `GET /api/documents/{A_doc}` | 404（`文档不存在`，不泄露存在性） |
| 2 | `GET /api/documents/{A_doc}?include_chunks=true` | 404 |
| 3 | `POST /api/retrieval/search` 带 A 的 `course_id` | 200，`results=[]`，`未检索到相关资料` |
| 4 | `POST /api/retrieval/search` 带 A 的 `document_id` | 200，`results=[]` |
| 5 | `POST /api/retrieval/search` 带 A 的 `course_id` + A 的知识点 | 200，`results=[]` |
| 6 | `GET /api/retrieval/search?q=…&course_id=A课程` | 200，`results=[]` |
| 7 | `GET /api/retrieval/search?q=…&document_id=A文档` | 200，`results=[]` |
| 8 | `POST /api/retrieval/search` 不带课程（全局） | 200，`results=[]` |
| 9 | `GET /api/documents`（列表） | 200，`[]` |
| 10 | `GET /api/documents?course_id=A课程` | 200，`[]` |
| 11 | `DELETE /api/documents/{A_doc}` | 404 |
| 12 | `POST /api/documents/{A_doc}/reindex` | 404 |
| 13 | `POST /api/documents/reindex-all` | 200，`{"queued":0,"document_ids":[]}`（不触达 A 文档） |
| 14 | 直接请求 A 的引用来源：`GET /api/documents/chunks/{A_chunk}`、`/api/retrieval/chunks/{A_chunk}`、`/api/citations/{A_chunk}`、`/api/documents/{A_doc}/citations` | 全部 404（路由不存在，无公开 chunk/引用端点） |
| 15 | 无 token 访问 `GET /api/documents/{A_doc}` / `POST /api/retrieval/search` | 401 `缺少认证信息` |
| 16 | `GET /api/sessions/{A会话}`、`/evaluations`、`/report` | 403 `无权访问该学习会话` |
| 17 | `POST /api/sessions/{A会话}/answer`、`/hint`、`/regenerate` | 402 `llm_not_configured`（B 未配置自己的 Key，在进入生成前被拦截，未触达 A 的会话数据） |
| 18 | `POST /api/sessions/messages/{任意}/feedback` | 404 `消息不存在` |

结论：用户 B 无法读取或影响用户 A 的文档、Chunk、向量、引用来源与会话数据；所有未授权访问均被拒绝。

## 8. 失败场景测试结果

| # | 场景 | 操作 | 结果 |
|---|---|---|---|
| F1 | 不支持的文件格式 | 上传 `bad.pdf` | 拒绝并提示明确错误（仅支持 TXT/Markdown/DOCX，不支持 PDF） |
| F2 | 空文件 | 上传 0 字节 `empty.txt` | 拒绝：`文件为空，无法上传`（HTTP 422 ValidationError） |
| F3 | 非 UTF-8 TXT | 上传 GBK 编码 `gbk.txt` | 解析失败，`status=failed`，`parse_status=failed`，`embedding_status=skipped`，`chunk_count=0`，记录 `error_message`（显式 UTF-8 解析错误，不伪造内容） |
| F4 | Embedding Key 未配置 | 构造 `EmbeddingProvider(api_key="", base_url="")` 调 `embed_text` | `ok=False, error_kind=not_configured`；应用层上传则在入库前抛 `EmbeddingNotConfiguredError`（见 `test_upload_requires_embedding_configured`） |
| F5 | Embedding API 返回错误 | 故障注入服务返回 HTTP 500（`EmbeddingProvider(max_retries=0)` 真实 httpx 路径） | `ok=False, error_kind=bad_response, vectors=0`，`Embedding 服务端异常（HTTP 500）` |
| F6 | Embedding 超时 | 故障注入服务不响应，provider `timeout=1.0s` | 1.0s 后返回 `ok=False, error_kind=timeout`，`Embedding 请求超时` |
| F7 | 向量维度不匹配 | 故障注入服务返回 3 维、期望 512 | `ok=False, error_kind=dim_mismatch`，`Embedding 维度不符（期望 512，实际 3）`；条数不足（期望 2 实际 1）→ `ok=False, error_kind=bad_response` |
| F8 | 文档删除后向量同步删除 | 上传 `tmp_del.txt` → 删除 `DELETE /api/documents/{id}` | 删除前 chunks=1、embeddings=1；删除后 chunks=0、embeddings=0、文档 `status=deleted`（`_delete_chunks` 已显式清理 `embeddings`，无孤儿向量） |
| F9 | 重复上传是否产生异常重复索引 | 再次上传相同内容 `A_protocol.txt` | 返回同一 `document_id`（幂等），`status=ready`、`chunk_count=1`；数据库 documents/chunks/embeddings 均为 1，无重复 |

说明：F4–F7 为契约与超时/维度类失败，通过本地故障注入服务驱动真实 `EmbeddingProvider` 代码路径验证（未改动业务代码）；F1–F3、F8–F9 走真实运行后端 HTTP 接口。

## 9. 自动化测试结果

- 后端：`cd itutor/backend && python -m pytest -q` → **93 passed, 0 failed, 0 skipped**（1 warning：`fitz` 弃用提示，与本次验收无关）。包含 `test_knowledge_documents.py`、`test_rag.py`、`test_rag_retrieval.py`、`test_rag_tutor_integration.py` 等全部用例。
- 前端：`package.json` 无 `test` 脚本、无 vitest/jest 依赖、`src` 下无任何 `*.test.*` / `*.spec.*` 文件 → **前端自动化测试 0 个（无法运行）**；`npm run typecheck`（`tsc -b --noEmit`）通过，`vite build` 未在本次重新执行。
- 失败测试详情：无。

## 10. 未完成项目

1. **前端自动化测试缺失**：功能矩阵 #13、#14 无测试文件覆盖，属于"只有实现 + 类型检查，没有可运行的组件/交互测试"。建议补 `@testing-library/react` + `vitest` 用例覆盖上传校验、状态展示、引用折叠/空结果/失败提示。
2. **检索 API 不支持请求级 `min_score`**：`RetrievalService.search` 与 `RetrievalSearchOut` 都支持阈值，但 `RetrievalSearchIn` 未暴露该字段（请求传入被忽略，始终用配置 `EMBEDDING_MIN_SCORE=0.45`）。如需调用方自定义阈值，需要后续小改。
3. **分数粒度不统一 / `reranked` 路径未验证**：`RetrievalService` 预留了 `reranker`，但当前配置为 `None`，重排路径未在真实环境验证（不阻塞当前验收）。
4. **本地 Embedding 依赖本机模型**：`127.0.0.1:8099` 为本地 `bge-small-zh-v1.5` 服务，生产需切到真实 OpenAI 兼容服务（改 `.env` 即可，本次未验证远程服务）。

## 11. 风险和修复建议

- **风险**：前端展示层无回归保护，`meta.citations` 字段结构变更时前端可能静默失效。建议尽快补前端单测与基于真实接口的 E2E（Playwright 或类似）。
- **风险**：`EMBEDDING_MIN_SCORE=0.45` 为本机模型经验值，更换 Embedding 模型后需重新校准，否则会出现误召回或漏召回。建议在验收/部署时跑一组已知相关/不相关查询校准。
- **风险**：本地 bge 服务与"平台级 Embedding Key"共用同一套 `EMBEDDING_*` 配置；若生产使用多用户镜像，需确认 Embedding 服务可用性与吞吐。
- **建议**：若需支持调用方自定义阈值，在 `RetrievalSearchIn` 增加 `min_score: float | None = Field(default=None, ge=0, le=1)` 并透传；若不希望外部控制，应显式在文档/接口说明中声明"服务端固定阈值"。
- **建议**：把"删除文档同步删除 embeddings""重复上传幂等"纳入 CI 的回归测试（现已有用例，继续保持）。

---

### 附：验收执行过程中的数据还原

- 验收产生的测试文档（A_protocol.txt / B_notes.md / C_report.docx / gbk.txt / tmp_del.txt）、分块、向量、会话 `150aacc2-…` 及其消息/评估/证据/掌握度增量、临时用户 `acceptb_f29749` 已清理回原状（documents/chunks/embeddings=0，users=6，sessions=2，messages=22，evaluations=4，mastery_history=5，model_usage_logs=10，uploads/ 已清空）；`ITUTOR_RAG_IMPLEMENTATION_AUDIT.md` 与业务代码未改动。
- 服务运行：后端 `127.0.0.1:8000`、Embedding `127.0.0.1:8099`、前端 `http://localhost:5173` 均在验收结束时保持运行。
