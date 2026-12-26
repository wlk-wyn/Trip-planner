# 旅途有方 · 智能旅行助手

把自然语言需求和收藏攻略转成可查看、可修改、可恢复的逐日行程。模型选择地点与建议停留，程序用地图证据和时间约束检查安排是否合理。

[打开旅行助手](https://trip-planner-5us.pages.dev/) · [发布记录与使用边界](docs/STATUS.md)

## 主要功能

- **规划旅行**：自然语言输入、详细设置、攻略正文/链接/截图来源，以及必去、可选、忽略地点。
- **阅读路线**：每日卡片、时间线、地点与地图对应、明暗模式，动效跟随系统偏好。
- **追问路线**：直接问“从酒店到雷峰塔怎么走”，查看已排行程的途经点和分段交通。
- **按需修改**：景点、餐厅、酒店的编辑与替换，询问助手，方案前后对比，版本保存与撤销。
- **检查安排**：真实交通、缓冲、三餐、固定预约和入场时段；冲突时预览提前出发、换序与可选跨日调整。
- **准备出行**：费用参考、用户住宿报价、部分官方政策来源、准备清单和导出。
- **预订记账**：查票与平台跳转、用户预订记录、实付替代参考费、取消及实际退款，版本可恢复。

## 核心工程设计

| 问题 | 处理方式 |
| --- | --- |
| 模型生成的地点和事实可能不可靠 | 按已查询 POI ID 回填，记录来源和取得时间，未知数据不冒充 0 |
| 有真实地点仍可能一天走不完 | 程序计算交通、等待、停留、餐饮和营业约束，有界修复后再校验 |
| 弱网重试、取消或并发编辑 | 稳定任务编号、持久任务、SSE/轮询、执行租约与版本检查 |
| 重复调用导致延迟和成本 | 缓存、查询合并、共享 QPS、局部 patch 和模型输入投影 |

技术栈：Vue 3 / TypeScript / Vite / Ant Design Vue；FastAPI / LangGraph / LangChain / OR-Tools / SQLite；兼容接口模型与高德地图服务。

## 快速开始

填写后端和前端环境配置；不要覆盖已有 `.env`，不要提交真实密钥。安装与排错详见[运行说明](docs/RUNNING.md)。

后端，在仓库根目录打开 PowerShell：

```powershell
cd backend
python -m venv venv
.\venv\Scripts\python.exe -X utf8 -m pip install -r requirements.txt -c constraints-demo.txt
.\venv\Scripts\python.exe -X utf8 -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

另开终端启动前端：

```powershell
cd frontend
npm ci
npm run dev
```

打开 `http://127.0.0.1:5173/`。API 文档位于 `http://127.0.0.1:8000/docs`；后端需要能访问已配置的模型和地图服务。

依赖和环境已准备时可运行 `./scripts/start-demo.ps1` 一键启动并检查。Docker Compose、邀请访问、持久卷和容器验收配置见[运行说明](docs/RUNNING.md#可部署演示配置)。离线 API 验收与五分钟流程见[演示说明](docs/DEMO.md)。

## 文档与验证

- [文档导航](docs/README.md)：按用途阅读。
- [架构](docs/ARCHITECTURE.md)：模块、规划链路与存储。
- [核心设计](docs/CORE_DESIGN.md)：排程、事实证据、费用和可靠性。
- [评测](docs/EVALUATION.md)：测试命令、真实样本与测量边界。
- [当前状态](docs/STATUS.md)：已实现能力、求职演示重点和待办。
- [求职演示](docs/DEMO.md)：五分钟操作流程与面试讲解。

历史方案、阶段验收和旧截图保留在[归档](docs/archive/README.md)。历史测试数量、单次生成耗时和离线回放均不作为当前整体准确率、生产 p95 或预订可用性的保证。
