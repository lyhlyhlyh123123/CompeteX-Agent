# CompeteX-Agent

AI 驱动的竞品分析 Agent 协作系统。多 Agent 自动完成信息采集、维度分析、结论验证与报告生成，支持人工审核与智能重写。

## 技术栈

| 层级 | 选型 |
|:---|:---|
| 前端 | React 18 + TypeScript + Vite + Tailwind CSS + Axios |
| 后端 | Python FastAPI + Uvicorn + SQLAlchemy 2.0 |
| Agent 编排 | LangGraph + 自定义 Agent Action Protocol |
| 大模型 | OpenAI 兼容 API（AsyncOpenAI），支持火山引擎等 |
| 数据库 | PostgreSQL 16 |
| 部署 | Docker Compose（PostgreSQL） + Uvicorn 进程 |

## 依赖环境

- Python 3.12+
- Node.js 20+
- PostgreSQL 16
- Tavily API Key（网络搜索）
- 大模型 API Key（OpenAI 兼容）

## 快速启动

### 1. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env`，填入以下必填项：

| 变量 | 说明 |
|:---|:---|
| `ARK_API_KEY` | 大模型 API Key |
| `ARK_ENDPOINT_ID` | 大模型 Endpoint ID |
| `TAVILY_API_KEY` | Tavily 搜索 API Key |
| `DATABASE_URL` | PostgreSQL 连接串（默认值指向本地） |

### 2. 启动数据库

```bash
docker-compose up -d
```

### 3. 安装后端依赖

```bash
cd backend
pip install -r requirements.txt
```

### 4. 初始化数据库并启动后端

```bash
cd backend
uvicorn app.main:app --reload --port 8008
```

### 5. 安装前端依赖并启动

```bash
cd frontend
npm install
npm run dev
```

打开浏览器访问 `http://localhost:5173`。

## 目录结构

```
competex-agent/
├── backend/                        # 后端服务
│   ├── app/
│   │   ├── agents/                 # Agent 核心模块
│   │   │   ├── analysis_claims.py      # 结论生成（含 SWOT + 对比矩阵）
│   │   │   ├── analysis_clues.py       # 线索快照
│   │   │   ├── analysis_evidence.py    # 证据标准化与过滤
│   │   │   ├── analysis_integration.py # 分析流水线调度
│   │   │   ├── analysis_knowledge.py   # 知识结构化
│   │   │   ├── analysis_reduce.py      # 维度聚合
│   │   │   ├── analysis_verifier.py    # 结论验证
│   │   │   ├── collection_survey.py    # 问卷生成
│   │   │   ├── collection_interview.py # 访谈提纲生成
│   │   │   ├── dev_data_augmenter.py   # 开发数据增强
│   │   │   ├── feedback.py             # QA 反馈收集
│   │   │   ├── graph.py                # LangGraph 图定义
│   │   │   ├── information_collection.py # 信息采集编排
│   │   │   ├── orchestrator.py         # Agent 编排器
│   │   │   ├── planner.py              # 研究规划器
│   │   │   ├── protocol.py             # Agent 通信协议
│   │   │   ├── qa.py                   # 质量检查
│   │   │   ├── schema_guard.py         # Schema 校验
│   │   │   ├── state.py                # Agent 状态
│   │   │   ├── task_schema.py          # 任务 Schema
│   │   │   ├── web_discovery.py        # 网络搜索
│   │   │   ├── workflow.py             # 工作流定义
│   │   │   └── writer.py               # 报告生成
│   │   ├── db/                     # 数据库层
│   │   │   ├── session.py              # 连接管理
│   │   │   ├── models.py               # ORM 模型
│   │   │   └── crud.py                 # CRUD 操作
│   │   ├── routers/                # API 路由
│   │   │   ├── tasks.py                # 任务 API（70+ 端点）
│   │   │   └── projects.py             # 项目 API
│   │   ├── schemas/                # Pydantic 模型
│   │   │   ├── analysis_schema.py
│   │   │   ├── agent_run_schema.py
│   │   │   ├── evidence_schema.py
│   │   │   ├── knowledge_schema.py
│   │   │   ├── qa_schema.py
│   │   │   ├── report_schema.py
│   │   │   └── task_schema.py
│   │   ├── services/               # 公共服务
│   │   │   ├── llm_service.py          # 大模型调用
│   │   │   └── parser_service.py       # 文件解析
│   │   ├── tools/                  # 工具函数
│   │   │   ├── context_tools.py        # 文本分块/支撑诊断
│   │   │   ├── file_tools.py           # 文件处理
│   │   │   └── registry.py             # 工具注册
│   │   └── main.py                 # FastAPI 入口
│   ├── requirements.txt
│   └── tests/
├── frontend/                       # 前端
│   ├── src/
│   │   ├── App.tsx                     # 主应用（仪表盘/FlowCanvas/协作中心）
│   │   ├── main.tsx                    # 入口
│   │   └── styles.css                  # Tailwind + 自定义样式
│   ├── package.json
│   ├── vite.config.ts
│   └── tailwind.config.js
├── docs/                            # 设计文档
├── data/demo/                       # 示例数据
├── docker-compose.yml               # PostgreSQL 容器
├── .env.example                     # 环境变量模板
└── requirements.txt                 # Python 依赖
```

## API 概览

基础路径：`/api/tasks`

| 端点 | 说明 |
|:---|:---|
| `POST /api/tasks` | 创建分析任务 |
| `POST /{id}/analyze` | 启动分析流程 |
| `POST /{id}/review` | 审核报告（approve/reject） |
| `GET /{id}/report` | 获取最新报告 |
| `GET /{id}/evidences` | 证据列表 |
| `GET /{id}/claims` | 分析结论 |
| `GET /{id}/knowledge` | 知识库 |
| `GET /{id}/traces` | Agent 执行轨迹 |
| `GET /{id}/stream` | SSE 实时事件流 |
| `GET /{id}/survey` | 调研问卷 |
| `GET /{id}/interview/guide` | 访谈提纲 |

完整 API 文档在服务启动后可访问 `http://localhost:8008/docs`。

## Agent 工作流

```
设计阶段                  分析阶段
  Planner ──→ 问卷生成        证据标准化
             访谈提纲          线索快照
             网络搜索          维度聚合
             文件上传          知识结构化
                               结论生成 (含 SWOT + 对比矩阵)
                               结论验证
                               报告生成 → 人工审核 → 发布
                                            ↕ 打回重写
```

每个阶段完成后经过 QA 检查，不合格则打回重试（最多 3 次）。人工审核打回的报告由 LLM 自动分析反馈、路由到最合适的阶段重新执行。
