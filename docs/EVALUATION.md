# 评测与证据

## 如何判断结果

离线回归检查确定的业务规则，例如路线是否对应当前地点、预订费用是否重复计入、版本冲突是否拒绝写入。真实规划另用固定案例记录结果，检查交通证据、时间约束和调用成本。单元测试通过率不能代表用户满意度。

## 三种结果

| 结论 | 含义 |
| --- | --- |
| 任务完成 | 后台任务完成并保存了结果 |
| 参考检查通过 | 符合该版本支持的地点、时间、预算和用户约束检查 |
| 实际可执行 | 还需要官方开放、预约、票种及必要的实际预订条件等证据 |

评测器位于 `backend/eval/run_eval.py`。真实生成流程覆盖持久任务、Agent、地点与交通、费用参考、保存和结果读取。评估脚本使用隔离存储，避免写入用户行程。

## 本地离线检查

基于 `770a1dc` 的精简版在独立 Python 环境完成依赖安装和 `pip check`。后端 723 项测试、六步隔离演示、前端 28 个文件共 149 项测试通过，类型、生产构建和包体积检查通过。清理前后对比了完整 OpenAPI 定义，51 条路径及模型一致。备用图使用模拟节点验证了四路汇合。此次检查未调用真实供应商。

后端在 `backend` 目录运行：

```powershell
.\venv\Scripts\python.exe -X utf8 -m unittest discover -s tests
```

前端在 `frontend` 目录运行以下命令。

```powershell
npm test
npm run build
```

前端测试使用可直接运行 TypeScript 的 Node 环境；本地检查环境为 Node 24.15.0、Python 3.12.3。`npm run build` 包括类型检查、生产构建和包体积门槛。

## 真实生成评估

真实评估会使用配置中的模型与地图服务，可能产生接口费用，不作为普通离线检查的一部分。只跑一个公开案例的示例，在 `backend` 目录运行：

```powershell
.\venv\Scripts\python.exe -X utf8 -m eval.load_eval --repeat 1 --cases candidate-bj-history-2d --case-file eval/candidate_quality_cases.json --capture-schedules
```

报告生成在 `backend/eval/results/`。该脚本最多使用两个配置的任务执行槽；运行前核对配置与配额。它不是 HTTP 压测，单个案例不能证明 p95 或整体准确率。

## 可复查的公开摘要

- [杭州演示记录](../backend/eval/evidence/demo-observations.json)涵盖成功与失败样本。
- [未来日期案例](../backend/eval/latency_cases.json)和[后台耗时观察](../backend/eval/evidence/latency-20261104-observation.json)用于复查阶段耗时、调用和缓存。样本数量不足以推算线上 p95。
- [历史评测记录](archive/EVALUATION_2026-11.md)保存每轮用例、环境、指标与局限。查看当前发布情况请读[项目状态](STATUS.md)。

比较两个版本时，固定输入、模型、缓存策略和外部服务条件，同时记录失败数、总耗时和用量回传完整性。原始报告保留在本机，公开摘要采用[脱敏导出流程](RUNNING.md#离线导出公开评测摘要)。
