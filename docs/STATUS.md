# 项目状态

## 已发布基线

[线上演示](https://trip-planner-5us.pages.dev/)使用 Cloudflare Pages 和 Render。提交 [770a1dc](https://github.com/wlk-wyn/Trip-planner/commit/770a1dc) 的 [GitHub 检查](https://github.com/wlk-wyn/Trip-planner/actions/runs/47666157134)和[容器验收](https://github.com/wlk-wyn/Trip-planner/actions/runs/47666157167)通过。发布时首页返回 200，后端就绪，接口定义包含修改预览和采用方案。该检查未执行线上付费查询或实际下单。

## 演示时可验证的能力

| 操作 | 观察点 |
| --- | --- |
| 从自然语言或攻略生成行程 | 任务进度、路线预览、断线恢复与逐日时间线 |
| 问“第一天哪段路最久”，再问“这段怎么走” | 使用当前已保存路线。缺失耗时单独标记，地点重名时请求补充信息 |
| 修改餐厅、景点或酒店 | 对比变更，确认后保存版本。检查固定预约与已预订地点，再尝试恢复 |
| 查票与准备出行 | 区分官方须知、第三方报价和用户实付。核对入场时间、退款、清单与导出 |

## 使用边界

浏览器凭据用于访问保存的行程。跨设备账号同步、线上存储长期保留和跨主机协调仍待验证。地图信息会变化，实时库存、下单与支付由外部平台负责。演示前请按[运行说明](RUNNING.md)检查环境。

[演示步骤](DEMO.md) · [评测方法](EVALUATION.md) · [历次优化与验收记录](archive/STATUS_2026-11.md)
