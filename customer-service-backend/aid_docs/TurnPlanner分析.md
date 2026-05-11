# TurnPlanner 分析

`TurnPlanner` 承担的是**意图理解 + 路由决策**的职责。每收到一条用户消息，它综合当前所有的上下文信息，通过 LLM 推理出一个 `TurnPlan`（本轮计划），回答一个核心问题：

> **这条消息，用户想干什么？我应该走哪个轨道来处理它？**

## 输入：把"现场全貌"拍给 LLM

`build_prompt_inputs` 方法是整个上下文的组装工厂，拼装了 6 类信息：

| 输入 | 含义 |
|------|------|
| `current_conversation` | 历史对话转录（最近 20 轮） |
| `user_message` | 当前用户说的话 |
| `active_task_json` | 当前有没有正在执行的业务任务？走到哪一步了？在等哪个槽位？ |
| `interrupted_tasks_json` | 有没有被挂起的任务（比如问知识库时暂停了退货流程） |
| `available_flows_json` | 系统有哪些能力（退货流程、查物流、推荐商品……） |
| `knowledge_intents_json` | 系统能回答哪些类型的知识问题 |
| `focused_object_json` | 用户当前聚焦的业务对象（订单/商品） |

## 推理：LLM 做分类决策

这些信息塞进 prompt 模板后，LLM 判断用户意图属于三个轨道之一：

```
用户: "我的订单到哪了？"
        ↓ TurnPlanner.predict()
  TurnPlan { track: "task", flow_id: "logistics_tracking", ... }

用户: "退货政策是什么？"
        ↓ TurnPlanner.predict()
  TurnPlan { track: "knowledge", intent: "return_policy", ... }

用户: "你好啊"
        ↓ TurnPlanner.predict()
  TurnPlan { track: "chitchat", ... }
```

## 输出：不是最终回复，是"行动计划"

`TurnPlan` 不是给用户看的消息，而是给引擎看的指令——告诉引擎接下来该调用 `TaskHandler`、`KnowledgeHandler` 还是 `ChitchatHandler`。

## 一句话

`TurnPlanner` 就是**基于 LLM 的路由器**——它不是看消息内容直接找关键词，而是把整个对话上下文交给 LLM 做一次完整的语义理解，输出一个结构化的行动决策。
