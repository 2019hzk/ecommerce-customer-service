# run_task 执行流程分析

## 入口与职责

```python
# TaskHandler.handle() 中调用
run = await self.flow_executor.run_task(
    state, self.flows, self.action_runner,
    max_steps=self.max_steps,
)
turn.assistant_messages.extend(run.messages)
```

## TaskRunResult

```python
@dataclass(slots=True)
class TaskRunResult:
    action_names: List[str]    # 本次执行过的所有 action 名称
    messages: List[BotMessage] # 过程中产生的所有回复消息
```

`TaskHandler` 只消费 `messages`，将其追加到 `turn.assistant_messages`。

## 完整流程图

```
run_task(state, flows, action_runner, max_steps=1000)
│
├── result = TaskRunResult()
├── step_count = 0
│
└── while True:   ← 外层主循环
    │
    ├── ① action_call = await advance_flows(state, flows)
    │       │
    │       ├── advance_flows() → advance_flows_until_next_action()
    │       │   └── 遍历流程步骤，跳过内部步骤，停在第一个 ActionFlowStep
    │       │
    │       └── 返回 FlowPause(action_name, action_kwargs)
    │
    ├── ② action_result = await action_runner.run(
    │       action_name, state, **action_kwargs
    │   )
    │       │
    │       ├── registry.has(action_name)? → registry.get(action_name).run()
    │       └── 不在注册中心 → 抛 ValueError
    │
    │       返回 ActionResult:
    │           ├── messages: List[BotMessage]   ← 动作产生的消息
    │           └── slot_updates: Dict[str, Any]  ← 动作更新的槽位
    │
    ├── ③ 应用结果
    │       ├── state.set_slot(name, value)  ← 逐条写入槽位更新
    │       ├── result.messages.extend(action_result.messages)
    │       ├── result.action_names.append(action_name)
    │       └── state.latest_action_name = action_name
    │
    ├── ④ step_count += 1
    │
    └── ⑤ 退出判断
            ├── action_name == "action_listen"? → break  ← 等待用户输入
            └── step_count >= max_steps? → 抛 RuntimeError
```

## 单次迭代详解

每次循环的核心操作：

```
① advance_flows         ② action_runner.run          ③ 应用结果
   (遍历流程)              (执行动作)                    (更新状态)
   ──────────────────    ──────────────────          ──────────────────
   流程图内部步进          执行外部 I/O                 将副作用写回 state
   (纯逻辑, 无副作用)     (发送消息/调API/...)
```

## 与 advance_flows_until_next_action 的关系

```
run_task 的 while True
    │
    └── advance_flows()  ← 入口
            │
            └── advance_flows_until_next_action()  ← 内层 while
                    │
                    └── 遍历步骤，跳过内部步骤，停在 ActionFlowStep
                    └── 返回 FlowPause
    │
    └── action_runner.run()  ← 执行这个 FlowPause 指向的动作
    │
    └── 循环，再次 advance_flows()...
```

| | run_task (外层) | advance_flows_until_next_action (内层) |
|---|---|---|
| **循环对象** | 动作（action） | 步骤（step） |
| **何时退出** | action_name == "action_listen" | 遇到 ActionFlowStep → FlowPause |
| **有副作用** | 是（action_runner 执行 I/O） | 否（仅状态机步进） |

## 完整示例：查订单状态

```
用户: "查订单状态" → LLM 创建 order_status_query 任务
state: active_task = TaskContext(flow_id="order_status_query", step_id="start")

═══════════════ run_task while True 第1轮 ═══════════════

① advance_flows:
   内层循环:
     step_id="start" → StartStep → select_next → "ask_order_number"
     step_id="ask_order_number" → CollectSlotStep("order_number")
     槽位为空 → 激活 system_collect_information
     继续 → ActionFlowStep("action_response") → FlowPause!

   返回 FlowPause("action_response", {text: "请告诉我你的订单号。"})

② action_runner.run("action_response", state, text="请告诉我你的订单号。")
   → ActionResult(messages=[BotMessage("请告诉我你的订单号。")], slot_updates={})

③ 应用:
   result.messages = ["请告诉我你的订单号。"]
   result.action_names = ["action_response"]
   step_count = 1

④ action_name != "action_listen" → 继续

═══════════════ run_task while True 第2轮 ═══════════════

① advance_flows:
   当前上下文 = CollectSystemContext (system_collect_information)
   内层循环:
     "ask" → ActionFlowStep("action_response") → FlowPause!
     ... 实际上 system_collect_information 的下一步：

   等等，让我再看 system_collect_information:
     start → ask (action_response) → listen (action_listen) → end

   所以: start → select_next → "ask"
   "ask" → ActionFlowStep("action_response") → FlowPause!

   返回 FlowPause("action_response", {text: "请告诉我你的订单号。"})

实际上这里有个问题：system_collect_information 的 response 是从 context.response 传递的，也就是 CollectSlotStep.response。

让我重新理一下：

第1轮 advance_flows:
  - 遇到 order_status_query 的 CollectSlotStep("order_number")
  - 激活 CollectSystemContext (response={text: "请告诉我你的订单号。"})
  - FlowContinue
  - 继续遍历 → system_collect_information 的 start → ask
  - ask 是 ActionFlowStep("action_response", args=context.response)
  - 返回 FlowPause("action_response", {text: "请告诉我你的订单号。"})

第1轮 action_runner:
  - 执行 action_response → 发送 "请告诉我你的订单号。"
  - 返回 ActionResult(messages=[...])

第1轮结束: action_name="action_response" != "action_listen" → 继续

第2轮 advance_flows:
  - 当前上下文 = CollectSystemContext, step_id 已更新到 "ask"
  - current_step = flow.step_by_id("ask") → ActionFlowStep
  - 不是 CollectSlotStep → 跳过代码块 A
  - _should_run_current_collect_step → False (不是 collect)
  - _select_next_step → StaticLink → "listen"
  - next_step = ActionFlowStep("action_listen")
  - run_step: _render_step_action("action_listen") → "action_listen"
  - return FlowPause("action_listen")

第2轮 action_runner:
  - 执行 action_listen → 空操作
  - action_name == "action_listen" → break!

这就是完整的两轮！用户收到 "请告诉我你的订单号。"，系统等待输入。

然后用户输入 "12345":
  → LLM 分析 → SetSlotsCommand(order_number="12345")
  → 再次调用 run_task

第3轮 advance_flows:
  - active_task 的 step 已更新到 "ask_order_number"
  - CollectSlotStep("order_number") → 槽位已填
  - _advance_collect_step → 无验证规则 → 返回 None
  - _should_run_current_collect_step → False (已填)
  - _select_next_step → "lookup_order_status"
  - ActionFlowStep("action_lookup_order_status") → FlowPause!

第3轮 action_runner:
  - 执行 action_lookup_order_status → 查外部API
  - 返回 ActionResult(slot_updates={"order_status": "已发货", "order_summary": "..."})

第3轮结束: 不是 action_listen → 继续

第4轮 advance_flows:
  - 当前步骤 → "lookup_order_status" 的下一步 → "show_order_status"
  - ActionFlowStep("action_response", text="订单{{ slots.order_number }}当前状态是...")
  - 返回 FlowPause("action_response", {text: "订单12345当前状态是：已发货..."})

第4轮 action_runner:
  - 执行 action_response → 发送结果消息

第4轮结束: 继续

第5轮 advance_flows:
  - "show_order_status" 的下一步 → "end"
  - EndFlowStep → end_current_flow()
    - active_task = None
    - 触发 system_completed 流程
    - active_system_flow = CompletedSystemContext
  - FlowContinue
  - 继续遍历 system_completed: start → end
  - EndFlowStep → end_current_flow → active_system_flow = None
  - FlowContinue
  - current_context = None → FlowPause("action_listen")

第5轮: break!

用户看到: "订单12345当前状态是：已发货。..."
```

OK, let me write the document properly now, incorporating this example.<｜end▁of▁thinking｜>

<｜｜DSML｜｜tool_calls>
<｜｜DSML｜｜invoke name="Write">
<｜｜DSML｜｜parameter name="content" string="true"># run_task 执行流程分析

## 入口

```python
# TaskHandler.handle() 中调用
run = await self.flow_executor.run_task(
    state, self.flows, self.action_runner,
    max_steps=self.max_steps,
)
turn.assistant_messages.extend(run.messages)  # 只消费 messages
```

## TaskRunResult

```python
@dataclass(slots=True)
class TaskRunResult:
    action_names: List[str] = []   # 本次执行过的所有 action 名称
    messages: List[BotMessage] = [] # 过程中产生的所有回复消息
```

## 完整流程图

```
run_task(state, flows, action_runner, max_steps=1000)
│
├── result = TaskRunResult()
├── step_count = 0
│
└── while True:
    │
    │   ┌─────────────────────────────────────────────────┐
    │   │  ① advance_flows(state, flows)                  │
    │   │     └→ advance_flows_until_next_action()        │
    │   │         └→ 遍历流程步骤，跳过内部步骤              │
    │   │         └→ 停在第一个 ActionFlowStep              │
    │   │     └→ 返回 FlowPause(action_name, action_kwargs)│
    │   └─────────────────┬───────────────────────────────┘
    │                     │
    │   ┌─────────────────▼───────────────────────────────┐
    │   │  ② action_runner.run(action_name, state, **kw)  │
    │   │     └→ 执行实际 I/O（发消息、调API 等）          │
    │   │     └→ 返回 ActionResult(messages, slot_updates) │
    │   └─────────────────┬───────────────────────────────┘
    │                     │
    │   ┌─────────────────▼───────────────────────────────┐
    │   │  ③ 应用结果                                     │
    │   │     ├→ state.set_slot(name, value)  槽位回写     │
    │   │     ├→ result.messages.extend(...)  消息累积     │
    │   │     ├→ result.action_names.append() 动作记录     │
    │   │     └→ state.latest_action_name     动作名记录   │
    │   └─────────────────┬───────────────────────────────┘
    │                     │
    │   ┌─────────────────▼───────────────────────────────┐
    │   │  ④ 退出判断                                     │
    │   │     ├→ action_name == "action_listen" → break   │
    │   │     └→ step_count >= max_steps → RuntimeError   │
    │   └─────────────────────────────────────────────────┘
    │
    └→ return result
```

## 外层与内层的分工

```
run_task                                advance_flows_until_next_action
(外层 while True)                        (内层 while isinstance(step_result, FlowContinue))

循环对象: 动作 (action)                  循环对象: 步骤 (step)
有副作用: 是 (I/O)                       有副作用: 否 (纯状态机)
退出条件: action_listen                  退出条件: 遇到 ActionFlowStep
                                         产物: FlowPause (告诉外层执行什么)
```

两者的配合模式是 **"推进 → 执行 → 推进 → 执行"** 交替：

```
advance_flows → action_runner.run → advance_flows → action_runner.run → ... → action_listen
  (内层)           (外层)              (内层)            (外层)                   (退出)
```

## 完整执行示例：查订单状态

用户说"查订单状态"，LLM 创建 `order_status_query` 任务。

### 第1轮

```
① advance_flows:
  active_task: flow_id="order_status_query", step_id="start"

  内层迭代1: start → select_next → "ask_order_number"
  内层迭代2: ask_order_number = CollectSlotStep("order_number")
             槽位为空 → 激活 system_collect_information
             继续 → "ask" = ActionFlowStep("action_response")
             返回 FlowPause("action_response", {text: "请告诉我你的订单号。"})

② action_runner.run:
  发送消息 "请告诉我你的订单号。"
  → ActionResult(messages=[...])

③ step_count=1, action_name="action_response" != "action_listen" → 继续
```

### 第2轮

```
① advance_flows:
  current_context = CollectSystemContext
  内层迭代: "ask" → select_next → "listen" = ActionFlowStep("action_listen")
  返回 FlowPause("action_listen")

② action_runner.run:
  action_listen → 空操作

③ action_name == "action_listen" → break!
```

用户收到："请告诉我你的订单号。"，系统等待输入。

### 用户输入 "12345" 后

LLM 分析 → `SetSlotsCommand(order_number="12345")` → 再次调用 `run_task`。

### 第3轮

```
① advance_flows:
  active_task: step_id="ask_order_number" (上一轮已更新)
  CollectSlotStep("order_number") → 槽位已填 "12345"
  _advance_collect_step → 无验证 → None
  _should_run_current_collect_step → False (已填) → select_next → "lookup_order_status"
  ActionFlowStep("action_lookup_order_status")
  返回 FlowPause("action_lookup_order_status")

② action_runner.run:
  调用外部API查订单 → slot_updates={"order_status": "已发货", "order_summary": "..."}

③ 不是 action_listen → 继续
```

### 第4轮

```
① advance_flows:
  "lookup_order_status" → select_next → "show_order_status"
  ActionFlowStep("action_response", args={text: "订单{{ slots.order_number }}当前状态是：{{ slots.order_status }}"})
  返回 FlowPause("action_response", {text: "订单12345当前状态是：已发货..."})

② action_runner.run:
  发送结果 "订单12345当前状态是：已发货。..."

③ 不是 action_listen → 继续
```

### 第5轮

```
① advance_flows:
  "show_order_status" → select_next → "end"
  EndFlowStep → end_current_flow()
    active_task = None
    触发 system_completed 流程
  FlowContinue → 继续 system_completed: start → end
  EndFlowStep → end_current_flow() → active_system_flow = None
  FlowContinue → current_context = None → FlowPause("action_listen")

② action_name == "action_listen" → break!
```

执行完毕。用户看到完整的查询结果，系统回到空闲状态。

## action_listen 的两种产出路径

| 路径 | 场景 |
|---|---|
| 系统流程中的 ActionFlowStep | `system_collect_information → listen → action_listen`（等待用户输入） |
| 无活跃上下文 | 所有流程结束，无任务在跑 |

## 消息累积机制

每一轮 `action_runner.run()` 返回的 `messages` 都被追加到 `result.messages`：

```
第1轮: result.messages += ["请告诉我你的订单号。"]
第4轮: result.messages += ["订单12345当前状态是：已发货。"]
...
最终: result.messages = ["请告诉我你的订单号。", "订单12345当前状态是：已发货。"]
```

全部追加到 `turn.assistant_messages`，一次性提交。

## 时序图

```
时间 →
run_task
  │▔▔▔ advance ▔▔▔│── run ──│▔▔▔ advance ▔▔▔│── run ──│▔▔▔ advance ▔▔▔│── run ──│
  │  内层循环步进   │ I/O执行  │  内层循环步进   │ I/O执行  │  内层循环步进   │ I/O执行  │
  │  (无副作用)     │ (副作用)  │  (无副作用)     │ (副作用)  │  (无副作用)     │ (副作用)  │
  └────────────────┴─────────┴────────────────┴─────────┴────────────────┴─────────┘
                                            action_response       action_listen
                                            发消息给用户           → break