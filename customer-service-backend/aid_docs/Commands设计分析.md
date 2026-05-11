# Commands 设计分析

## 概述

四个 Command 是 LLM 输出与 `DialogueState` 状态机之间的协议层。LLM 不直接操作状态，而是输出结构化 Command，由 `CommandProcessor._apply()` 翻译为具体的状态变更。

```
LLM 输出 JSON → parse_command() → Command 对象 → CommandProcessor → DialogueState 状态变更
```

## 四个 Command

| Command | command 字符串 | 参数 | 状态操作 |
|---------|--------------|------|---------|
| `StartTaskCommand` | `"start_task"` | `flow`（必填） | `state.start_new_task(flow_id, step_id)` |
| `ResumeTaskCommand` | `"resume_task"` | `flow`（可选） | `state.resume_task(flow)` |
| `CancelTaskCommand` | `"cancel_task"` | 无 | `state.cancel_active_task()` |
| `SetSlotsCommand` | `"set_slots"` | `slots`（必填） | `state.set_slot(name, value)` |

## 参数有无的规则

### `start_task` —— 必须有 `flow`

```python
state.start_new_task(flow_id=command.flow, step_id=start_step.id)
```

启动任务需要知道用哪个流程模板。没有 `flow`，系统不知道是启动退款流程还是查物流流程。

### `resume_task` —— `flow` 可选

```python
if command.flow:
    resumed_task = state.resume_task(command.flow)  # 恢复指定流程的任务
else:
    resumed_task = state.resume_task()              # LIFO：恢复最近一个暂停的任务
```

带 `flow` = 精确恢复，"继续我之前暂停的退款"。不带 `flow` = 懒人恢复，"继续上次没做完的事"。

### `cancel_task` —— 不需要 `flow`

```python
state.cancel_active_task()  # 无参数
```

同一时刻只有一个活跃任务，取消的就是当前这个，不需要指定。

### `set_slots` —— 不需要 `flow`

```python
state.set_slot(name, value)  # 写入 active_task.slots
```

槽位永远写到当前活跃任务的 `slots` 字典里，不存在歧义。

## 生命周期覆盖

四个 Command 覆盖了对话任务的完整生命周期：

| 生命周期动作 | Command | 业务含义 |
|-------------|---------|---------|
| 创建 | `StartTaskCommand` | 用户说"我要退货"→ 启动 `return_flow`，新建 TaskContext |
| 填充数据 | `SetSlotsCommand` | 用户说"E2024001"→ 写入 `slots["order_number"]` |
| 打断/取消 | `CancelTaskCommand` | 用户说"算了不退了"→ 废弃当前 TaskContext |
| 恢复 | `ResumeTaskCommand` | 用户查完知识库说"继续退货"→ 从 paused_tasks 恢复 |
