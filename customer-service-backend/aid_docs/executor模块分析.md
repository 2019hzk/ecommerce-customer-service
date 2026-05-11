# FlowExecutor 模块详细分析

## 一、模块定位

`executor.py` 是整个对话流程系统的**核心执行引擎**，相当于一个状态机解释器。它负责：

1. 沿着流程定义（Flow DAG）不断推进步骤
2. 在需要与用户交互时暂停（`FlowPause`）
3. 在流程结束时收尾清理

类比：如果把 YAML 中定义的 Flow 比作"乐谱"，FlowExecutor 就是"演奏者"——它按乐谱逐节推进，遇到需要听众参与的段落就停下等待。

---

## 二、核心数据结构

### 2.1 FlowStepResult（步骤执行结果）

```
FlowStepResult (基类)
├── FlowContinue  → 继续推进到下一步（内部循环信号）
│   └── has_flow_ended: bool  → 是否触发了 flow 结束
└── FlowPause     → 暂停，返回给外层执行某个 action
    ├── action_name: str       → 要执行的动作名（如 "action_listen", "action_response"）
    └── action_kwargs: dict    → 动作参数
```

**关键设计**：`FlowContinue` 是内部循环信号（while 循环继续），`FlowPause` 是退出信号（返回给 `run_task` 去执行 action）。`action_listen` 是一个特殊的 action，表示"等待用户输入"。

### 2.2 TaskRunResult（任务执行结果）

```python
@dataclass
class TaskRunResult:
    action_names: List[str]     # 本次执行过的所有 action 名称
    messages: List[BotMessage]  # 过程中产生的所有回复消息
```

这是 `run_task` 方法的返回值，记录了一轮对话中执行了哪些 action、产生了哪些消息。

---

### 2.3 FlowContinue、FlowPause、Action 三者关系

这是理解整个流程引擎运行机制的**最关键一组概念**。

#### 一句话区分

```
FlowContinue → 循环内的信号："流程还没走完，继续推进下一步"
FlowPause    → 退出循环的信号："需要做一个外部动作，停一下"
Action       → 那个"外部动作"本身——真正干活的 Python 类
```

#### 三者在 `run_task` 循环中的位置

```
run_task 的 while True 循环：
  │
  ├── advance_flows()
  │     │
  │     └── advance_flows_until_next_action()
  │           │
  │           └── while instanceof(step_result, FlowContinue):   ← FlowContinue 是循环燃料
  │                 │
  │                 └── run_step() → FlowContinue 或 FlowPause
  │
  │  从 advance_flows 拿到 FlowPause（携带 action_name + action_kwargs）
  │
  ├── action_runner.run(action_name, state, **action_kwargs)
  │     │
  │     └── Action 子类.run() → 真正干活 → 返回 ActionResult
  │
  ├── 把 ActionResult 的 slot_updates / messages 回写到 state 和 result
  │
  └── 如果 action_name == "action_listen" → break（退出，等用户）
      否则 → 继续 while 循环（action 可能触发了更多流程推进）
```

#### FlowContinue：引擎内部的"继续前进"

```python
# step_result.py
class FlowContinue(FlowStepResult):
    """Continue advancing to the next step."""
    def __init__(self, has_flow_ended: bool = False) -> None:
        self.has_flow_ended = has_flow_ended
```

它唯一的用途是被 `advance_flows_until_next_action` 里的 while 消费：

```python
# executor.py 第61行
while isinstance(step_result, FlowContinue):  # 只要返回 FlowContinue 就继续推进
    ...
    step_result = self.run_step(next_step, flow, state, flows)
```

**什么情况返回 FlowContinue？**

| 场景 | run_step 代码 | 含义 |
|------|--------------|------|
| CollectSlotStep 槽位已填 | `return FlowContinue()` | "这步不用做了，跳过" |
| CollectSlotStep 激活了系统流程 | `return FlowContinue()` | "系统流程已激活，下一轮走系统流程" |
| SetSlotsFlowStep 设值完毕 | `return FlowContinue()` | "值设好了，走下一步" |
| EndFlowStep 结束流程 | `return FlowContinue(has_flow_ended=True)` | "流程收尾了，刷新状态再走" |
| 未知类型空转 | `return FlowContinue()` | "什么都不做" |
| 槽位校验失败且无 failure_response | `return FlowContinue()` | "静默重试" |

#### FlowPause：引擎的"停车+交代任务"

```python
# step_result.py
@dataclass(slots=True)
class FlowPause(FlowStepResult):
    action_name: str                    # "接下来要做什么"
    action_kwargs: dict[str, Any]       # "做这件事需要的参数"
```

它做两件事：
1. **跳出 while 循环**（不再是 `FlowContinue` 的实例，while 条件为 False）
2. **携带指令**告诉 `run_task`："去执行这个 action"

**什么情况产生 FlowPause？**

| 场景 | 代码 | 产生的 FlowPause |
|------|------|------------------|
| ActionFlowStep | `run_step` | `FlowPause("action_xxx", args)` — 去执行某个动作 |
| CollectSlotStep 校验失败 | `_advance_collect_step` | `FlowPause("action_response", {...})` — 发送错误提示 |
| 系统空闲 | `advance_flows` | `FlowPause("action_listen")` — 等用户说话 |

#### Action：真正"干活"的 Python 类

Action 是**有具体业务实现的 Python 类**，继承 `Action` 基类：

```python
# actions/base.py
class Action(ABC):
    name: str   # 名字，跟 YAML 里的 action: "xxx" 对应

    @abstractmethod
    async def run(self, state, **kwargs) -> ActionResult:
        """执行具体逻辑，返回 ActionResult"""

@dataclass(slots=True)
class ActionResult:
    messages: List[BotMessage]        # 要发给用户的消息
    slot_updates: Dict[str, Any]      # 要回写到 state 的槽位值
```

**现有 5 个 Action 实现：**

| Action 类 | name | 做什么 | 返回什么 |
|-----------|------|--------|----------|
| `ActionListen` | `action_listen` | 哨兵值，什么都不做 | `ActionResult()` 空 |
| `ActionResponse` | `action_response` | **发消息给用户**，支持 3 种模式 | `ActionResult(messages=[BotMessage(...)])` |
| `LookupOrderStatusAction` | `action_lookup_order_status` | **调订单 API** 查状态 | `ActionResult(slot_updates={order_status, order_summary})` |
| `LookupLogisticsAction` | `action_lookup_logistics` | **调物流 API** 查进度 | `ActionResult(slot_updates={tracking_number, ...})` |
| `RecommendSimilarProductsAction` | `action_recommend_similar_products` | **查商品信息** 准备推荐 | `ActionResult(messages=[BotMessage(...)])` |

**Action 与 YAML Flow 的分工：**

```
YAML Flow    → 编排"先做什么、后做什么、条件分支"（流程骨架）
                ↓ 需要做事时，FlowPause 携带 action_name

Action (Python) → 真正"做事"（血和肉）
                  ├── 发消息给用户（action_response）
                  ├── 调外部 API（action_lookup_order_status / action_lookup_logistics）
                  ├── 等用户输入（action_listen）
                  └── 返回 ActionResult → 回写 slots / 产出 messages
```

**以 `action_lookup_order_status` 为例看完整链路：**

```python
# actions/custom/lookup_order_status.py
class LookupOrderStatusAction(Action):
    name = "action_lookup_order_status"

    async def run(self, state, **kwargs):
        order_number = state.get_slot("order_number")  # 从 state 里读槽位
        payload = await fetch_order(order_number)       # 调外部订单 API

        return ActionResult(slot_updates={
            "order_status": payload.get("status_desc"),  # 回填槽位
            "order_summary": _build_order_summary(payload),
        })
```

```
YAML 中写：
    - id: lookup_order_status
      type: action
      action: action_lookup_order_status    ← 名字对应 Python 类的 name

executor 执行时：
    1. run_step() → "这是 ActionFlowStep"
    2. 返回 FlowPause("action_lookup_order_status")
    3. run_task 拿到 FlowPause → action_runner.run("action_lookup_order_status", state)
    4. ActionRunner 从注册表找到 LookupOrderStatusAction 实例
    5. 调用 run(state) → 调订单 API → 返回 slot_updates
    6. run_task 把 slot_updates 写回 state.set_slot()
    7. 不是 action_listen → 继续 while 循环推进 flow
```

#### 三者在一轮对话中的完整协作

以"用户查订单，系统先问订单号"为例：

```
用户: "查订单"
  │
  ▼
┌─────────────────────────────────────────────────────────┐
│  run_task while 循环                                     │
│                                                         │
│  第1轮:                                                  │
│  advance_flows                                          │
│    → ask_order_number(CollectSlotStep)                   │
│    → 槽位空 → 激活 system_collect_information             │
│    → 走 ask → ActionFlowStep                            │
│    → run_step 返回 FlowPause("action_response", ...)    │
│                                                         │
│  action_runner.run("action_response", ...)               │
│    → ActionResponse.run() → ActionResult(messages=[...]) │
│    → 回写 result.messages                                │
│    → != "action_listen" → 继续循环                       │
│                                                         │
│  第2轮:                                                  │
│  advance_flows                                          │
│    → 走 listen → ActionFlowStep                         │
│    → run_step 返回 FlowPause("action_listen")           │
│                                                         │
│  action_runner.run("action_listen", ...)                 │
│    → ActionListen.run() → ActionResult() 空              │
│    → == "action_listen" → break 退出循环                 │
└─────────────────────────────────────────────────────────┘
  │
  ▼
返回 TaskRunResult → 外层发消息给用户 → 系统等待输入
```

#### 类比记忆

| | FlowContinue | FlowPause | Action |
|---|---|---|---|
| **是什么** | while 循环的"continue"信号 | while 循环的"return"信号 | 外部操作的 Python 类 |
| **谁产生** | executor.run_step() | executor.run_step() | 由 ActionRunner 找到并执行 |
| **谁消费** | executor 的 while 循环 | run_task → action_runner.run() | 返回 ActionResult 回写 state |
| **有无副作用** | 无（纯状态机推进） | 无（只是指令载体） | **有**（发消息、调API、改数据） |
| **类比** | 高速公路上继续往前开 | 到收费站停车，递纸条"交50元" | 收费员按纸条干活 |

### 3.1 构造函数

```python
def __init__(self, *, max_steps: int = 250) -> None:
    self.max_steps = max_steps
```

`max_steps` 是单次 `advance_flows_until_next_action` 的最大推进步数，防止死循环（如两个步骤互相跳转）。

---

### 3.2 顶层调度：`run_task` 方法

```
run_task(state, flows, action_runner) → TaskRunResult
```

**完整业务流程**：

```
                    ┌──────────────────────┐
                    │     run_task 开始     │
                    └──────────┬───────────┘
                               │
                               ▼
                    ┌──────────────────────┐
                    │  advance_flows(state) │  ← 推进流程，直到需要执行某个 action
                    └──────────┬───────────┘
                               │
                               ▼
                    ┌──────────────────────┐
                    │ action_runner.run()   │  ← 执行该 action（发消息/调API等）
                    └──────────┬───────────┘
                               │
                               ├── 更新 slots（action 返回的 slot_updates）
                               ├── 收集 messages
                               ├── 记录 action_names
                               │
                               ▼
                      action_name == "action_listen" ?
                           │              │
                          Yes             No
                           │              │
                           ▼              │
                      退出循环      ───────┘
                      返回结果
```

**核心循环逻辑**：
1. 调用 `advance_flows` 推进流程，得到下一步要执行的 action
2. 调用 `action_runner.run()` 执行该 action
3. 将 action 返回的 slot_updates 写入 state
4. 如果 action 是 `action_listen`（等待用户输入），退出循环
5. 否则继续循环（action 可能触发了新一轮流程推进）

**为什么需要循环？** 因为一个 action 执行后可能修改了 state（如填了 slot），从而使得流程可以继续推进，再次产生新的 action——这个过程可能连续多次，直到最终需要用户输入为止。

---

### 3.3 流程推进入口：`advance_flows` 方法

```python
async def advance_flows(state, flows) -> FlowPause:
    if state.current_context is None:
        return FlowPause("action_listen")
    return await self.advance_flows_until_next_action(state, flows)
```

**极简逻辑**：
- 如果没有当前上下文（无活跃任务、无系统流程）→ 直接返回 `action_listen`（系统空闲，等用户说话）
- 否则 → 进入主推进循环

`current_context` 的属性定义（在 `DialogueState` 中）：
```python
@property
def current_context(self):
    return self.active_system_flow or self.active_task
```
系统流程优先于业务任务——例如用户正在回答系统追问时，系统流程占据主导。

---

### 3.4 主推进循环：`advance_flows_until_next_action` 方法

这是 executor 的**核心方法**，约 60 行代码实现了整个 DAG 遍历引擎。

```
while step_result 是 FlowContinue:
    │
    ├── [1] 步数保护检查
    │
    ├── [2] 获取 current_context（系统流程优先）
    │
    ├── [3] 根据 ctx.flow_id 找到当前 Flow，根据 ctx.step_id 找到当前 Step
    │      └── 如果 step 不存在 → end_current_flow → continue
    │
    ├── [4] 如果是 CollectSlotStep → 特殊前置处理：
    │      ├── _try_fill_from_focused_object()  自动填入已知信息
    │      └── _advance_collect_step()          校验已填值，不合法则清空并返回错误响应
    │      └── 如果 produce 了 FlowPause → 作为 step_result，continue 到下一轮
    │
    ├── [5] 判断是否应该停留在当前 CollectSlotStep：
    │      ├── 是 → next_step = current_step（重新执行收集逻辑）
    │      └── 否 → _select_next_step() 按 Link 选择下一步
    │
    ├── [6] 更新 state.current_context.step_id = next_step.id
    │
    └── [7] run_step(next_step) → 得到 FlowContinue 或 FlowPause
```

#### 关键设计点

**A. 步数保护**（第3行~第6行）
```python
steps_taken += 1
if steps_taken > self.max_steps:
    raise RuntimeError(...)
```
防止流程定义错误导致死循环。

**B. 上下文驱动的步骤定位**（第68~84行）
```python
ctx = state.current_context          # 系统流程优先
flow = flows.flow_by_id(ctx.flow_id) # 找到当前流程
current_step = flow.step_by_id(ctx.step_id) if ctx.step_id else flow.start_step()
```
- `ctx.step_id` 为 `None` → 从 start step 开始
- `ctx.step_id` 有值 → 从上次中断的位置继续
- `current_step` 为 `None` → 流程无法继续，结束当前流程

**C. CollectSlotStep 的两次处理**（第86~101行）
CollectSlotStep 在主循环中被处理了**两次**：
1. **第一次**（第86~93行）：在推进前的"预检"——如果这个 slot 已经被填了，检查校验规则；如果不合法，清空并返回错误提示
2. **第二次**（第104~106行）：在 `run_step` 中——如果 slot 未填，触发 `system_collect_information` 系统流程来收集

---

### 3.5 步骤执行器：`run_step` 方法

这是执行单个步骤的核心方法，根据步骤类型分发：

```
run_step(step, flow, state, flows) → FlowStepResult
    │
    ├── ActionFlowStep
    │   ├── _render_step_action()    Jinja2 渲染 action 名称
    │   ├── 如果渲染结果是 "action_listen" → 直接返回 FlowPause
    │   └── _resolve_action_args()   解析参数中的 context.xxx 引用
    │   └── 返回 FlowPause(action_name, action_kwargs)
    │
    ├── CollectSlotStep
    │   ├── slot 已填 → FlowContinue（跳过）
    │   ├── slot 未填 → 激活 system_collect_information 系统流程
    │   └── 返回 FlowContinue
    │
    ├── SetSlotsFlowStep
    │   └── 批量 set_slot() → FlowContinue
    │
    ├── EndFlowStep
    │   └── end_current_flow() → FlowContinue(has_flow_ended=True)
    │
    └── 其他未知类型 → FlowContinue（空转）
```

#### 3.5.1 ActionFlowStep 的处理

```python
action_name = self._render_step_action(step.action, state)
# 例如 YAML 中定义 action: "action_llm_rephrase"
# 或者带模板: "action_{{ context.some_var }}"
```

- Jinja2 动态渲染 action 名称，支持根据上下文动态选择 action
- 如果渲染结果是 `action_listen`，不执行任何操作直接返回（意味着"这步不需要做任何事，等用户"）
- 参数中的 `context.xxx` 引用会被解析为实际值

#### 3.5.2 CollectSlotStep 的处理

核心判断：
```python
if self._is_slot_filled(step.slot_name, state):
    return FlowContinue()  # 已经收集到了，跳过
```

未收集到时：
```python
state.activate_system_flow(CollectSystemContext(
    step_id=start_step.id,
    slot_name=step.slot_name,
    response={...}  # 包含 mode, text, prompt
))
```
这会激活一个系统流程（`system_collect_information`），包含询问用户的提示文本。系统流程激活后，`current_context` 会变成系统流程，下一次循环会走到系统流程的步骤中。

#### 3.5.3 SetSlotsFlowStep 的处理

批量设置槽位值，常用于流程中的初始化/默认值设置：
```python
for slot_item in step.slots:
    state.set_slot(slot_item["key"], slot_item["value"])
```

#### 3.5.4 EndFlowStep 的处理

```python
end_current_flow(state, flows)
return FlowContinue(has_flow_ended=True)
```
结束当前流程（含系统流程或业务任务），触发完成回调流程（`system_completed`）。

---

### 3.6 步骤选择器：`_select_next_step` 方法

按照 YAML 中定义的边（Link）选择流程下一步。

```python
_select_next_step(step, flow, state) → FlowStep | None
    │
    └── 遍历 step.next（Link 列表）
        ├── StaticLink     → 无条件跳转到 target
        ├── ConditionalLink → 满足 condition 表达式则跳转
        │                     不满足则继续检查下一个 Link
        └── FallbackLink   → 兜底跳转（前面的条件都不满足时）
```

**三种 Link 类型**：

| Link 类型 | YAML 写法 | 含义 |
|-----------|-----------|------|
| `StaticLink` | `next: target_id` | 无条件顺序跳转 |
| `ConditionalLink` | `next: [{if: "expr", then: id}]` | 条件满足时跳转 |
| `FallbackLink` | `next: [{else: id}]` | 前面条件都不满足时的兜底 |

**遍历逻辑**：按顺序检查每个 Link，`ConditionalLink` 的条件满足才跳转，都不满足时 `FallbackLink` 兜底。如果没有任何 Link 匹配，返回 `None`（流程结束）。

---

### 3.7 条件求值器：`_evaluate_condition` 静态方法

```python
@staticmethod
def _evaluate_condition(expression, state, flow, step) -> bool:
    document = {
        "slots": state.visible_slots(),
        "context": dict(state.current_context_data()),
        "flow_id": flow.id,
        "step_id": step.id,
    }
    return bool(eval(expression, {"__builtins__": {}}, document))
```

**安全设计**：
- 使用 `{"__builtins__": {}}` 屏蔽所有内置函数，防止代码注入
- 表达式只能访问 `slots`、`context`、`flow_id`、`step_id` 四个变量

典型条件表达式：
```
slots.get('product_id') is not None
slots.get('order_status') == 'returned'
flow_id == 'return_flow'
```

---

### 3.8 CollectSlotStep 的预检：`_advance_collect_step` 方法

```python
_advance_collect_step(step, flow, state, flows) → FlowStepResult | None
```

**逻辑**：
1. slot 未填 → 返回 `None`（不需要预检干预）
2. slot 已填，无校验规则 → 返回 `None`（值已收集，正常走下一步）
3. slot 已填，有校验规则且满足 → 返回 `None`（校验通过）
4. slot 已填，有校验规则且**不满足**：
   - 清空该 slot（`state.set_slot(step.slot_name, None)`）
   - 如果有 `failure_response` → 返回 `FlowPause("action_response", ...)`（发送错误提示给用户）
   - 如果没有 `failure_response` → 返回 `FlowContinue()`（静默重试）

这个设计实现了槽位校验的闭环：用户输入不合法 → 清空 → 提示 → 用户重新输入 → 再次校验。

---

### 3.9 聚焦对象自动填槽：`_try_fill_from_focused_object` 方法

```python
_FOCUSED_OBJECT_SLOT_MAP = {
    ("order",   "order_number"): lambda fo: fo.id,
    ("product", "product_id"):   lambda fo: fo.id,
}

def _try_fill_from_focused_object(self, step, state):
    if self._is_slot_filled(step.slot_name, state):
        return  # 已经填了就不覆盖
    fo = state.focused_object
    if fo is None:
        return  # 没有聚焦对象
    extractor = self._FOCUSED_OBJECT_SLOT_MAP.get((fo.type, step.slot_name))
    if extractor is not None:
        state.set_slot(step.slot_name, extractor(fo))
```

**场景**：用户在前端点击了某个订单 → 该订单成为 `focused_object` → 当流程需要收集 `order_number` 时自动填入，无需再问用户。

这是一个典型的"上下文感知"优化，减少不必要的交互。

---

### 3.10 参数解析器：`_resolve_action_args` 系列方法

支持三种参数格式：

```yaml
# 1. 字符串引用
args: "context.order_id"

# 2. 字典（可嵌套 context 引用）
args:
  order_id: "context.order_id"
  amount: 100

# 3. 列表
args:
  - "context.product_ids"
  - "context.user_id"
```

解析链路：
```
_resolve_action_args(raw_args, context)
  └── _resolve_argument_value(value, context)    ← 递归处理 dict/list
        └── _resolve_context_reference(ref, context)  ← 解析 "context.a.b.c" 格式
```

`_resolve_context_reference` 支持通过点号路径逐层访问嵌套的 dict 或对象属性：
```python
"context.order.detail.price"  → context["order"]["detail"]["price"]
```

---

### 3.11 Action 名称模板渲染：`_render_step_action` 方法

```python
@staticmethod
def _render_step_action(action_name, state):
    if "{{" not in action_name:
        return action_name  # 无模板语法，直接返回
    return Template(action_name).render(context=state.current_context_data())
```

支持 Jinja2 模板，使得 action 可以根据上下文动态决定：
```yaml
action: "action_{{ 'rephrase' if context.mode == 'llm' else 'static' }}_response"
```

---

## 四、完整业务流程示例

假设用户发起退货流程，YAML 定义如下：

```yaml
flows:
  - id: return_flow
    steps:
      - id: start
        type: start
        next: ask_order_number

      - id: ask_order_number
        type: collect
        slot_name: order_number
        response:
          mode: static
          text: "请提供您的订单号"
        next: verify_order

      - id: verify_order
        type: action
        action: action_check_order
        args:
          order_number: "context.order_number"
        next:
          - if: "context.get('valid')"
            then: confirm
          - else: invalid_order

      - id: invalid_order
        type: action
        action: action_response
        args:
          text: "未找到该订单"
        next: end

      - id: confirm
        type: action
        action: action_confirm_return
        next: end

      - id: end
        type: end
```

### 执行时序

```
[用户] "我要退货" → NLU 识别意图 → 启动 return_flow
    │
    │  run_task 开始循环
    │
    ▼
┌──────────────────────────────────────────────────┐
│ 第1轮：advance_flows → FlowPause("action_response")│
│                                                      │
│ 内部过程：                                            │
│  start → ask_order_number (CollectSlotStep)           │
│    → slot 为空 → 激活 system_collect_information        │
│    → 系统流程产生 action_response("请提供您的订单号")     │
│                                                      │
│ action_runner.run("action_response", text="请提供...") │
│ → 发送消息给用户                                       │
│                                                      │
│ action_name != "action_listen" → 继续循环              │
└──────────────────────────────────────────────────┘
    │
    ▼
┌──────────────────────────────────────────────────┐
│ 第2轮：advance_flows → FlowPause("action_listen")  │
│                                                      │
│ 内部过程：                                            │
│  system_collect_information 执行后回到 ask_order_number│
│  slot 仍为空 → 继续等待用户输入                         │
│  collect 步骤产生 action_listen                        │
│                                                      │
│ action_runner.run("action_listen") → 退出 run_task    │
└──────────────────────────────────────────────────┘
    │
    ▼
[等待用户输入...]

    │
[用户] "12345"
    │
    ▼
┌──────────────────────────────────────────────────┐
│ 第3轮：advance_flows → FlowPause("action_check_order")│
│                                                      │
│ 内部过程：                                            │
│  NLU 提取 order_number=12345 → set_slot()             │
│  _advance_collect_step → slot 已填，校验通过           │
│  _select_next_step → ask_order_number.next = verify   │
│  run_step(verify_order) → ActionFlowStep              │
│    → action: "action_check_order"                     │
│    → args: {order_number: "12345"} (已解析 context)    │
│                                                      │
│ action_runner.run("action_check_order", ...)           │
│ → 调用订单系统校验                                     │
│ → 返回 slot_updates: {valid: true}                    │
│ → set_slot("valid", true)                             │
│                                                      │
│ action_name != "action_listen" → 继续循环              │
└──────────────────────────────────────────────────┘
    │
    ▼
┌──────────────────────────────────────────────────┐
│ 第4轮：advance_flows → FlowPause("action_confirm_return")│
│                                                      │
│ 内部过程：                                            │
│  _select_next_step → 条件 "context.get('valid')" 为真  │
│    → target = confirm                                 │
│  run_step(confirm) → ActionFlowStep                   │
│                                                      │
│ action_runner.run("action_confirm_return")             │
│ → 创建退货单                                           │
│                                                      │
│ action_name != "action_listen" → 继续循环              │
└──────────────────────────────────────────────────┘
    │
    ▼
┌──────────────────────────────────────────────────┐
│ 第5轮：advance_flows → FlowPause("action_listen")  │
│                                                      │
│ 内部过程：                                            │
│  _select_next_step → confirm.next = end               │
│  run_step(end) → EndFlowStep                         │
│    → end_current_flow()                               │
│    → 触发 system_completed（发送完成消息）              │
│  current_context 变为 None                            │
│  advance_flows → FlowPause("action_listen")           │
└──────────────────────────────────────────────────┘
```

---

## 五、关键设计总结

| 设计点 | 说明 |
|--------|------|
| **系统流程优先** | `current_context = active_system_flow or active_task`，保证系统追问不被业务任务打断 |
| **双轨道架构** | 业务任务（TaskContext）+ 系统流程（SystemContext）两条轨道，系统流程用于收集信息、确认、纠错等 |
| **槽位自动填充** | `_try_fill_from_focused_object` 利用前端上下文减少冗余交互 |
| **槽位校验闭环** | `_advance_collect_step` 实现"填值→校验→清空→提示→重填"循环 |
| **安全表达式求值** | `_evaluate_condition` 使用 `__builtins__: {}` 屏蔽危险函数 |
| **步数保护** | `max_steps` 防止流程定义错误导致的死循环 |
| **递归参数解析** | `_resolve_argument_value` 递归处理 dict/list 中的 `context.xxx` 引用 |
| **Jinja2 动态 Action** | `_render_step_action` 支持根据上下文动态选择 action |

---

## 六、模块依赖关系

```
executor.py
├── steps.py          → FlowStep 及其子类定义
├── links.py          → 三种 Link 类型（Static / Conditional / Fallback）
├── model.py          → Flow, FlowsList, FlowSlot
├── lifecycle.py      → end_current_flow()
├── step_result.py    → FlowContinue, FlowPause
├── contexts.py       → TaskContext, SystemContext, CollectSystemContext 等
├── state.py          → DialogueState（槽位、任务、系统流程管理）
├── message.py        → BotMessage
└── runner.py         → ActionRunner（执行具体 action，如发消息、调 API）
```