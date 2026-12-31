# ITUTOR_HANDOFF — RAG 检索增强生成系统审计

> 审计日期：2026-12-30 ・ 审计范围：`itutor/backend`（FastAPI）、`itutor/frontend`（React）、`itutor/backend/alembic`、`itutor/backend/tests`
> 原则：以下结论全部来自对真实代码的读取与本地实测，不编造测试结果。

---

## 0. 结论速览

**当前项目没有实现真正意义上的 RAG。**

现有代码里存在一个「名字像 RAG、结构像 RAG」的骨架：一个基于关键词的子串打分检索器（`KnowledgeRetriever`）、一个文件上传/文本提取入口（`POST /api/knowledge/upload`）、一个检索调试接口（`GET /api/knowledge/search`）。但：

- 没有 Embedding 调用、没有向量、没有相似度计算、没有向量数据库；
- 上传的分块只存在**进程内存字典** `_documents` 里，**不进数据库、不进磁盘**，服务重启即全部丢失；
- 该内存检索**没有被 AI 教学对话使用**——`TutorService`/`workflow` 从未调用 `CourseKnowledgeService.for_teaching()` 或 `routes_rag` 的检索结果；
- AI 教学对话进入模型上下文的"资料"只是知识点自身的 `content`/`summary` 字段（`kp.content[:4000]`），不是检索出来的文档段落；
- 没有任何引用来源/页码展示，也没有课程上传资料的多用户隔离。

因此，问题聚焦在：**要么诚实标注「RAG 未实现」，要么按 P0→P3 补齐；当前状态必须写清楚，不能让界面/文档暗示已有 RAG。**

---

## 1. 当前 RAG 架构

| 审计项 | 实际情况 | 证据 |
| --- | --- | --- |
| 是否已实现 RAG | **否**。只有词法子串匹配的检索原型，无向量化/向量库 | `backend/app/knowledge/retriever.py` |
| 使用框架/技术方案 | 无 RAG 框架。LangGraph 仅用于教学编排骨架，**不参与检索**；`langchain` 未安装 | `backend/pyproject.toml` 依赖列表里无 langchain；`build_tutor_graph()` 只含 `plan_question → decide_strategy → generate_reply` |
| 是否使用 LangChain / LangGraph / 其他 | 无 LangChain；LangGraph 已装但无检索节点；`openai` SDK 已装但只做 chat，**未用于 embeddings** | `pyproject.toml`、`app/agents/workflow.py` |
| 是否使用向量数据库 | **否**。`pgvector` 只是 `postgres` 可选依赖，代码中零引用；无 Chroma/FAISS/Milvus | `pyproject.toml` 的 `[project.optional-dependencies] postgres`；全仓 grep `pgvector` 只出现在该行 |
| 当前 Embedding 模型 | **无实际 Embedding**。`Settings` 里预留了 `embedding_model="text-embedding-3-small"`、`embedding_api_key=""`、`embedding_base_url=""`，但**没有任何代码读取或调用它们** | `app/core/config.py:47-50`；全仓 grep `embedding` 仅命中 config 与 .env.example、pyproject |
| 是否支持独立配置 Embedding API | **否**。配置项存在但未接线，没有端点、没有密钥存储、没有测试按钮 | 同上 |
| 是否与 DeepSeek 等 LLM API 分开配置 | **未实现**。当前 LLM 走的是「每账号自带 Key」（`users.llm_*`，见 `app/services/user_llm.py`）；Embedding 无独立账号级配置。LLM Key 的强制校验不覆盖 Embedding（因为根本没有 Embedding 调用） | `app/services/user_llm.py`、`app/api/routes_auth.py` |

> 关键判断：**RAG 与 LLM 强制接入规则尚未产生交集**，因为 RAG 没有任何 API 调用，所以既没有"Embedding 失败伪装成功"，也没有"伪造引用"——因为根本没做引用。但一旦补齐 RAG，必须复用 `provider_for_user` / `require_llm_configured` 同级的 402 强制语义（见 §8）。

---

## 2. 文档处理流程

### 2.1 支持格式（`routes_rag.py:16` `ALLOWED_EXT = (".pdf", ".md", ".txt", ".docx")`）

| 格式 | 支持 | 实现 | 依赖 |
| --- | --- | --- | --- |
| PDF | 是（仅文本层，无 OCR） | `fitz`（PyMuPDF）`page.get_text()` 逐页拼接；失败返回空字符串 | `import fitz` 在函数内延迟导入，非 `pyproject.toml` 依赖 |
| DOCX | 是 | 直接 `zipfile` 读 `word/document.xml`，正则去标签、`</w:p>` 换行 | 标准库 |
| TXT | 是 | `raw.decode("utf-8", errors="ignore")` | 标准库 |
| Markdown | 是（按纯文本处理） | 同 TXT，**不做标题/代码块解析** | 标准库 |
| XLSX / PPTX / HTML / CSV / 图片 / 扫描版 PDF | 否 | 不在 `ALLOWED_EXT` | — |

> DOCX 实现细节：`re.sub(r"<[^>]+>", "", xml)` 是 XML 粗暴剥标签，不会解码 HTML 实体（如 `&amp;` 原样保留），且对表格/页眉页脚/图片（替代文本）不可靠；PDF 提取**不保留页码**（只是把所有页文本拼成一个串）。

### 2.2 完整处理链路

`POST /api/knowledge/upload`（`app/api/routes_rag.py:22-53`）实际流程：

```
文件上传 (UploadFile)
  → 文件名校验 (ALLOWED_EXT)
  → 大小校验 (settings.upload_max_mb，默认 20MB)
  → 课程存在性 + 归属校验 (user 只能给自己的课程上传)
  → extract_text(name, raw)          # 文本提取
  → text.strip() 为空则报 ValidationError("无法从文件中提取文本")
  → build_chunks_from_text(...)       # 分块
  → _documents[course_id].extend(chunks)   # 写入进程内存 dict
```

| 环节 | 是否实现 | 代码/依赖 | 说明 |
| --- | --- | --- | --- |
| 文件上传 | ✅ | `routes_rag.py:22` | 有鉴权（`get_current_user`）、有大小/扩展名/课程归属校验 |
| 文本提取 | ✅ 基础 | `retriever.py:96 extract_text` | PDF 用 `fitz`；DOCX 用 `zipfile`+正则；TXT/MD 直接解码。**失败时返回空串**（不抛错），由调用方统一报"无法提取文本" |
| 文本清洗 | ⚠️ 极简 | `secure_chunk` 里只有 `re.sub(r"\n{3,}", "\n\n", text.strip())` | 无去页眉页脚、无非打印字符清理、无 HTML 实体解码、无空白归一化 |
| 文本分块 | ✅ 基础 | `retriever.py:25 secure_chunk` | 固定字符窗口 + 句子边界 + overlap，详见 §3 |
| Embedding | ❌ 缺失 | — | 没有任何 embedding 客户端/函数 |
| 向量存储 | ❌ 缺失 | — | 无向量表、无向量库；分块只在内存 `_documents` |

**存储结论**：`itutor_dev.db` 的 17 张表中没有任何 `documents / document_chunks / embeddings` 表（已用 sqlite 列出确认），`uploads/` 目录也不存在（上传的原始文件不落盘）。重启后端后所有上传资料丢失。

---

## 3. 文本分块策略

实现集中在 `KnowledgeRetriever.secure_chunk(text, size=400, overlap=60)`（`backend/app/knowledge/retriever.py:25-45`）。

| 检查项 | 现状 | 说明 |
| --- | --- | --- |
| Chunk Size | **400 字符**（硬编码默认参数） | 按 `len(text)` 字符计数，不是 token；中英文混排时 token 数不可控 |
| Chunk Overlap | **60 字符**（硬编码默认参数） | `start = max(end - overlap, start + 1)` |
| 按标题/章节/段落结构化分块 | ❌ | 只有「句子边界」回溯：`max(rfind("。"), rfind("\n"), rfind(". "))`，且仅当断点在 chunk 后半段 (`> size*0.5`) 才采用；**不识别 Markdown `#` 标题、不识别章节结构、不识别段落边界**
| 保留文档来源 | 部分 | `Chunk.source` 只有 `f"upload:{原始文件名}"`（`routes_rag.py:47`），**未保存 document_id**，同名文件会互相混淆 |
| 保留页码 | ❌ | PDF 提取时页码信息已丢失，`Chunk` 无 `page` 字段，`metadata` 永远是 `{}` |
| 不同文档类型不同分块策略 | ❌ | 所有格式走同一个 `secure_chunk` |
| 重复分块问题 | ⚠️ 有（可解释的重叠） | overlap 设计本身会带来重叠，这是预期行为；**未发现因算法错误导致的额外重复或内容丢失**：实测「甲×250 + 。 + 乙×500」（751 字符）切成 3 段 `[251, 400, 220]`，区间 `[0,251) [191,591) [531,751)`，相邻 chunk 恰好重叠 60 字符，总字符 871（原文 751，差 120 = 2×60 overlap），`乙` 出现 560 次（原文 500 + 60 overlap + 60 overlap 边界内的重复计数），**属重叠设计所致，不是 bug**。所有 chunk 均为原文子串（`all chunks substrings of original` = True）。设计不足在于：overlap 固定 60 字符、无"overlap ≤ overlap 参数"的不变量测试 |
| 内容丢失 | 基本无 | 实测 4 组样本：chunk 总字符数 ≥ 原文，未发现丢字；但**空 chunk 被过滤**（`[c for c in chunks if c]`），若某段只有空白会被静默丢弃 |
| 段落/标题信息 | ❌ | `Chunk.metadata` 字段存在但从未被填充（始终 `{}`） |

实测记录（`KnowledgeRetriever()` 默认参数）：
- `len(text) <= 400` → 1 个 chunk，原样返回。
- 中文长文（1999 字符，含 3 个 `。`）→ 6 个 chunk，长度 `[400,400,321,400,400,379]`，总字符 2298（原文 1999，差 299 为 5 处 overlap 中未满 60 的部分，属重叠设计）。
- 纯英文 `"word "*200`（1000 字符，无可断标点）→ 3 个 chunk `[399,399,319]`，按 400 窗口硬切；`"甲乙丙丁戊己庚辛壬癸"*120`（1200 字符）→ 4 个 chunk `[400,400,400,180]`，区间 `[0,400) [340,740) [680,1080) [1020,1200)`，相邻恰好重叠 60、无丢字。
- 带句号的文本 → 切点落在句子后半段时会提前断句（预期行为）；无额外重复或丢失（所有 chunk 均为原文子串）。

---

## 4. 向量检索与召回

实现：`KnowledgeRetriever.retrieve(query, chunks, top_k=4, course_id=None)`（`retriever.py:47-79`）与 `routes_rag.py:56` 的 `/api/knowledge/search`（固定 `top_k=5`）。

| 检查项 | 现状 | 实现/缺失说明 |
| --- | --- | --- |
| 向量相似度算法 | ❌ 无向量 | 用的是**词法命中率**：`score = hits / len(q_tokens)`，`hits` = 查询 token 中出现在 chunk 文本（小写化后子串匹配）里的个数 |
| Top-K | ✅ 有参数 | `retrieve(top_k=4)`，`CourseKnowledgeService.for_teaching/for_evaluation` 用 3，`/search` 用 5 |
| 相似度阈值 | ❌ 无 | 只要 `hits > 0` 就保留；`hits == 0` 直接丢弃（等效阈值 >0） |
| Metadata Filtering | ❌ | 无字段级过滤；仅有 `course_id` 一个硬编码的"范围过滤"（且 `chunk.course_id` 为空时会放行，见 §6） |
| 混合检索（关键词+向量） | ❌ | 只有关键词（子串）检索，没有向量那一半 |
| Rerank | ❌ | 无任何 rerank 模型/调用 |
| 查询改写 / 多路召回 | ❌ | 无 |
| 中文分词 | ❌ | `re.findall(r"[\u4e00-\u9fff]{2,}", query)` 把连续中文当成**一个长 token**：查询"快速排序的时间复杂度"会变成一个整串 token，只要 chunk 里不是原样出现这整串就 0 命中。单字查询（如"排"）永远返回 `[]` |

实测记录：
- chunk 含"快速排序是一种分治算法。时间复杂度为 O(n log n)。"，查询"快速排序 时间复杂度"（两个 token 都命中）→ `score=1.0`。
- 查询"量子力学" → `[]`（0 命中被丢弃，**这是"无结果"路径，但仅体现在接口返回空数组**）。
- 单字查询"排" → `[]`。

**设计 vs 实现**：`retriever.py` 注释写着"Phase 1 implementation: keyword/BM25-like lexical retrieval … A pgvector-backed retriever can be plugged in later behind this same interface"。**BM25 并未实现**（无 TF-IDF、无文档频率、无长度归一），只是"子串命中比例"。pgvector 属于**仅有设计方案**。

---

## 5. RAG 与 AI 教学系统的集成

这是审计中最关键的发现：**检索结果根本没有进入 AI 教学对话**。

| 检查项 | 现状 | 证据 |
| --- | --- | --- |
| AI 学习对话是否检索课程资料 | ❌ 否 | 全仓 grep `for_teaching\|for_evaluation\|collect_teaching`：**只有定义、没有任何调用点**。`TutorService.__init__` 里 `self.knowledge = CourseKnowledgeService()` 被赋值后**从未被使用**（`tutor_service.py:53`）；`workflow.py` 导入 `Chunk`/`CourseKnowledgeService` 但同样无调用 |
| 检索结果如何进入模型上下文 | 不进入 | `build_tutor_context()`（`prompts.py:17-45`）的「课程材料」来自 `kp_content`（知识点自身的 `content` 或 `summary`，截断 4000 字符），不是检索命中段落。`TutorContext.teaching_material` / `evaluation_material` 字段定义了但从未被填充 |
| 展示引用来源 | ❌ 否 | 响应模型（`Message`/`EvaluationOut`/`ReportOut`）没有 `citations`/`sources` 字段；前端检索不到 `/api/knowledge/search` 的调用（前端 `src` 里 grep `/knowledge` 只命中 `courses/knowledge-points` 的 CRUD，不是 RAG 端点） |
| 定位原始文档及页码 | ❌ 否 | `Chunk` 无 `document_id`/`page`；`source` 只是 `upload:文件名` 字符串 |
| 检索结果为空时的处理逻辑 | ⚠️ 仅 API 层 | `/api/knowledge/search` 命中为 0 返回 `results: []`，无提示文案、无降级策略；**教学对话路径不存在"结果为空"分支**（因为不检索） |
| 避免模型脱离资料胡乱回答 | ⚠️ 仅有 Prompt 约束 | `TEACHER_SYSTEM` 第 9 条写着"必须基于给出的课程材料，不要编造"（`prompts.py:14`），且 `build_tutor_context` 在无材料时写"（无额外材料，依据知识点标题与常识性教学内容）"——**这实际上允许模型凭常识回答**，不是严格 grounding，也没有强制 `no-answer` 逻辑 |
| 课程/章节/知识点范围内检索 | 部分/名义 | `retrieve()` 支持 `course_id`；`Chunk` 有 `knowledge_point_id` 字段但 `retrieve()` **不用它做过滤**；`upload` 接口接收 `knowledge_point_id` 表单字段并写入 chunk，但检索时不按知识点过滤、也无章节字段 |

**影响**：用户在工作台里看到的 AI 回复完全不受上传文档影响；上传文档的唯一用途是 `GET /api/knowledge/search?q=&course_id=` 这个调试型接口（且仅内存有效）。

---

## 6. 数据库与数据隔离

当前数据库（`itutor_dev.db`）实际表：`answer_evaluations, chapters, courses, evaluation_rubrics, knowledge_mastery, knowledge_points, learning_evidence, learning_reports, learning_sessions, learning_tasks, mastery_history, messages, model_usage_logs, questions, roles, user_learning_preferences, users`。**无任何文档/分块/向量表**。

| 对象 | 存储位置 | `user_id` | `course_id` | `document_id` | 隔离结论 |
| --- | --- | --- | --- | --- | --- |
| 文档（上传原件） | ❌ 不存（未落盘、未入库） | 无 | 无 | 无 | 无隔离可言 |
| 文档分块 | 进程内存 `routes_rag._documents: dict[course_id, list[Chunk]]` | **无** | 有（dict key + chunk.course_id） | 无 | ⚠️ 见下 |
| Embedding | 不存在 | — | — | — | — |
| 知识点内容（实际进入 prompt 的"材料"） | `knowledge_points` 表 | 无（挂在课程下） | 有 `course_id` | — | 见下 |

**隔离风险（当前实现中的真实缺陷）**：

1. **上传端点只校验"课程归属"，但检索端点不校验课程可见性**：`GET /api/knowledge/search?course_id=任意值` 只要求登录（`get_current_user`），**不校验该课程是否属于当前用户或是否公开**。任何登录用户知道别人的 `course_id` 就能检索其内存中的上传分块内容。这是跨用户资料泄露路径。
2. **`retrieve()` 的过滤条件过宽**：`if course_id and chunk.course_id and chunk.course_id != course_id: continue` —— 如果某个 chunk 的 `course_id` 为 `None`（例如未来从别处构建的 chunk），它不会被过滤掉，会混入任何课程的检索结果。当前上传路径总是传了 `course_id`，所以暂时只影响未来扩展。
3. **内存字典无上限、无清理**：不同用户上传同一 `course_id`（共享 seed 课程 `owner_teacher_id IS NULL` 允许所有人上传）会混在同一个 key 下。`routes_rag.upload` 的归属判定 `course.owner_teacher_id not in (None, user.id)` 意味着**共享课程的 owner 为 None 时，任何登录用户都能往里上传**，并且这些内容会被其他人搜到。
4. **知识点材料**：`knowledge_points` 没有 `user_id`，只有 `course_id`；教学会话的 `kp.content` 是所有能访问该课程的人共享的。个人自建课程通过 `courses.owner_teacher_id = user.id` 归属，课程接口有归属校验（已有测试覆盖 course/kp 的 403），但**不在本次 RAG 内存检索路径的校验范围内**。

---

## 7. RAG 测试情况

现有测试目录 `backend/tests/`：`conftest.py`、`test_api_flow.py`、`test_evaluators.py`，共 **32 项全部通过**（`python -m pytest -q`）。

| 测试维度 | 是否有测试 | 说明 |
| --- | --- | --- |
| 文档解析准确性（PDF/DOCX/TXT/MD） | ❌ 无 | tests 中 grep `upload`/`extract_text`/`routes_rag` 均无命中 |
| 分块质量 | ❌ 无 | 无 `secure_chunk` 相关用例 |
| 检索召回率 | ❌ 无 | 无 `retrieve` 相关用例 |
| 检索结果相关性 | ❌ 无 | — |
| 引用来源准确性 | ❌ 无 | 功能本身不存在，无引用可测 |
| 多用户数据隔离 | ❌ 无（RAG 维度） | 现有隔离测试只覆盖课程 CRUD（`test_api_flow.py:347` 等），不覆盖 `/api/knowledge/search` |
| API 不可用时的异常处理 | ❌ 无 | RAG 无外部 API 调用，故不存在此测试；LLM 侧有 402/422 强制校验测试（`test_ai_access_requires_own_verified_api_key`、`test_invalid_api_key_is_reported_and_keeps_ai_blocked`） |

> 诚实结论：**RAG 相关测试数为 0。** 本次审计的实测数据（分块长度、重复率、空结果行为）为审计过程临时脚本所得，未写入测试套件。

---

## 8. 问题清单（P0 → P3）与后续开发顺序

### P0 — 必须立即处理（安全/误导性风险）

| # | 问题 | 位置 | 建议 |
| --- | --- | --- | --- |
| P0-1 | **`/api/knowledge/search` 跨用户泄露**：只校验登录，不校验 `course_id` 归属；且共享课程（owner 为空）任何登录用户可上传/检索 | `routes_rag.py:56-72`、`upload:39-40` | 检索前校验课程可访问性（与 `courses` 接口同样的归属/公开规则）；共享课程须明确"只读/谁可上传"策略；最好直接下线该接口或迁移到带权限的文档模型后再开放 |
| P0-2 | **上传资料只存在内存，重启即失**：无持久化，无 `document_id` | `routes_rag.py:19 _documents` | 建 `documents` + `document_chunks` 表（含 `user_id`、`course_id`、`knowledge_point_id`、`page`、`source`、`content`、`embedding`、`model_name`）；上传原文可落盘或存 blob |
| P0-3 | **RAG 与 LLM Key 强制规则尚未对齐**：RAG 没有独立校验；未来实现 embedding 时必须做到：无 Key/未验证 → 402（复用 `LLMNotConfiguredError` 语义），embedding API 失败 → 明确报错（不得静默返回空结果伪装成功），检索为空 → 明确返回"未检索到资料"且**不给模型伪造引用** | — | 为 Embedding 增加账号级配置（或明确复用 `users.llm_*` 并允许"embedding 服务商=chat 服务商"），`requires_embedding_configured` 依赖与 `require_llm_configured` 同构 |
| P0-4 | **AI 教学对话没有接入检索**，但界面/文档存在"课程资料"话术，易造成"已有 RAG"误解 | `tutor_service.py:53`（`self.knowledge` 未用）、`prompts.py:14,40` | 二选一：要么在 `_llm_feedback`/`_explanation_text`/`request_hint` 中真实调用检索并把命中片段带引用注入 prompt；要么在文档/界面明确标注"当前未启用文档检索" |

### P1 — 检索质量的基础补齐

| # | 问题 | 建议 |
| --- | --- | --- |
| P1-1 | 无 Embedding、无向量库 | 用现有 `openai` SDK（已装）实现 `EmbeddingProvider`：`POST {base_url}/embeddings`；SQLite 开发期可先将向量以 JSON/FLOAT 列表存库（规模小），Postgres 再用 `pgvector`；`embedding_model/base_url/api_key` 配置复用/新建 |
| P1-2 | 中文分词失真（整串中文当一个 token；单字查询 0 命中） | 至少改为 `jieba` 或按 2-gram 切分；或直接用向量检索替代词法检索 |
| P1-3 | 分块无语义结构、无页码、无 document_id | 分块改为按标题（Markdown `#`）/段落递归切分；PDF 按页提取保留 `page`；chunk 记录 `document_id`、`page`、`heading_path` |
| P1-4 | 分块粒度与可配置性不足（非算法 bug）：`size=400`、`overlap=60` 硬编码、按字符计（非 token）、无 overlap 上限/无丢字不变量测试；当前实测无丢字、无错误重复（重叠 60 为设计） | 将 `size/overlap` 提升为可配置；补不变量测试（所有 chunk 拼接覆盖原文、无丢字、相邻 overlap ≤ 设定值）；随 P1-3 改为结构化分块 |
| P1-5 | 无引用来源/页码 | 消息/报告 schema 增加 `citations: [{document_id, source, page, snippet}]`；仅当实际命中时才写入 |

### P2 — 检索能力增强（按需）

| # | 问题 | 建议 |
| --- | --- | --- |
| P2-1 | 无相似度阈值 | 引入 cosine 阈值（可配置，如 0.35～0.5），低于阈值视为未命中 |
| P2-2 | 无 metadata filtering | 支持 `course_id` / `chapter_id` / `knowledge_point_id` 过滤（当前只有 course 一次过滤且条件过宽） |
| P2-3 | 无混合检索 | 向量 + BM25/关键词双路，RRF 融合 |
| P2-4 | 无 Rerank | 可选接 `bge-reranker` 或 cross-encoder；小规模可先不做 |
| P2-5 | 无查询改写/多路召回 | 教学场景可在 `_llm_feedback` 前用用户问题+evaluation 摘要拼查询；多路召回优先级最低 |

### P3 — 工程化与体验

| # | 问题 | 建议 |
| --- | --- | --- |
| P3-1 | 无 OCR、DOCX 实体解码、MD 标题解析 | 视需求补 `pytesseract`/`python-docx` |
| P3-2 | 无文档管理（列表/删除/重建索引）接口 | 补 `GET/DELETE /api/knowledge/documents` 与重建索引 |
| P3-3 | 无 RAG 测试 | 见 §7 维度：解析、分块不变量、隔离（跨用户不能检索）、空结果、embedding 失败报错 |
| P3-4 | `pyproject.toml` 未声明 `fitz`/`pymupdf` | 显式加入依赖（当前靠环境碰巧安装） |
| P3-5 | `uploads/` 配置项未使用 | 决定原文件是否落盘 |

### 推荐开发顺序

1. **P0-1 + P0-2 + P0-4（安全与诚实性先行）**：先堵住 `/knowledge/search` 跨用户读取、把分块迁到数据库（`documents`/`document_chunks`），并在 UI/README 里如实标注"当前 RAG 为未启用/实验状态"，避免误导。
2. **P0-3 + P1-1（Embedding 与强制校验对齐）**：账号级 Embedding 配置 + `EmbeddingProvider`（失败必报错，不伪装成功）+ 向量存储（SQLite 存 JSON 向量，Postgres 上 pgvector）。
3. **P1-3 + P1-4（分块重做 + 不变量测试）**：结构化分块、页码/标题、document_id；把 `size/overlap` 提为可配置并补不变量测试。
4. **P1-2 + P1-5 + 接入教学（真实 RAG 闭环）**：检索进入 `_llm_feedback` / `_explanation_text` / `request_hint` 的上下文，带引用；无命中时明说"未检索到相关资料"。
5. **P2**：阈值、metadata filtering、混合检索、rerank 视数据量再上。
6. **P3**：格式增强、文档管理、测试补齐、依赖声明。

---

## 9. 审计执行记录（可复核）

- `python -m pytest -q` → **32 passed**（RAG 相关用例 0 个）。
- `sqlite3` 列出 `itutor_dev.db` 表 → 无文档/分块/向量表；`backend/uploads/` 不存在。
- 全仓 grep：`pgvector` 仅出现在 `pyproject.toml:22`；`embedding` 仅出现在 `config.py:47-50`、`.env.example`、`pyproject.toml`；`for_teaching`/`for_evaluation`/`collect_teaching` 仅有定义无调用。
- 实测脚本（`KnowledgeRetriever`）：分块长度与重叠（`"甲"*250+"。"+"乙"*500` → 3 段 `[251,400,220]`，区间 `[0,251) [191,591) [531,751)`，相邻重叠 60、无丢字、所有 chunk 为原文子串）、中文整串 token 导致 0 命中、单字查询返回 `[]`、DOCX/PDF 提取样例均成功（失败 PDF 返回空串）。
- 实测环境：`fitz`(PyMuPDF)、`langgraph`、`openai`、`pgvector`、`docx` 已安装；`langchain`、`chromadb`、`faiss`、`pypdf` 未安装。
