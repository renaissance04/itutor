# ITutor 2.0 — AI 苏格拉底式教学与个人知识库

ITutor 是一个「基于互动交流的智能教学与学习过程评价」平台：学生通过对话式学习知识点，AI 教师用苏格拉底式提问引导思考，系统对每次作答给出五维能力评价与可解释的掌握度，并支持上传个人学习资料形成 **AI 可检索引用的个人知识库（RAG 2.0）**。

## 功能特性

- **AI 对话教学**：基于 LangGraph 的教学编排（分析回答 → 决策教学动作 → 生成反馈/追问/提示/概念解释），支持提示分级、重新生成、结束学习生成报告。
- **五维能力评价与掌握度**：概念 / 原理 / 代码 / 应用 / 迁移五维评分与可解释掌握度算法、学习证据追踪、学习报告。
- **课程与知识点管理**：课程、章节、知识点、题目与评分标准；学习档案、学习进度与报告。
- **个人知识库（RAG 2.0）**
  - 支持 TXT / Markdown / DOCX 上传（单/多文件、拖拽），自动完成解析 → 清洗 → 结构化分块 → 生成向量 → 持久化 → 建立索引。
  - 三种资料作用域：**个人通用知识库**（不关联课程，可跨课程检索）、**课程知识库**（仅本课程内检索）、**知识点资料**（优先服务指定知识点，并遵循知识点/章节/课程继承规则）。
  - AI 教师每轮作答前通过统一的 `RetrievalService` 检索当前用户自己的资料，回复中附带可核验的引用（来源文件、标题路径、片段、相似度、作用域），引用展示可区分个人知识库 / 课程知识库 / 知识点资料；无命中时如实提示，不伪造引用。
  - 权限严格按 `user_id` 隔离：文档、分块、向量、会话、引用均不可跨用户访问。
- **按账号配置 LLM Key**：每个账号在「我的 API 配置」中填写并验证自己的 OpenAI 兼容大模型 Key（如 DeepSeek），后端加密存储，不随响应返回明文。
- **平台级 Embedding 配置**：由服务端 `EMBEDDING_*` 统一配置向量化服务，对所有用户的文档索引起作用。

## 技术栈

| 层 | 技术 |
| --- | --- |
| 后端 | Python 3.12+、FastAPI、SQLAlchemy 2 (async)、Alembic、Pydantic v2、LangGraph、numpy（余弦检索）、SQLite（开发）/ PostgreSQL（可选） |
| 前端 | React 19、TypeScript、Vite 6、Tailwind CSS、TanStack Query、React Router、ECharts、Zustand |
| Embedding | OpenAI 兼容 `POST /embeddings`；本地开发可用仓库自带 CPU 服务（`bge-small-zh-v1.5`，512 维 ONNX 量化，可选） |

## 目录结构

```
itutor/
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI 路由：auth / courses / sessions / learning / documents / retrieval / rag / health
│   │   ├── services/       # TutorService、ModelProvider、EmbeddingProvider、报告/仪表盘等
│   │   ├── knowledge/      # RAG 2.0：解析、结构化分块、向量存储、统一检索、文档生命周期、作用域
│   │   ├── evaluators/     # 五维评价、掌握度算法
│   │   ├── agents/         # LangGraph 教学编排与提示词
│   │   ├── strategies/     # 教学决策规则
│   │   ├── models/ repositories/ schemas/ core/ tasks/
│   ├── alembic/            # 数据库迁移（head: a1c2b3d4e5f6）
│   ├── scripts/local_embedding_server.py  # 可选的本地 Embedding 服务
│   ├── tests/              # pytest 测试（105 passed）
│   ├── pyproject.toml
│   └── .env.example
├── frontend/
│   ├── src/pages/          # 登录、概览、课程、AI 工作台、我的知识库、报告、档案、API 配置
│   ├── src/features/documents/   # 知识库文档面板与详情
│   ├── src/features/workbench/   # 对话界面与引用展示
│   ├── src/services/ src/types/ src/components/ src/layouts/ src/stores/
│   ├── package.json / vite.config.ts / tsconfig.json
├── docs/                   # 设计、审计、验收与功能报告
├── .gitignore
└── README.md
```

## 快速开始

前置：Python ≥ 3.12、Node.js ≥ 18（建议 20+）、npm。

### 1. 后端

```bash
cd backend
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS / Linux:        source .venv/bin/activate
pip install -e ".[dev]"          # 如需运行本地 Embedding 服务，改用 pip install -e ".[dev,local-embedding]"

cp .env.example .env             # Windows: copy .env.example .env
# 按需编辑 .env（见下方「配置说明」）；本地开发默认 SQLite，可先不改

python -m alembic upgrade head   # 初始化数据库表结构（backend/itutor_dev.db）
python -m app.tasks.seed         # 写入演示账号与示例课程
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

- 健康检查：`GET http://127.0.0.1:8000/api/health`
- 接口文档：`http://127.0.0.1:8000/docs`

> 注：上表命令均在 `backend/` 目录下执行（`.env` 中 SQLite 路径为相对路径 `./itutor_dev.db`）。

### 2. Embedding 服务（二选一）

**A. 使用任意 OpenAI 兼容 Embedding 服务（推荐）**：在 `.env` 填写 `EMBEDDING_BASE_URL`、`EMBEDDING_API_KEY`、`EMBEDDING_MODEL`（必要时 `EMBEDDING_DIMENSIONS`），例如：

```dotenv
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_API_KEY=sk-...
EMBEDDING_BASE_URL=https://api.openai.com/v1
EMBEDDING_DIMENSIONS=0
```

**B. 本地离线 Embedding 服务（无需外部 Key）**：

```bash
cd backend
pip install -e ".[local-embedding]"     # 安装 onnxruntime
python scripts/local_embedding_server.py --port 8099
```

对应的 `.env` 配置（`.env.example` 中也有注释示例）：

```dotenv
EMBEDDING_MODEL=bge-small-zh-v1.5
EMBEDDING_API_KEY=local-dev-key
EMBEDDING_BASE_URL=http://127.0.0.1:8099/v1
EMBEDDING_DIMENSIONS=512
EMBEDDING_MIN_SCORE=0.45
```

本地服务需要 `backend/local_embedding/model/` 下的 4 个文件：`config.json`、`tokenizer.json`、`tokenizer_config.json`、`model_quantized.onnx`（`BAAI/bge-small-zh-v1.5` 的 ONNX 量化版，约 24MB，512 维）。模型权重未纳入仓库（见 `.gitignore`），请从 Hugging Face（`BAAI/bge-small-zh-v1.5` 或社区 ONNX 量化版本如 `Xenova/bge-small-zh-v1.5`）下载后放入该目录；也可以完全跳过本地服务，改用方案 A。

### 3. 前端

```bash
cd frontend
npm install
npm run dev          # http://localhost:5173 ，/api 已由 Vite 代理到 http://127.0.0.1:8000
```

其他脚本：`npm run typecheck`（TS 类型检查）、`npm run build`（生产构建）、`npm run preview`。

### 4. 演示账号与首次使用

- seed 脚本创建演示账号：`student1`、`student2`、`student3`，密码为 `<用户名>123`（如 `student1123`），登录后显示为「小明 / 小红 / 小刚」。
- 使用 AI 教学前，需登录后在左侧「我的 API 配置」填写并验证**自己账号的** OpenAI 兼容大模型 API Key（页面提供 DeepSeek 等预设）。未配置时 AI 相关接口返回 402 `llm_not_configured`。
- 在「我的知识库」或课程详情页上传资料即可体验 RAG；个人通用知识库资料可在任意课程的学习中被 AI 检索并引用。

## 测试

```bash
cd backend
python -m pytest -q          # 105 passed, 1 warning（fitz 弃用提示）
```

- 后端测试使用测试替身（Fake LLM / Fake Embedding），不访问外部网络；覆盖解析/分块、向量存储与检索、Tutor 引用校验、个人知识库作用域、权限隔离、删除同步、重复上传幂等等。
- 前端目前未配置自动化测试框架，使用 `npm run typecheck` 与 `npm run build` 做静态与构建校验。

## 配置说明

所有后端配置见 `backend/.env.example`（复制为 `.env` 后生效），常用项：

| 变量 | 说明 |
| --- | --- |
| `DATABASE_URL` | 默认 `sqlite+aiosqlite:///./itutor_dev.db`；可切换 PostgreSQL（`postgresql+asyncpg://...`，需 `pip install -e ".[postgres]"`） |
| `JWT_SECRET` | JWT 签名密钥；**同时用于派生数据库内 LLM Key 的加密流密钥**，生产必须改为足够长的随机串；修改后已保存的旧 LLM Key 需重新填写 |
| `LLM_*` | 服务端默认大模型配置（登录用户仍以各自配置的 Key 为准） |
| `EMBEDDING_*` | 平台级向量化服务：`MODEL / API_KEY / BASE_URL / DIMENSIONS / MIN_SCORE / TOP_K / BATCH_SIZE` 等；`EMBEDDING_MIN_SCORE` 需按所选模型校准 |
| `RETRIEVAL_MAX_INJECTED*` | 注入 AI 提示词的最大引用块数与字符数 |
| `UPLOAD_MAX_MB` / `UPLOAD_DIR` | 上传大小上限（默认 20MB）与本地存储目录（默认 `./uploads`） |
| `CORS_ORIGINS` | 允许的前端来源，默认 `http://localhost:5173,http://127.0.0.1:5173` |

`.env`、`itutor_dev.db`、`uploads/`、`local_embedding/` 均已被 `.gitignore` 排除，只存在于本地。

## 文档

- `docs/RAG2_DESIGN.md` — RAG 2.0 设计文档（文档处理、分块、向量、检索、Tutor 集成与硬性规则）
- `docs/ITUTOR_RAG_IMPLEMENTATION_AUDIT.md` — RAG 2.0 实现审计
- `docs/ITUTOR_RAG_ACCEPTANCE_REPORT.md` — RAG 2.0 独立验收报告
- `docs/ITUTOR_PERSONAL_KNOWLEDGE_BASE_REPORT.md` — 个人知识库功能扩展报告（数据库/API/前端/检索范围/测试）
- `docs/ITUTOR_HANDOFF.md` — 早期项目审计记录（历史文档，其中“RAG 未实现”等结论仅代表审计当时状态）

## 协作说明

- **分支与提交**：建议从 `main` 切出功能分支（如 `feat/xxx`、`fix/xxx`），提交信息说明「做了什么 / 为什么」，合并前发起 Pull Request 并确认 CI/本地测试通过。
- **数据库迁移**：模型变更必须通过 Alembic（`cd backend && python -m alembic revision --autogenerate -m "..."`），并保证 `upgrade` 幂等、兼容旧数据（参考 `alembic/versions/a1c2b3d4e5f6_personal_knowledge_base.py`）；不要只依赖启动时的 `create_all`。
- **测试要求**：后端新增/修改逻辑需补 `backend/tests/` 用例并保证 `python -m pytest -q` 全绿；前端改动至少保证 `npm run typecheck` 与 `npm run build` 通过。
- **代码风格**：后端遵循 `pyproject.toml` 中 ruff 行宽 100；前端保持 TypeScript 严格类型（`npm run typecheck`）。
- **安全红线**：
  - 不要提交 `.env`、`*.db`、用户上传文件、模型权重、`node_modules`、`dist` 等本地文件；不要在代码、日志、文档中写入真实的 API Key 或 Token。
  - 所有权限检查必须在后端实现（`user_id` 为第一隔离键），不能只靠前端隐藏。
  - RAG 检索不得降级为关键词伪造来源；Embedding 失败或无命中时必须如实提示，不得编造引用。
- **问题反馈**：提交 Issue 时请附复现步骤、期望/实际结果、相关日志（请先脱敏 Key 与个人信息）。
- **许可证**：如需公开发布，请补充 `LICENSE` 文件。
