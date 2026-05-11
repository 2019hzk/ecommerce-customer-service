# process 方法三条轨道分流逻辑分析

## 入口：消息类型决定分流路径

```
process(message, state)
    │
    ├── message.type == TEXT    → 走 LLM 规划 → 三选一
    │
    └── message.type == OBJECT  → 跳 LLM 规划 → 固定走 TASK
```

## 文本消息：LLM 规划 + 验证器

```
TEXT 消息
    │
    ├→ turn_planner.predict()       ← LLM 分析意图
    │
    ├→ turn_plan_validator.validate()  ← 验证规划结果
    │       │
    │       ├── valid=False → 澄清追问（提前返回）
    │       │
    │       └── valid=True
    │               │
    │               ├── selected_track="task"      → TASK
    │               ├── selected_track="knowledge" → KNOWLEDGE
    │               └── selected_track="chitchat"  → CHITCHAT
    │
    └→ 各轨道 handler 执行
```

## 对象消息：硬编码 TASK 轨道

```
OBJECT 消息
    │
    ├→ state.set_focused_object()    ← 设置聚焦对象
    │
    ├→ _render_object_clarify_message()
    │       │
    │       ├── 不匹配任何 CollectSlotStep → 澄清追问（提前返回）
    │       │
    │       └── 匹配收集槽位 → 自动填槽
    │               │
    │               └→ _resolve_object_commands() → SetSlotsCommand
    │
    └→ track_type = TASK（硬编码）
```

## 三条轨道的处理差异

| | TASK | KNOWLEDGE | CHITCHAT |
|---|---|---|---|
| **LLM 规划** | 产出 commands | 产出 intent | 无产出 |
| **入口** | 文本 + 对象 | 仅文本 | 仅文本 |
| **暂停当前任务** | 否 | ✓ `pause_active_task()` | ✓ `pause_active_task()` |
| **Handler** | `task_handler.handle()` | `knowledge_handler.handle()` | `chitchat_handler.handle()` |
| **典型场景** | 查订单、查物流、退款 | 问售后规则、运费标准 | 寒暄、问候 |

## 为什么对象消息不能走 KNOWLEDGE 和 CHITCHAT？

1. **KNOWLEDGE**：知识问答需要 LLM 分析用户意图（`intent`），对象消息没有文本，没有语义可分析
2. **CHITCHAT**：闲聊需要自然语言，一个订单卡片不是闲聊
3. **TASK**：对象是业务实体，天然对应业务操作。流程系统可以直接根据对象类型（order/product）和当前收集需求做精确匹配

## 澄清追问的两个提前返回

| 触发条件 | 消息类型 | 返回内容 |
|---|---|---|
| LLM 规划验证失败 | TEXT | 根据 `reason` + `clarify_target` 生成澄清消息 |
| 对象不匹配当前收集槽位 | OBJECT | "你想查订单状态、查物流，还是申请退款呢？" |

这两个提前返回意味着：**澄清追问不会进入任何轨道 handler**，直接返回给用户。

```
⚠️ 关于 set_slots：
- 仅当用户在当前回合明确提供了具体值时，才使用 set_slots。
- 如果用户说"不知道"、"不记得"、"忘了"，或者只是重复你的问题，不要设置槽位。
- 如果用户没有给出有效信息，不要使用 set_slots。
```