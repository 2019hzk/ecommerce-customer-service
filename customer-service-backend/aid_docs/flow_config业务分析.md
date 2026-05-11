# system_flows.yml 与 user_flows.yml 业务分析

## 整体架构：两条轨道，一个引擎

```
┌─────────────────────────────────────────────────┐
│                                                 │
│   系统流程层 (system_flows.yml)                   │
│   ┌─────────────────────────────────────────┐   │
│   │ 对话"胶水"：确认、追问、纠错、交接            │   │
│   │ 优先级 > 业务流程（打断时自动抢占）           │   │
│   └─────────────────────────────────────────┘   │
│                                                 │
│   业务流程层 (user_flows.yml)                     │
│   ┌─────────────────────────────────────────┐   │
│   │ 电商"功能"：查订单、查物流、退款、推荐         │   │
│   │ 被系统流程打断后可暂停/恢复                   │   │
│   └─────────────────────────────────────────┘   │
│                                                 │
│   两者通过 DialogueState.current_context 调度     │
│   规则：系统流程优先于业务任务                     │
└─────────────────────────────────────────────────┘
```

---

## 一、system_flows.yml —— 对话的"操作系统"

这部分不直接处理电商业务，而是管理**对话本身的生命周期**。共 7 个流程：

### 1. `system_task_started` — 新任务确认

```
触发时机：用户说"我要查物流"，NLU 识别意图后启动 logistics_tracking 流程
         此时系统先激活本流程，告知用户"任务已开始"

     start → acknowledge → end
                │
                └── action_response("好的，我们先处理物流查询。")
```

**为什么需要这个？** 让对话有"确认感"。机器直接跳到问订单号会显得突兀，先确认意图再行动更自然。

### 2. `system_task_resumed` — 任务恢复确认

```
触发时机：用户在 A 任务中途跳到 B 任务，B 完成后系统恢复 A 任务

     start → acknowledge → end
                │
                └── action_response("好的，我们继续刚才的退款申请。")
```

**业务场景**：用户正在退款流程中（填了一半），突然问"我的订单发货没"→ 系统暂停退款、执行物流查询 → 查完恢复退款 → 告知用户"继续退款"。

### 3. `system_completed` — 任务完成标记

```
触发时机：任何业务 flow 走到 end 步骤

     start → end（空操作）
```

它本身不产生消息，但 `end_current_flow()` 会激活它，然后 flow executor 检测到无更多任务后返回 `action_listen`。相当于一个"句号"标记。

### 4. `system_task_interrupted` — 任务被打断通知

```
触发时机：用户在 A 任务中途主动发起 B 任务

     start → acknowledge → [如果有新任务名] → announce_started → end
                │                                    │
                └── "先把退款申请放一放"               └── "先处理物流查询"
```

**业务场景**：用户在退款流程时突然说"查下物流"→ 系统先告知"退款先放一放"，然后告知"先处理物流查询"。两个消息连发，用户体验连续。

### 5. `system_task_canceled` — 任务取消确认

```
触发时机：用户说"算了不退了"或系统主动取消当前任务

     start → acknowledge → end
                │
                └── "好的，退款申请先帮你取消。"
```

### 6. `system_cannot_handle` — 无法处理

这是最复杂的一个，有 4 条分支：

```
                          ┌── reason == 'clarification_rejected'
                          │      → "看来我刚才理解偏了，你可以重新说一下..."
                          │
     start ──条件分支─────┼── reason == 'not_supported'
                          │      → "这个能力目前还没有接入"
                          │
                          ├── reason == 'no_relevant_answer'
                          │      → "暂时没有查到合适的信息..."
                          │
                          └── else (兜底)
                                 → "抱歉没听明白，你可以再说具体一点吗？"
```

**4 种无法处理的业务场景**：

| reason | 场景 | 示例 |
|--------|------|------|
| `clarification_rejected` | 用户否定了系统的理解 | 系统："你是想查订单吗？" 用户："不是" |
| `not_supported` | 能力范围外 | 用户："帮我砍价" |
| `no_relevant_answer` | 知识库无匹配 | 用户问了一个冷门问题 |
| 兜底（无 reason） | 通用兜底 | 系统无法分类的其他情况 |

**关于 `mode: rephrase`**：这 4 条回复不是直接发给用户，而是交给 LLM 做**润色改写**——模板里的 `{history}`、`{user_message}`、`{current_response}` 变量由 `action_response` action 填入上下文，LLM 输出更自然的表达。

### 7. `system_collect_information` — 信息收集 ⭐

这是**最重要的系统流程**，是 executor 中 `CollectSlotStep` 的搭档：

```
     start → ask → listen → end
              │       │
              │       └── action_listen（等待用户输入）
              └── action_response（把 step.response 发给用户）

     args: context.response   ← 动态参数！来自 CollectSystemContext 的 response 字段
```

**完整联动过程**（以查订单为例）：

```
1. user_flow: order_status_query 走到 ask_order_number (CollectSlotStep)
        ↓
2. executor.run_step() 发现 slot 为空
        ↓
3. 激活 CollectSystemContext({
       slot_name: "order_number",
       response: { text: "请告诉我你的订单号。" }  ← 来自 YAML 中的 response 字段
   })
        ↓
4. current_context 切换为 system_collect_information
        ↓
5. 走 ask → action_response("请告诉我你的订单号。")
        ↓
6. 走 listen → action_listen → 退出循环，等用户输入
        ↓
7. 用户输入 "12345" → NLU 提取 → set_slot("order_number", "12345")
        ↓
8. executor 发现 slot 已填，结束系统流程，回到 order_status_query 继续
```

这解释了为什么 `CollectSlotStep` 不需要自己写 `action_response` 和 `action_listen`——这些由系统流程统一提供。

---

## 二、user_flows.yml —— 电商业务功能

这是**用户感知到的功能**。共 6 个流程 + 7 个全局槽位定义。

### 全局槽位（复用于多个流程）

```yaml
slots:
  order_number       # 订单号 — 订单查询、物流查询、退款申请都用到
  order_status       # 订单状态 — action_lookup_order_status 回填
  order_summary      # 订单摘要 — action_lookup_order_status 回填
  tracking_number    # 物流单号 — action_lookup_logistics 回填
  logistics_company  # 物流公司
  logistics_status   # 物流进度
  product_id         # 商品ID — 推荐功能用
  refund_reason      # 退款原因 — 退款流程用
```

这些槽位跨流程共享，比如用户在订单查询中填了 `order_number`，切到物流查询时可以复用（通过 `_try_fill_from_focused_object` 自动填入）。

### 流程 1：`onboarding` — 欢迎引导

```
用户打开聊天窗口 → 系统主动触发 → 介绍能力范围

     start → respond → end
                │
                └── "你好，这里是 Atguigu 电商助手。我可以帮你查订单状态、
                     查物流、了解商品信息，或者提交退款申请。"
```

只有一个 action，没有 collect 步骤，不收集任何信息。这是唯一不需要用户输入就能完成的流程。

### 流程 2：`order_status_query` — 订单状态查询

```
用户："我的订单到哪了？"
        ↓
     start
        ↓
     ask_order_number  ← CollectSlotStep，槽位为空
        ↓                    ↓ 激活 system_collect_information
        ↓                    ↓ "请告诉我你的订单号。"
        ↓                    ↓ 用户输入 "20240501001"
        ↓                    ↓ set_slot("order_number", "20240501001")
        ↓
     lookup_order_status  ← ActionFlowStep，调用 action_lookup_order_status
        ↓                    这个 action 调订单系统 API，回填 slot_updates：
        ↓                    { order_status: "已发货", order_summary: "预计5月8日送达" }
        ↓
     show_order_status  ← ActionFlowStep，用模板拼接回复
        ↓                    "订单 20240501001 当前状态是：已发货。预计5月8日送达。"
        ↓
     end
```

**关键点**：`lookup_order_status` 这个 action 承担了**核心业务逻辑**——调外部 API、回写槽位。YAML 只管流程编排，action 实现具体能力。

### 流程 3：`logistics_tracking` — 物流查询

```
用户："我的快递到哪了？"
        ↓
     ask_order_number → 同上（收集订单号）
        ↓
     lookup_logistics → action_lookup_logistics 调物流 API
        ↓                 回填 slot_updates: { logistics_company, tracking_number, logistics_status }
        ↓
     show_logistics → "订单 X 由顺丰配送，物流单号是 SF123456。当前进度：运输中。"
        ↓
     end
```

和订单查询几乎同构，只是中间调用的 action 不同、最终展示的模板不同。这体现了 YAML 定义的优势——流程骨架一样，换个 action 就是新功能。

### 流程 4：`refund_request` — 退款申请

```
用户："我要退款"
        ↓
     ask_order_number → "请告诉我你的订单号。" → 用户输入
        ↓
     ask_refund_reason → "请简单说一下退款原因。" → 用户输入"尺码不合适"
        ↓
     refund_submitted → "好的，订单 X 的退款申请已提交，原因是：尺码不合适。"
        ↓
     end
```

这是唯一有**两个 CollectSlotStep** 的流程，展示了多轮信息收集。每个 collect step 都会触发一次 `system_collect_information`。

### 流程 5：`similar_product_recommendation` — 相似商品推荐

```
用户点击某商品后说："有类似的推荐吗？"
        ↓
     start → 条件分支：
        ├── slots 里有 product_id → respond（调 action_recommend_similar_products）
        └── slots 里没有 product_id → missing_product_context
              → "请先选择一个商品，再继续咨询。"
```

唯一使用**条件跳转**的业务流程。`product_id` 需要前端传入（用户点击了商品卡片 → 成为 `focused_object` → executor 自动填入 `product_id`）。

### 流程 6：`human_handoff` — 转人工

```
用户："我要找人工客服"
        ↓
     start → respond → "好的，我来为你转接人工客服，请稍等。" → end
```

最简单的业务流，只发一条消息。实际的转接逻辑在 `action_response` 或其他下游系统中完成。

---

## 三、两条轨道的协作全景

用一个**复杂场景**展示系统流程和业务流程如何交织：

> 用户正在退款流程中（填了订单号、正在填退款原因），突然说"帮我查下物流到哪了"

```
时间线：
────────────────────────────────────────────────────────────

[当前状态] 业务任务: refund_request, step: ask_refund_reason
           系统流程: system_collect_information (等用户输入退款原因)

[用户输入] "帮我查下物流到哪了"

[系统处理]
1. NLU 识别意图 = logistics_tracking
2. 当前有活跃的系统流程 + 业务任务 → 暂停 refund_request
3. 激活 system_task_interrupted（系统流程抢占）
   → "好的，我们先把退款申请放一放。"
   → "好的，我们先处理物流查询。"
4. 系统流程结束，启动 logistics_tracking
5. 激活 system_task_started
   → "好的，我们先处理物流查询。"
6. 进入 logistics_tracking.ask_order_number (CollectSlotStep)
   → 发现 focused_object 有订单号 → 自动填入
   → 跳过收集，直接进入 lookup_logistics
7. lookup_logistics → show_logistics → "订单 X 由顺丰配送..."
8. 物流流程结束 → system_completed
9. 恢复 refund_request（LIFO 恢复暂停的任务栈）
10. 激活 system_task_resumed
   → "好的，我们继续刚才的退款申请。"
11. 回到 ask_refund_reason → 激活 system_collect_information
     → "请简单说一下退款原因。" → action_listen → 等用户输入

────────────────────────────────────────────────────────────
整个过程涉及 5 个系统流程、2 个业务流程的来回切换
```

---

## 四、executor.py 如何串联两套 YAML

在 executor 的视角，系统流程和业务流程**没有区别**——它只通过 `current_context` 驱动：

```python
# DialogueState.current_context 属性
@property
def current_context(self):
    return self.active_system_flow or self.active_task
```

系统流程优先。当 `system_collect_information` 被激活后，executor 自然会去推进系统流程的步骤（`ask → listen`），等系统流程结束后控制权重回业务任务。

| 步骤 | current_context | executor 推进的是 |
|------|----------------|-------------------|
| 业务 ask_order_number 发现槽位空 | CollectSystemContext | system_collect_information |
| 系统流程走到 listen | CollectSystemContext | action_listen → 等用户 |
| 用户输入后槽位填好 | TaskContext | order_status_query 下一步 |

---

## 五、NLU 识别意图后如何触发对应的 user_flow

这是从"用户说话"到"流程跑起来"的完整链路，涉及 7 个组件接力。

### 5.1 整体链路一览

```
用户输入 "我要查订单"
  │
  ▼
┌──────────────────────────────────────────────────────────┐
│ 1. DialogueEngine.process(message, state)                │
│    入口，准备 session、开启 turn                           │
└────────────────────────┬─────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────────┐
│ 2. TurnPlanner.predict(message, state, flows, intents)   │
│    构建 Prompt，把以下信息喂给 LLM：                        │
│    - 用户消息                                              │
│    - 可用流程列表（从 FlowsList 序列化为 JSON）              │
│    - 当前活跃任务（如果在某个流程中途）                      │
│    - 暂停的任务栈                                          │
│    - 聚焦对象（用户点了哪个订单/商品）                       │
│    - 历史对话                                              │
│    LLM 返回 JSON → 进入 Parser                             │
└────────────────────────┬─────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────────┐
│ 3. TurnPlanParser.parse(llm_output)                      │
│    把 LLM 返回的 JSON 字符串反序列化为 TurnPlan 对象        │
│                                                          │
│    例如 LLM 返回：                                         │
│    {                                                     │
│      "task": {                                           │
│        "commands": [                                     │
│          {"command": "start_task", "flow": "order_status_query"},│
│          {"command": "set_slots", "slots": {"order_number": "20240501001"}}│
│        ]                                                 │
│      }                                                   │
│    }                                                     │
│    ↓                                                     │
│    TurnPlan(task=TaskTurnPlan(commands=[                  │
│        StartTaskCommand(flow="order_status_query"),       │
│        SetSlotsCommand(slots={"order_number": "20240501001"})│
│    ]))                                                   │
└────────────────────────┬─────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────────┐
│ 4. TurnPlanValidator.validate(turn_plan, state, flows)   │
│    校验 LLM 输出的合法性：                                  │
│    - 是否有且仅有一条轨道（task / knowledge / chitchat）    │
│    - StartTaskCommand 指定的 flow 是否真实存在             │
│    - 不能一次性启动多个 flow                               │
│    - knowledge 轨道需要 focused_object 时是否具备           │
│    ↓                                                     │
│    通过 → selected_track = "task"，进入 TaskHandler       │
│    不通过 → 触发 clarify 兜底（反问用户澄清意图）            │
└────────────────────────┬─────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────────┐
│ 5. CommandProcessor.run(commands, state, flows)          │
│    逐条执行 commands，修改 DialogueState：                  │
│                                                          │
│    StartTaskCommand → _handle_start_flow()                │
│      ├── 有活跃任务？→ pause_active_task() 暂停老任务       │
│      ├── 同名暂停任务存在？→ resume_task() 恢复            │
│      ├── 否则 → start_new_task(flow_id, step_id) 创建新任务│
│      └── 激活对应的系统流程（system_task_started 等）       │
│                                                          │
│    SetSlotsCommand → _handle_set_slots()                  │
│      └── state.set_slot(name, value) 写入槽位              │
└────────────────────────┬─────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────────┐
│ 6. FlowExecutor.run_task(state, flows, action_runner)    │
│    有了 TaskContext（flow_id + step_id），executor 开始推进流程│
│    → advance_flows → run_step → FlowPause → action_runner.run()│
│    → 循环直到 action_listen → 等用户输入                    │
└────────────────────────┬─────────────────────────────────┘
                         │
                         ▼
┌──────────────────────────────────────────────────────────┐
│ 7. 返回 ProcessResult(messages=[...])                     │
│    外层把消息发送给用户                                     │
└──────────────────────────────────────────────────────────┘
```

### 5.2 关键组件详解

#### 5.2.1 TurnPlanner —— LLM 路由决策

这是整个链路的**大脑**，核心代码在 `planner.py`:

```python
async def predict(self, message, state, flows, knowledge_intents) -> TurnPlan:
    prompt_inputs = self.build_prompt_inputs(message, state, flows, knowledge_intents)
    chain = self.prompt | self.llm | self.output_parser
    llm_output = await chain.ainvoke(prompt_inputs)
    return self.turn_plan_parser.parse(llm_output)
```

**Prompt 中包含的关键信息**（`build_prompt_inputs` 构建）：

| 输入 | 来源 | 作用 |
|------|------|------|
| `user_message` | 用户说的话 | 核心输入 |
| `current_conversation` | 历史对话 transcript | 让 LLM 理解上下文 |
| `available_flows_json` | `flows` 序列化为 JSON 数组 | 告诉 LLM 有哪些可用的业务流程 |
| `active_task_json` | 当前活跃任务状态 | 如果用户正在某个流程中途，LLM 知道继续还是切换 |
| `interrupted_tasks_json` | 暂停任务列表 | LLM 可以决定恢复之前的任务 |
| `focused_object_json` | 用户点击的订单/商品 | LLM 可以把对象信息填入 slots |
| `task_bootstrap_json` | 基于 focused_object 预计算的流程提示 | 告诉 LLM："这个订单可以查状态/查物流/退款" |
| `knowledge_intents_json` | 知识意图注册表 | 告诉 LLM 可回答的知识类问题类型 |

**`task_bootstrap_json` 的作用**（`_build_task_bootstrap_state` 方法）：

当用户在前端点击了订单 `E2024001`，被设置到 `state.focused_object`，此方法会生成：

```python
{
    "focused_object": {"type": "order", "id": "E2024001", ...},
    "flow_bootstrap_hints": [
        {"flow_id": "order_status_query", "slots": {"order_number": "E2024001"}},
        {"flow_id": "logistics_tracking", "slots": {"order_number": "E2024001"}},
        {"flow_id": "refund_request",     "slots": {"order_number": "E2024001"}},
    ]
}
```

LLM 看到这个就知道：用户手上有订单，可选查状态/查物流/退款这 3 个流程，且 `order_number` 不需要再问用户，可以直接从 `focused_object` 拿到。这就实现了**前端上下文驱动流程启动 + 槽位预填**。

#### 5.2.2 TurnPlanParser —— JSON 解析

LLM 返回的原始字符串可能带有 markdown 代码块标记，parser 先剥离：

```python
def _strip_code_fences(self, payload: str) -> str:
    content = payload.strip()
    if content.startswith("```") and content.endswith("```"):
        lines = content.splitlines()
        if len(lines) >= 2:
            return "\n".join(lines[1:-1]).strip()
    return content
```

然后 `json.loads()` → 按 `task` / `knowledge` / `chitchat` 三个 key 分别解析 → 组装为 `TurnPlan`。

#### 5.2.3 Command 类型 —— LLM 手中的 4 种"牌"

```python
_COMMAND_REGISTRY = {
    "start_task":  StartTaskCommand,    # 启动一个流程
    "set_slots":   SetSlotsCommand,     # 写入槽位值
    "cancel_task": CancelTaskCommand,   # 取消当前任务
    "resume_task": ResumeTaskCommand,   # 恢复暂停的任务
}
```

LLM 输出的 commands 数组中每个元素必须包含 `command` 字段，对应上面 4 种之一。例如用户说"查订单 E2024001"：

```json
{
  "task": {
    "commands": [
      {"command": "start_task", "flow": "order_status_query"},
      {"command": "set_slots", "slots": {"order_number": "E2024001"}}
    ]
  }
}
```

这表示：启动 `order_status_query` 流程，同时把 `order_number` 槽位预填为 `E2024001`。两条命令在同一轮执行，后续 executor 推进流程时发现 `order_number` 已填，直接跳过收集步骤进入查订单 action。

#### 5.2.4 TurnPlanValidator —— 安全校验

在 LLM 输出进入 CommandProcessor 之前，validator 做两层防御：

1. **轨道校验**：有且仅有一条轨道（task / knowledge / chitchat），不能同时返回多条
2. **内容校验**：
   - task 轨道：commands 不能为空，最多一个 `start_task`，flow 必须真实存在
   - knowledge 轨道：intent 必须在注册表中，如果需要 focused_object 则必须存在

校验失败 → 返回 `TurnPlanValidationResult(valid=False, ...)` → 触发 clarify 兜底流程（反问用户）

#### 5.2.5 CommandProcessor —— 状态机转换

`_handle_start_flow` 是最核心的方法，有以下几种分支：

```
StartTaskCommand(flow="order_status_query")
  │
  ├── flow 以 "system_" 开头？
  │     └── 报错！LLM 不能直接启动系统流程
  │
  ├── 当前有活跃任务？
  │     ├── 同一个 flow？→ 不重复启动，直接 return
  │     └── 不同 flow？
  │           ├── pause_active_task() 暂停当前任务
  │           ├── resume_task(command.flow) 尝试恢复同名暂停任务
  │           ├── 恢复成功 → 激活 system_task_interrupted（无 started 分支）
  │           └── 恢复失败 → start_new_task() + 激活 system_task_interrupted
  │
  └── 当前无活跃任务？
        ├── resume_task(command.flow) 尝试恢复同名暂停任务
        │     └── 恢复成功 → 激活 system_task_resumed
        └── 恢复失败 → start_new_task(flow_id, step_id=start_step.id)
              └── 激活 system_task_started → "好的，我们先处理订单状态查询。"
```

激活系统流程后，`current_context` 优先走系统流程（`system_task_started` 发确认消息），系统流程结束才回到业务 flow。

#### 5.2.6 TaskHandler —— 承上启下

```python
class TaskHandler:
    async def handle(self, commands, state, turn):
        if commands:
            self.command_processor.run(commands, state, self.flows)  # 先执行命令
        run = await self.flow_executor.run_task(state, self.flows, self.action_runner)  # 再推进流程
        turn.assistant_messages.extend(run.messages)  # 收集消息
```

两步走：先让 CommandProcessor 修改 state（创建任务、设置槽位），再让 FlowExecutor 推进流程并执行 action。

### 5.3 完整业务示例

#### 场景 A：用户点击订单后说"帮我查下物流"

```
[前端] 用户点击订单卡片 E2024001
  → Message(type=OBJECT, object={type:"order", id:"E2024001", ...})
  → DialogueEngine.process():
       state.set_focused_object(message.object)
       → focused_object = {type: "order", id: "E2024001", ...}
       → 因为没有文本消息，走 OBJECT 分支
       → _render_object_clarify_message() → 当前没有在收集 order_number
         → 返回 "我已经收到这个订单了。你想查订单状态、查物流，还是申请退款呢？"
       → 触发 clarify 流程，发消息反问用户

[用户] "帮我查下物流"
  → Message(type=TEXT, text="帮我查下物流")

[TurnPlanner]
  Prompt 输入：
    - user_message: "帮我查下物流"
    - available_flows_json: [order_status_query, logistics_tracking, refund_request, ...]
    - focused_object_json: {type: "order", id: "E2024001", ...}
    - task_bootstrap_json: {
        focused_object: {...},
        flow_bootstrap_hints: [
          {flow_id: "order_status_query", slots: {order_number: "E2024001"}},
          {flow_id: "logistics_tracking", slots: {order_number: "E2024001"}},
          {flow_id: "refund_request",     slots: {order_number: "E2024001"}},
        ]
      }

  LLM 推理：用户有订单在手，说要查物流 → logistics_tracking，order_number 已知

  LLM 输出 JSON：
    {
      "task": {
        "commands": [
          {"command": "start_task", "flow": "logistics_tracking"},
          {"command": "set_slots", "slots": {"order_number": "E2024001"}}
        ]
      }
    }

[TurnPlanParser] → TurnPlan(task=TaskTurnPlan(commands=[
    StartTaskCommand(flow="logistics_tracking"),
    SetSlotsCommand(slots={"order_number": "E2024001"})
]))

[TurnPlanValidator] → selected_track="task", valid=True

[CommandProcessor]
  1. StartTaskCommand → _handle_start_flow()
     - 无活跃任务 → resume_task("logistics_tracking") → 无 → start_new_task()
     - 激活 system_task_started → "好的，我们先处理物流查询。"
  2. SetSlotsCommand → state.set_slot("order_number", "E2024001")

[FlowExecutor.run_task]
  第1轮: advance_flows
    - current_context = system_task_started (系统流程优先)
    - 走 start → acknowledge → action_response("好的，我们先处理物流查询。")
    - 走 end → 系统流程结束
  第2轮: advance_flows
    - current_context = logistics_tracking (回到业务任务)
    - 走 start → ask_order_number (CollectSlotStep)
    - slot order_number 已填 ("E2024001") → _try_fill_from_focused_object 跳过
    - _advance_collect_step → 校验通过
    - _select_next_step → lookup_logistics
    - run_step(lookup_logistics) → ActionFlowStep
    → FlowPause("action_lookup_logistics")
    → action_runner.run() → 调物流 API → 回填 slot_updates
  第3轮: advance_flows
    - 走 show_logistics → action_response("订单 E2024001 由顺丰配送...")
  第4轮: advance_flows
    - 走 end → end_current_flow → system_completed
    - current_context = None → FlowPause("action_listen")

[返回结果] messages = [
    "好的，我们先处理物流查询。",
    "订单 E2024001 由顺丰配送，物流单号 SF123456。当前进度：运输中。"
]
```

#### 场景 B：用户在退款流程中途说"不退了"

```
[当前状态] active_task = {flow_id: "refund_request", step_id: "ask_refund_reason"}
           active_system_flow = CollectSystemContext (等用户输入退款原因)

[用户] "算了不退了"

[TurnPlanner] LLM 理解用户要取消 → 输出:
    {"task": {"commands": [{"command": "cancel_task"}]}}

[CommandProcessor]
  _handle_cancel_flow:
    - state.cancel_active_task() → 清除 refund_request + 清除系统流程
    - 激活 system_task_canceled

[FlowExecutor]
  走 system_task_canceled → "好的，退款申请先帮你取消。"
  current_context = None → action_listen
```

### 5.4 三层路由总结

```
对话引擎 = 三层路由 + 两个执行器

第1层：TurnPlanner (LLM)
       将用户自然语言 → 结构化的 TurnPlan
       选择走哪条轨道（task / knowledge / chitchat）
       选择哪个 flow / 哪个 intent

第2层：TurnPlanValidator
       校验 LLM 输出，防止幻觉
       不通过 → clarify 兜底反问

第3层：CommandProcessor
       将 TurnPlan 中的 commands 翻译为 state 变更
       start_task → 创建 TaskContext + 激活系统流程
       set_slots → 写入槽位
       cancel_task → 清除任务 + 激活取消流程
       resume_task → 恢复暂停任务

执行器1：FlowExecutor
       推进流程 DAG，产生 FlowPause(action_name)
       
执行器2：ActionRunner
       执行 action，调 API / 发消息 / 等输入
```

---

## 六、一句话总结

| 文件 | 角色 | 类比 |
|------|------|------|
| `system_flows.yml` | 对话的"操作系统" | 管理中断、恢复、追问、纠错、确认 |
| `user_flows.yml` | 对话的"应用程序" | 实现查订单、查物流、退款、推荐 |

`executor.py` 是统一的执行引擎，不区分系统/业务——它通过 `current_context`（系统优先）的优先级规则，在两条轨道之间自动切换，让复杂的多轮对话看起来像一个连贯的整体。而 **NLU → Flow 的触发链路**（TurnPlanner → Parser → Validator → CommandProcessor）则是给这个引擎"点火"的钥匙——把自然语言变成结构化的流程启动指令。