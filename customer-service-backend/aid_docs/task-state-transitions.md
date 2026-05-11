# 七种任务状态变更完整分析

## 总览

```
                                  ┌─────────────────────────┐
                                  │    DialogueEngine.process │
                                  └───────────┬─────────────┘
                                              │
                    ┌─────────────────────────┼─────────────────────────┐
                    │                         │                         │
                    ▼                         ▼                         ▼
              TrackType.TASK           TrackType.KNOWLEDGE       TrackType.CHITCHAT
                    │                         │                         │
     ┌── StartTaskCommand          state.pause_active_task()   state.pause_active_task()
     │── ResumeTaskCommand            (静默暂停)                (静默暂停)
     │── CancelTaskCommand
     │── SetSlotsCommand
     │
     └── CommandProcessor.run()
              │
              ├── _handle_start_flow   (启动/打断/恢复)
              ├── _handle_resume_task  (显式恢复)
              ├── _handle_cancel_flow  (取消)
              └── _handle_set_slots    (设值)
```

## 七种变更分类

| # | 类型 | 触发方式 | 前置条件 | 结果 |
|---|---|---|---|---|
| ① | 冷启动 | `StartTaskCommand` | 无活跃任务，无同名暂停任务 | 新任务 + `system_task_started` |
| ② | 恢复启动 | `StartTaskCommand` | 无活跃任务，有同名暂停任务 | 恢复 + `system_task_resumed` |
| ③ | **打断** | `StartTaskCommand` | 有活跃任务且不同名 | 暂停旧任务 + 启动新任务 + `system_task_interrupted` |
| ④ | **恢复** | `ResumeTaskCommand` | 暂停列表中有任务 | 恢复 + `system_task_resumed` |
| ⑤ | **取消** | `CancelTaskCommand` | 有活跃任务 | 清除 + `system_task_canceled` |
| ⑥ | **静默暂停** | KNOWLEDGE 轨道 | 有活跃任务 | 暂停，不通知 |
| ⑦ | **静默暂停** | CHITCHAT 轨道 | 有活跃任务 | 暂停，不通知 |

---

## ① 冷启动：无活跃任务 + 无同名暂停任务

**触发**：`StartTaskCommand(flow="order_status_query")`

**代码路径**（`processor.py:_handle_start_flow`）：

```python
# 当前无活跃任务
active_task = state.active_task  # None

# 尝试恢复暂停中的同名任务
resumed_task = state.resume_task(command.flow)  # None，无同名暂停

# 新建任务
state.start_new_task(flow_id=command.flow, step_id=start_step.id)

# 激活系统流程
self._activate_started_system_flow(state, flows,
    started_flow_id="order_status_query",
    started_flow_name="订单状态查询",
)
```

**状态转换**：

```
state.active_task  = None          → TaskContext(flow_id="order_status_query")
state.paused_tasks = []            → []
state.active_system_flow = None    → StartedSystemContext

系统消息: "好的，我们先处理订单状态查询。"
```

---

## ② 恢复启动：无活跃任务 + 有同名暂停任务

**触发**：`StartTaskCommand(flow="refund_request")`

**场景**：用户之前在退款流程中被中断，暂停列表中有 `refund_request`，现在用户又说"继续退款"。

**代码路径**：

```python
# 当前无活跃任务
active_task = state.active_task  # None

# 尝试恢复暂停中的同名任务
resumed_task = state.resume_task("refund_request")  # 找到了！

# 激活系统流程
self._activate_resumed_system_flow(state, flows,
    resumed_flow_id="refund_request",
    resumed_flow_name="退款申请",
)
```

**状态转换**：

```
state.active_task  = None         → TaskContext(flow_id="refund_request", step_id="ask_refund_reason")
state.paused_tasks = [refund]     → []  (从暂停列表弹出)

系统消息: "好的，我们继续刚才的退款申请。"
```

---

## ③ 打断：有活跃任务 + 启动不同流程 ⭐

**触发**：用户正在 `refund_request` 中，说"查一下物流" → `StartTaskCommand(flow="logistics_tracking")`

**代码路径**（`processor.py:_handle_start_flow` 第74-97行）：

```python
active_task = state.active_task  # TaskContext(flow_id="refund_request")

if active_task.flow_id == command.flow:
    return  # 同名，不重复启动

# 不同名 → 打断
interrupted_flow_id = active_task.flow_id        # "refund_request"
interrupted_flow_name = "退款申请"

state.pause_active_task()  # ① 暂停当前活跃任务
#   active_task = None
#   active_system_flow = None
#   paused_tasks = [TaskContext(flow_id="refund_request")]

resumed_task = state.resume_task(command.flow)   # ② 尝试恢复同名
#   logistics_tracking 不在暂停列表 → None

state.start_new_task(flow_id="logistics_tracking", step_id=start_step.id)
#   active_task = TaskContext(flow_id="logistics_tracking")

self._activate_interruption_system_flow(state, flows,
    interrupted_flow_id="refund_request",
    interrupted_flow_name="退款申请",
    started_flow_id="logistics_tracking",
    started_flow_name="物流查询",
)
#   active_system_flow = InterruptedSystemContext
```

**状态转换**：

```
active_task:       refund_request  →  logistics_tracking
paused_tasks:      []              →  [refund_request]
active_system_flow: None           →  InterruptedSystemContext

系统消息: "好的，我们先把退款申请放一放。好的，我们先处理物流查询。"
```

**完整时序**：

```
用户: "查一下物流"
  │
  ├→ LLM: StartTaskCommand(flow="logistics_tracking")
  │
  ├→ CommandProcessor._handle_start_flow
  │     ├→ pause_active_task()      → refund 进暂停栈
  │     ├→ start_new_task()         → logistics_tracking 激活
  │     └→ activate system_task_interrupted
  │
  ├→ run_task (FlowExecutor)
  │     ├→ advance system_task_interrupted: start → acknowledge
  │     │     └→ action_response: "好的，我们先把退款申请放一放。"
  │     ├→ advance: announce_started
  │     │     └→ action_response: "好的，我们先处理物流查询。"
  │     ├→ advance: end → end_current_flow → active_system_flow = None
  │     └→ advance logistics_tracking: start → ask_order_number
  │           └→ 收集订单号...
  │
  └→ 用户看到打断通知 + 物流查询流程启动
```

---

## ④ 显式恢复 ⭐

**触发**：`ResumeTaskCommand(flow="refund_request")`

**代码路径**（`processor.py:_handle_resume_task`）：

```python
def _handle_resume_task(self, command, state, flows):
    resumed_task = state.resume_task(command.flow)  # 从暂停列表精确恢复
    if resumed_task is None:
        return  # 没找到，无操作
    self._activate_resumed_system_flow(state, flows, ...)
```

**`DialogueState.resume_task` 两种模式**：

```python
def resume_task(self, flow_id=None):
    # 模式1：指定 flow_id → 精确匹配
    if flow_id is not None:
        for i in reversed(range(len(self.paused_tasks))):
            if self.paused_tasks[i].flow_id == flow_id:
                return self.paused_tasks.pop(i)  # 找到，弹出并激活

    # 模式2：不指定 → LIFO（最后暂停的最先恢复）
    return self.paused_tasks.pop()
```

**状态转换**：

```
active_task:       None/logistics_tracking  →  refund_request
paused_tasks:      [..., refund_request]    →  [...]   (refund 被弹出)

系统消息: "好的，我们继续刚才的退款申请。"
```

---

## ⑤ 取消 ⭐

**触发**：`CancelTaskCommand`

**代码路径**（`processor.py:_handle_cancel_flow`）：

```python
def _handle_cancel_flow(self, state, flows):
    canceled_task = state.cancel_active_task()
    #   active_system_flow = None
    #   active_task = None
    #   返回被取消的任务

    if canceled_task is None:
        return  # 没有活跃任务，无操作

    self._activate_cancel_system_flow(state, flows,
        canceled_flow_id="refund_request",
        canceled_flow_name="退款申请",
    )
```

**状态转换**：

```
active_task:        refund_request  →  None
active_system_flow: 任意            →  CanceledSystemContext

系统消息: "好的，退款申请先帮你取消。"
```

**注意**：取消不同于暂停——任务被丢弃而非压入 `paused_tasks`，无法恢复。

---

## ⑥⑦ 静默暂停 ⭐

**触发**：KNOWLEDGE 轨道或 CHITCHAT 轨道

**代码路径**（`dialogue_engine.py`）：

```python
# KNOWLEDGE 轨道
elif track_type is TrackType.KNOWLEDGE:
    state.pause_active_task()  # 静默暂停，无系统流程
    turn.assistant_messages.extend(
        await self.knowledge_handler.handle(...)
    )

# CHITCHAT 轨道
else:
    state.pause_active_task()  # 静默暂停，无系统流程
    turn.assistant_messages.extend(
        await self.chitchat_handler.handle(...)
    )
```

**`pause_active_task` 做了什么**：

```python
def pause_active_task(self):
    task = self.active_task
    if task is None:
        return None
    self.active_system_flow = None   # 清除系统流程
    self.active_task = None          # 清除活跃任务
    self.paused_tasks.append(task)   # 压入暂停列表
    return task
```

**状态转换**：

```
active_task:        refund_request  →  None
paused_tasks:       [...]           →  [..., refund_request]
active_system_flow: 任意            →  None (清除)

无系统消息（用户感知不到任务被暂停）
```

**与打断的区别**：

| | 打断 (TASK) | 静默暂停 (KNOWLEDGE/CHITCHAT) |
|---|---|---|
| 通知用户 | ✓ "好的，我们先把退款申请放一放" | ✗ 无 |
| 启动新任务 | ✓ | ✗ |
| 激活系统流程 | `system_task_interrupted` | 无 |
| pausing 后 | 紧接着 start_new_task | 暂停后执行知识/闲聊 handler |

---

## 七种变更的状态转换汇总

```
初始状态: active_task=?, paused_tasks=[...], active_system_flow=?

① 冷启动
   [None, [], None] → [new, [], system_task_started]

② 恢复启动
   [None, [same_flow], None] → [same_flow(弹出), [], system_task_resumed]

③ 打断
   [old, [], maybe_sys] → [new, [old], system_task_interrupted]

④ 显式恢复
   [any, [target], any] → [target(弹出), [剩余], system_task_resumed]

⑤ 取消
   [any, [...], any] → [None, [...], system_task_canceled]

⑥ 静默暂停(KNOWLEDGE)
   [any, [...], any] → [None, [..., any], None]

⑦ 静默暂停(CHITCHAT)
   [any, [...], any] → [None, [..., any], None]
```

## DialogueState 任务管理方法速查

| 方法 | 对 `active_task` | 对 `paused_tasks` | 对 `active_system_flow` |
|---|---|---|---|
| `start_new_task(flow_id, step_id)` | 创建并赋值 | 不变 | 不变 |
| `pause_active_task()` | 置 None | 压入（append） | 置 None |
| `resume_task(flow_id?)` | 从暂停弹出并赋值 | 弹出（pop） | 不变 |
| `cancel_active_task()` | 置 None（丢弃） | 不变 | 置 None |
| `activate_system_flow(ctx)` | 不变 | 不变 | 赋值 |
| `end_system_flow()` | 不变 | 不变 | 置 None |

## 暂停列表（paused_tasks）管理

```
paused_tasks 是一个 LIFO 栈

压入: pause_active_task() → paused_tasks.append(task)
弹出: resume_task(flow_id) → paused_tasks.pop(i)  (指定)
      resume_task()         → paused_tasks.pop()   (LIFO)

同名检查:
  StartTaskCommand 时先检查 paused_tasks 是否有同名
  → 有 → 恢复（②）
  → 无 → 新建（①）
```

## 系统流程与用户流程的交替

每次任务状态变更后，都会激活一个系统流程（打断/恢复/启动/取消），然后 `run_task` 先推进系统流程，系统流程结束后（`EndFlowStep` → `end_current_flow`）再推进用户流程：

```
run_task 的 while True:
  │
  轮次1: advance system_task_interrupted
         ├→ action_response: "好的，我们先把退款申请放一放。"
         ├→ action_response: "好的，我们先处理物流查询。"
         └→ end → end_current_flow → active_system_flow = None

  轮次2: advance (current_context 现在是新的 active_task)
         └→ logistics_tracking: start → ask_order_number → ...
```