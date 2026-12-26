# 旅途有方维护指南

先看 [当前状态](docs/STATUS.md) 和 [架构](docs/ARCHITECTURE.md)，再核对工作区与实际调用方。归档文档用于追溯旧设计。

## 从入口追踪功能

- 页面位于 `frontend/src/views/`，按页面实例管理的状态放在 `frontend/src/composables/`。首页由 `useTripForm` 管理草稿和攻略，`useTripIntake` 处理需求与预算追问，`usePlanningRun` 提交和恢复新规划。
- 结果页由 `useTripDraft` 管理拖拽和撤销，`useTripAssistant` 协调对话及方案采用，`useTripRuns` 跟踪已有行程的任务。逐日展示与地图路线在 `utils/dayPresentation.ts`。
- FastAPI 入口为 `backend/app/api/main.py`。持久行程经 `saved_trips.py` 进入任务系统。同步兼容接口在 `trip.py`，外部客户端也可能使用。
- 默认规划器为 `agents/travel_agent.py`。备用规划器 `agents/langgraph_planner.py` 同时提供默认流程复用的解析、模型和餐饮逻辑。旧 HelloAgents 引擎需要单独的兼容环境。
- 修改模型输入看 `agents/planning_context.py`，修改工具及批次计数看 `agents/travel_tools.py`，修改候选回填与旧地点事实保留看 `agents/plan_evidence.py`。保留已有图节点名称和检查点状态字段。

## 修改时重点检查

- 保留旧行程读取、版本恢复、预订账本、取消和重试语义。采用方案时验证归属、基础版本及任务状态。
- 地点身份、真实交通和供应商报价要有来源。缺失耗时和金额保留未知状态。已保存的路线与当前地点不一致时提示重新校验。
- 清理前核查动态导入、图节点、路由、Vue 模板和测试引用。不要将本机配置、行程库、日志或私有报告写入版本库。

## 验证

按[运行说明](docs/RUNNING.md)准备环境，在后端目录运行以下离线检查。

```powershell
.\venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
.\venv\Scripts\python.exe -X utf8 -m eval.demo_journey --report var/demo-journey.json
```

在前端目录执行 `npm test` 和 `npm run build`。变更依赖时用独立环境安装并运行 `python -m pip check`。接口调整需核对 OpenAPI、前端类型与旧数据兼容性。

功能变化更新对应主题文档。区分本地回归、供应商实测和已发布版本，记录方法见[评测](docs/EVALUATION.md)。
