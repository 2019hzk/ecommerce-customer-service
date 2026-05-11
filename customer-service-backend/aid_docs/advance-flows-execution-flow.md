# advance_flows_until_next_action 完整执行流程

## 方法签名与职责

```python
async def advance_flows_until_next_action(
    self, state: DialogueState, flows: FlowsList,
) -> FlowPause:
```

**职责**：从当前上下文开始，遍历流程图的步骤，自动跳过内部步骤（set_slots、槽位已填充的 collect、end），直到遇到第一个需要执行的 action，返回 `FlowPause(action_name)`。如果走完所有步骤也没有 action，返回 `FlowPause("action_listen")`。

## 返回值

| 返回值 | 含义 |
|---|---|
| `FlowPause(action_name)` | 遇到了一个 ActionFlowStep，需要外层执行此动作 |
| `FlowPause("action_listen")` | 流程图已走到尽头或无活跃上下文 |

## 核心数据结构

```
FlowStepResult
    ├── FlowContinue      ← 继续推进（内部步骤）
    └── FlowPause         ← 停！有动作要执行
            ├── action_name      ← 动作名
            └── action_kwargs    ← 动作参数
```

## 完整流程图

```
advance_flows_until_next_action(state, flows)
│
├── step_result = FlowContinue()
├── steps_taken = 0
│
└── while isinstance(step_result, FlowContinue):   ← 循环开始
    │
    ├── steps_taken += 1（超250抛异常）
    │
    ├── ctx = state.current_context
    │   └── None? → FlowPause("action_listen"), break
    │
    ├── flow = flows.flow_by_id(ctx.flow_id)
    │   └── None? → 抛 ValueError
    │
    ├── current_step = flow.step_by_id(ctx.step_id) or flow.start_step()
    │   └── None? → end_current_flow(), continue
    │
    │   ╔═══════════════════════════════════════════════════╗
    │   ║          代码块 A：CollectSlotStep 专项处理        ║
    │   ╠═══════════════════════════════════════════════════╣
    │   ║                                                     ║
    │   ║  if isinstance(current_step, CollectSlotStep):      ║
    │   ║                                                     ║
    │   ║    ① _try_fill_from_focused_object()                ║
    │   ║       ├→ focused_object=None → 无操作               ║
    │   ║       └→ focused_object 匹配槽位映射 → set_slot()   ║
    │   ║                                                     ║
    │   ║    ② _advance_collect_step()                        ║
    │   ║       ├→ 槽位未填充 → return None                   ║
    │   ║       ├→ 无验证规则 → return None                   ║
    │   ║       ├→ 验证通过   → return None                   ║
    │   ║       └→ 验证失败   → set_slot(None) + FlowPause    ║
    │   ║                                                     ║
    │   ║    if collect_step_result is not None:              ║
    │   ║        step_result = collect_step_result             ║
    │   ║        continue  ← 短路，跳过代码块 B，回到 while 顶部║
    │   ║                                                     ║
    │   ╚═══════════════════════════════════════════════════════╝
    │
    │   ╔═══════════════════════════════════════════════════╗
    │   ║          代码块 B：停留/跳过 决策                  ║
    │   ╠═══════════════════════════════════════════════════╣
    │   ║                                                     ║
    │   ║  if _should_run_current_collect_step(current_step): ║
    │   ║      next_step = current_step   ← 槽位未填，停留    ║
    │   ║  else:                                              ║
    │   ║      next_step = _select_next_step(...)  ← 前进     ║
    │   ║      └── None? → end_current_flow(), continue       ║
    │   ║                                                     ║
    │   ╚═══════════════════════════════════════════════════╝
    │
    ├── state.update_current_step(next_step.id)
    │
    ├── if isinstance(next_step, CollectSlotStep):
    │       _try_fill_from_focused_object(next_step, state)
    │
    └── step_result = run_step(next_step, flow, state, flows)
        │
        ├── ActionFlowStep    → FlowPause(action_name)  ← 循环退出！
        ├── CollectSlotStep   → 激活 system_collect_information, FlowContinue
        ├── SetSlotsFlowStep  → set_slot(), FlowContinue
        └── EndFlowStep       → end_current_flow(), FlowContinue
```

## run_step：每种步骤类型的处理

```python
def run_step(step, flow, state, flows) -> FlowStepResult:
```

| 步骤类型 | 处理逻辑 | 返回值 |
|---|---|---|
| `ActionFlowStep` | 渲染 action_name，解析 args | `FlowPause(action_name, action_kwargs)` |
| `CollectSlotStep` | 槽位已填？→跳过。否→激活 `system_collect_information` | `FlowContinue` |
| `SetSlotsFlowStep` | 遍历 slots，逐个 `state.set_slot()` | `FlowContinue` |
| `EndFlowStep` | `end_current_flow()` | `FlowContinue(has_flow_ended=True)` |

### ActionFlowStep 的特殊处理

```
action_name = _render_step_action(step.action, state)
    ├── 不含 "{{" → 直接返回（当前所有配置都走这里）
    └── 含 "{{" → Jinja2 模板渲染（预留的动态路由能力）

if action_name == "action_listen":
    return FlowPause("action_listen")

args = _resolve_action_args(step.args, state.current_context_data())
    ├── str "context.xxx" → 从上下文取值
    ├── dict → 递归解析
    └── list → 递归解析

return FlowPause(action_name, action_kwargs=args)
```

### CollectSlotStep 的处理

```
_is_slot_filled(slot_name, state)?
    ├── True  → return FlowContinue()  ← 跳过
    └── False → 激活 system_collect_information 流程
                state.activate_system_flow(CollectSystemContext(...))
                return FlowContinue()
```

## 关键方法速查

| 方法 | 职责 |
|---|---|
| `_try_fill_from_focused_object` | focused_object（订单/商品卡片）自动填充匹配槽位 |
| `_advance_collect_step` | 验证已填充槽位的值，无效则清除并返回错误提示 |
| `_should_run_current_collect_step` | 判断是否应停留在收集步骤 |
| `_select_next_step` | 根据 Link（Static/Conditional/Fallback）选下一步 |
| `_evaluate_condition` | 用 `eval()` 执行条件表达式 |
| `_resolve_action_args` | 将 `context.xxx` 引用解析为实际值 |
| `_render_step_action` | Jinja2 渲染 action 名（预留能力） |

## 具体执行示例

**场景**：用户说"查订单状态"，已通过 LLM 规划创建了 `order_status_query` 任务。

```
初始状态：active_task = TaskContext(flow_id="order_status_query", step_id="start")

内层 while 第1次迭代：
├── current_step = StartFlowStep("start")
├── 不是 CollectSlotStep → 跳过代码块 A
├── _should_run_current_collect_step → False (不是 collect)
├── _select_next_step → StaticLink → "ask_order_number"
├── next_step = CollectSlotStep(slot_name="order_number")
├── _try_fill_from_focused_object → focused_object=None → 无操作
├── run_step:
│   └── _is_slot_filled("order_number") → False
│   └── 激活 CollectSystemContext(flow_id="system_collect_information",
│                                  slot_name="order_number",
│                                  response={text: "请告诉我你的订单号。"})
│   └── return FlowContinue()  ← 继续

内层 while 第2次迭代：
├── current_context = CollectSystemContext ← 系统流程被激活！
├── current_step = StartFlowStep("start") [system_collect_information 的]
├── 不是 CollectSlotStep → 跳过代码块 A
├── _select_next_step → StaticLink → "ask"
├── next_step = ActionFlowStep(action="action_response",
│                               args=context.response)
├── run_step:
│   └── return FlowPause("action_response",
│          action_kwargs={text: "请告诉我你的订单号。"})

← 内层循环退出！
← 返回 FlowPause("action_response", {text: "请告诉我你的订单号。"})
```

外层 `run_task` 执行 `action_response`，发送消息。下一轮 `advance_flows` 继续推进 system_collect_information，遇到 `action_listen`，等待用户输入订单号。

## 代码块 A 的四个分支总结

| 场景 | ① 自动填充 | ② 验证 | ③ 结果 | 进入代码块 B？ |
|---|---|---|---|---|
| 槽位未填 | 尝试填充 | `_is_slot_filled=False` → 返回 None | `None` | ✓ → 停留在收集步骤 |
| 槽位已填，无验证 | 不操作 | `rule=None` → 返回 None | `None` | ✓ → 跳过收集步骤 |
| 槽位已填，验证通过 | 不操作 | `condition=True` → 返回 None | `None` | ✓ → 跳过收集步骤 |
| 槽位已填，验证失败 | 不操作 | `condition=False` → 清除槽位 + FlowPause | `FlowPause` | ✗ → continue，回到 while 顶部重新收集 |