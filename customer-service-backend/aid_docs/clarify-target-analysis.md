# clarify_target 全系统取值分析

## 概述

`clarify_target` 是澄清系统中标识"正在澄清什么"的字段，贯穿 validator → engine → clarify → LLM 模板全链路。

## 取值定义位置

### 1. Validator (`validator.py:_reject`)

由 LLM 规划验证失败时产生：

| `clarify_target` | `reason` | 触发场景 | 澄清消息来源 |
|---|---|---|---|
| `"primary_track"` | `"missing_track"` | LLM 未产出任何轨道 | `build_clarify_message` → "你是想先处理业务问题，还是..." |
| `"primary_track"` | `"multiple_tracks"` | LLM 同时产出多个轨道 | `build_clarify_message` → "你这次同时提到了多个方向..." |
| `"target_flow"` | `"missing_task_commands"` | task 轨道缺少有效命令 | `build_clarify_message` → fallback 匹配 `reason` |
| `"target_flow"` | `"invalid_task_commands"` | task 命令类型不合法 | `build_clarify_message` → fallback 匹配 `reason` |
| `"target_flow"` | `"multiple_task_flows"` | 同时启动多个 flow | `build_clarify_message` → fallback 匹配 `reason` |
| `"target_flow"` | `"unknown_task_flow"` | 指定的 flow 不存在 | `build_clarify_message` → fallback 匹配 `reason` |
| `"knowledge_intent"` | `"missing_knowledge_intent"` | knowledge 轨道缺少意图 | `build_clarify_message` → "你是想了解商品信息..." |
| `"knowledge_intent"` | `"unknown_knowledge_intent"` | knowledge 意图未知 | `build_clarify_message` → "你是想了解商品信息..." |
| `"focused_object"` | `"missing_focused_object"` | knowledge 意图需要聚焦对象但缺失 | `build_clarify_message` → "请先发送你想咨询的商品或订单" |

### 2. DialogueEngine (`dialogue_engine.py`)

硬编码在对象消息处理分支：

| `clarify_target` | `reason` | 触发场景 | 澄清消息来源 |
|---|---|---|---|
| `"user_intent"` | `"unclear_user_intent"` | 用户发送对象但无法确定操作意图 | `_render_object_clarify_message` 直接生成 |

## 消费位置

### 1. `build_clarify_message()` (`plan.py`)

为 LLM 澄清生成 fallback 消息。按优先级匹配：

```
clarify_target == "focused_object"    → 对象相关提示
clarify_target == "knowledge_intent"  → 知识意图提示
clarify_target == "primary_track"     → 轨道选择提示
reason == "missing_task_commands"     → 任务引导提示
reason == "missing_knowledge_intent"  → 知识引导提示
以上都不匹配                          → 通用兜底提示
```

**注意**：`"target_flow"` 和 `"user_intent"` 在 `build_clarify_message` 中**没有被显式检查**，走的是 `reason` 匹配或最终兜底。`"user_intent"` 场景不走 `build_clarify_message`（消息由 `_render_object_clarify_message` 直接生成）。

### 2. `rewrite.jinja2` (LLM 模板)

```jinja2
澄清对象：{{ clarify_target }}
```

直接将 `clarify_target` 渲染给 LLM，帮助 LLM 理解当前正在澄清什么。因此取值应该对 LLM 友好，避免系统内部术语。

## 数据流

```
validator._reject()
    │
    ├→ clarify_target → TurnPlanValidationResult
    │→ reason         → TurnPlanValidationResult
    │→ clarify_message = build_clarify_message(reason, clarify_target, state)
    │
    ▼
dialogue_engine.process()
    │
    ├→ [文本消息] validation.clarify_target → _finish_with_clarify()
    │
    ├→ [对象消息] "user_intent"             → _finish_with_clarify()
    │
    ▼
_finish_with_clarify()
    │
    ▼
clarify_responder.respond()
    │
    ├→ clarify_target → rewrite.jinja2 → LLM 改写
    ├→ fallback_message → LLM 改写
    │
    ▼
返回改写后的澄清消息
```