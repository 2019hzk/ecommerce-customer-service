# Flow vs Task 及 _build_flow_slots 详解

## Flow（流程）= 蓝图，Task（任务）= 一次运行

用一个具体的 YAML 配置来对照理解：

### Flow：静态的流程模板

```yaml
# return_flow 的 YAML 定义
id: return_flow
description: "退货流程"
slots:                          # ← Flow.slots：流程级别的槽位定义
  - name: order_number
    type: str
    description: "订单号"
  - name: reason
    type: str
    description: "退货原因"
steps:                          # ← Flow.steps：步骤序列
  - id: start,          type: start
  - id: collect_order,  type: collect, slot_name: order_number
  - id: collect_reason, type: collect, slot_name: reason
  - id: verify,         type: action
  - id: end,            type: end
```

`Flow` 是一份**静态的蓝图**，定义好了：这个业务流程叫什么、需要哪些槽位、分几步走。它本身不存数据。

### Task：运行时的快照

用户说"我要退货"后，引擎基于 `return_flow` 创建了一个 `TaskContext`：

```
Turn 2: 用户刚填完订单号，系统正在收集退货原因
┌─────────────────────────────────────────────┐
│ TaskContext                                 │
│   flow_id = "return_flow"    ← 指向哪份蓝图  │
│   step_id = "collect_reason" ← 现在跑到了哪一步│
│   slots   = {                               │
│       "order_number": "E2024001"  ← 已收集  │
│   }                                         │
└─────────────────────────────────────────────┘
```

`Task` 是一份**运行时快照**——它回答三个问题：我在跑哪个流程？跑到哪一步了？已经收集到了什么？

---

## _build_flow_slots 两行代码的对比

现在假设上述场景，跟踪 `_build_flow_slots` 的执行：

### 第一步：拿流程的槽位定义

```python
slot_defs = list(current_flow.slots)
# ↓ 来自 return_flow 的 YAML 定义
# [FlowSlot(name="order_number", type="str", description="订单号"),
#  FlowSlot(name="reason",       type="str", description="退货原因")]
```

这是蓝图层面的——它告诉你**这个流程需要哪些字段**，但不关心字段有没有值。此时 `slot_defs` 只有定义，没有 value。

### 第二步：拿任务的槽位数据

```python
task_slots = dict(getattr(task, "slots", {}) or {})
# ↓ 来自 TaskContext 运行时数据
# {"order_number": "E2024001"}
```

这是运行时层面的——它告诉你**已经收集到了什么值**。`reason` 还没收集，所以这里只有 `order_number`。

### 第三步：把两者合并

```python
# 遍历 slot_defs（流程定义），逐个从 task 中取对应的 value：
for slot_def in slot_defs:
    result.append({
        "name": slot_def.name,              # 来自 Flow
        "value": state.get_slot_from_task(  # 来自 Task
            task, slot_def.name
        ),
        "type": slot_def.type,              # 来自 Flow
        "description": slot_def.description, # 来自 Flow
    })

# 最终输出：
# [
#   {"name": "order_number", "value": "E2024001", "type": "str", "description": "订单号"},
#   {"name": "reason",       "value": None,       "type": "str", "description": "退货原因"},
# ]
```

---

## 另外那个循环处理什么？

```python
# 第三步中的额外循环：task 里有值的槽位，即使 flow 没声明，也补进来
for slot_name, slot_value in task_slots.items():
    if slot_value in (None, ""):
        continue
    slot_def = flows.slot_by_name(slot_name)  # 从全局仓库查定义
    slot_defs.append(slot_def)
```

这处理的是**跨流程携带数据**的场景。比如用户之前查过某商品，`slots` 里已经有了 `{"product_id": "P123"}`。切换到了 `return_flow` 后，这个流程自己的 YAML 里没声明 `product_id`，但 LLM 仍应该知道"用户手上有个商品 P123"。所以去全局 `FlowsList.slots` 查定义，补进输出。

## 一句话

**`Flow.slots` = 就诊流程表上印的"需要填出生日期、过敏史"（模板定义），`Task.slots` = 当前病历上实际写了"出生日期=1990-01-01"（运行时数据）。** `_build_flow_slots` 把模板和实际数据合在一起，告诉 LLM：哪些已经填好了，哪些还空着需要问。
