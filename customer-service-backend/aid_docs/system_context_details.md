# SystemContext 子类详解

本文档详细解释 `contexts.py` 中 7 种系统流程上下文的业务含义和使用场景。

---

## 概览

| 类型 | 类名 | flow_id | 触发时机 |
|------|------|---------|----------|
| 收集信息 | `CollectSystemContext` | `system_collect_information` | 缺少必要信息时 |
| 任务开始 | `StartedSystemContext` | `system_task_started` | 新任务启动时 |
| 任务恢复 | `ResumedSystemContext` | `system_task_resumed` | 恢复暂停任务时 |
| 任务打断 | `InterruptedSystemContext` | `system_task_interrupted` | 任务被新任务打断时 |
| 任务取消 | `CanceledSystemContext` | `system_task_canceled` | 任务被取消时 |
| 无法处理 | `CannotHandleSystemContext` | `system_cannot_handle` | 系统无法处理请求时 |
| 流程完成 | `CompletedSystemContext` | `system_completed` | 任务完成时 |

---

## 1. CollectSystemContext - 收集信息

### 业务含义

当用户发起一个任务但**缺少必要信息**时，系统需要主动询问用户收集数据。

### 类定义

```python
@dataclass(slots=True)
class CollectSystemContext(SystemContext):
    """系统流程：收集槽位信息"""

    flow_id: str = "system_collect_information"
    slot_name: str = ""              # 要收集的槽位名称
    response: Dict[str, Any]         # 收集到的响应数据
```

### 业务场景

```
用户: "我要退货"
系统: "请提供您的订单号"     ← CollectSystemContext
用户: "12345"
系统: "请选择退货原因"       ← CollectSystemContext
用户: "商品质量问题"
系统: "好的，正在处理..."    ← 收集完成，继续业务流程
```

### 使用示例

```python
# 退货流程需要订单号，但用户没提供
state.activate_system_flow(
    CollectSystemContext(
        step_id="ask_order_id",
        slot_name="order_id",        # 告诉系统：我在收集 order_id
        response={}                  # 等待用户回复
    )
)

# 用户回复后
state.set_slot("order_id", "12345")  # 存入业务任务槽位
state.end_system_flow()              # 结束收集流程
```

### 设计目的

让系统在任何业务流程中**复用**收集逻辑，而不需要为每个流程单独实现。

---

## 2. StartedSystemContext - 任务开始

### 业务含义

当用户发起一个**新的业务任务**时，系统需要告知用户任务已开始。

### 类定义

```python
@dataclass(slots=True)
class StartedSystemContext(SystemContext):
    """系统流程：告知用户新任务已开始"""

    flow_id: str = "system_task_started"
    started_flow_id: str = ""         # 被启动的任务ID
    started_flow_name: str = ""       # 被启动的任务名称
```

### 业务场景

```
用户: "我要退货"
系统: "好的，开始为您处理退货申请"   ← StartedSystemContext
      "请提供订单号"
```

```
用户: "帮我查一下订单"
系统: "好的，开始查询您的订单"       ← StartedSystemContext
```

### 使用示例

```python
# 用户发起新任务
state.start_new_task("return_flow", "init")

# 激活任务开始通知
state.activate_system_flow(
    StartedSystemContext(
        step_id="notify_start",
        started_flow_id="return_flow",
        started_flow_name="退货申请"
    )
)

# 返回提示后结束系统流程
state.end_system_flow()
```

### 设计目的

- 让用户明确知道系统已理解意图
- 提供友好的交互反馈
- 记录任务开始状态

---

## 3. ResumedSystemContext - 任务恢复

### 业务含义

当用户**恢复之前被暂停的任务**时，系统需要告知用户任务已恢复。

### 类定义

```python
@dataclass(slots=True)
class ResumedSystemContext(SystemContext):
    """系统流程：告知用户恢复之前的任务"""

    flow_id: str = "system_task_resumed"
    resumed_flow_id: str = ""         # 被恢复的任务ID
    resumed_flow_name: str = ""       # 被恢复的任务名称
```

### 业务场景

```
场景: 用户在退货流程中突然查订单，查完后继续退货

用户: "继续退货"
系统: "好的，继续之前的退货申请"     ← ResumedSystemContext
      "您之前已提供订单号 12345"
      "请选择退货原因"
```

### 使用示例

```python
# 从暂停列表恢复任务
task = state.resume_task("return_flow")

# 激活恢复通知
state.activate_system_flow(
    ResumedSystemContext(
        step_id="notify_resume",
        resumed_flow_id="return_flow",
        resumed_flow_name="退货申请"
    )
)

# 返回提示后结束系统流程
state.end_system_flow()
```

### 设计目的

- 帮助用户回忆之前的上下文
- 提供无缝的对话体验
- 支持多任务切换场景

---

## 4. InterruptedSystemContext - 任务打断

### 业务含义

当用户**在执行一个任务时突然发起另一个任务**，系统需要告知用户当前任务被打断。

### 类定义

```python
@dataclass(slots=True)
class InterruptedSystemContext(SystemContext):
    """系统流程：告知用户当前任务被打断"""

    flow_id: str = "system_task_interrupted"
    interrupted_flow_id: str = ""     # 被打断的任务ID
    interrupted_flow_name: str = ""   # 被打断的任务名称
    started_flow_id: str = ""         # 新启动的任务ID
    started_flow_name: str = ""       # 新启动的任务名称
```

### 业务场景

```
场景: 用户正在退货，突然想查订单

用户: "我要退货"
系统: "好的，开始处理退货..."
用户: "等等，先帮我查一下订单状态"   ← 新请求打断当前任务
系统: "退货申请已暂停，开始查询订单"  ← InterruptedSystemContext
```

### 使用示例

```python
# 当前正在执行退货流程
# 用户突然发起查询订单请求

# 1. 暂停当前任务
paused_task = state.pause_active_task()

# 2. 激活打断通知
state.activate_system_flow(
    InterruptedSystemContext(
        step_id="notify_interrupt",
        interrupted_flow_id="return_flow",
        interrupted_flow_name="退货申请",
        started_flow_id="query_order",
        started_flow_name="查询订单"
    )
)

# 3. 启动新任务
state.start_new_task("query_order", "init")
```

### 设计目的

- 明确告知用户任务状态变化
- 让用户知道之前的任务可以恢复
- 提供清晰的多任务切换体验

---

## 5. CanceledSystemContext - 任务取消

### 业务含义

当用户**主动取消当前任务**时，系统需要告知用户任务已取消。

### 类定义

```python
@dataclass(slots=True)
class CanceledSystemContext(SystemContext):
    """系统流程：告知用户任务已取消"""

    flow_id: str = "system_task_canceled"
    canceled_flow_id: str = ""        # 被取消的任务ID
    canceled_flow_name: str = ""      # 被取消的任务名称
```

### 业务场景

```
用户: "我要退货"
系统: "好的，请提供订单号..."
用户: "算了，不退了"
系统: "好的，退货申请已取消"        ← CanceledSystemContext
```

```
用户: "取消当前操作"
系统: "查询订单已取消"              ← CanceledSystemContext
```

### 使用示例

```python
# 用户主动取消任务
canceled_task = state.cancel_active_task()

# 激活取消通知
state.activate_system_flow(
    CanceledSystemContext(
        step_id="notify_cancel",
        canceled_flow_id="return_flow",
        canceled_flow_name="退货申请"
    )
)

# 返回提示后结束系统流程
state.end_system_flow()
```

### 设计目的

- 确认用户的取消操作
- 提供清晰的结束反馈
- 区分"取消"和"暂停"（取消不可恢复）

---

## 6. CannotHandleSystemContext - 无法处理

### 业务含义

当系统**无法理解或处理用户的请求**时，需要告知用户原因。

### 类定义

```python
@dataclass(slots=True)
class CannotHandleSystemContext(SystemContext):
    """系统流程：无法处理当前请求"""

    flow_id: str = "system_cannot_handle"
    reason: str | None = None         # 无法处理的原因
```

### 业务场景

```
用户: "帮我订一张去火星的机票"
系统: "抱歉，我无法处理这个请求"     ← CannotHandleSystemContext
      "目前只支持地球范围内的服务"
```

```
用户: "转账给张三500元"
系统: "抱歉，我不支持转账功能"       ← CannotHandleSystemContext
      "请联系人工客服"
```

### 使用示例

```python
# 系统无法识别用户意图
state.activate_system_flow(
    CannotHandleSystemContext(
        step_id="cannot_handle",
        reason="未识别的意图类型：转账"
    )
)

# 返回提示后结束系统流程
state.end_system_flow()

# 清理状态
state.reset_runtime_state_for_new_session()
```

### 设计目的

- 优雅地处理异常情况
- 提供有意义的错误反馈
- 引导用户使用支持的功能

---

## 7. CompletedSystemContext - 流程完成

### 业务含义

当用户**完成一个业务任务**时，系统需要告知用户任务已完成并进行收尾。

### 类定义

```python
@dataclass(slots=True)
class CompletedSystemContext(SystemContext):
    """系统流程：任务完成收尾"""

    flow_id: str = "system_completed"
    previous_flow_name: str = ""      # 已完成的流程名称
```

### 业务场景

```
用户: "我要退货"
系统: "请提供订单号..."
用户: "12345"
系统: "请选择退货原因..."
用户: "商品质量问题"
系统: "退货申请已提交成功"           ← CompletedSystemContext
      "预计3-5个工作日处理"
```

### 使用示例

```python
# 任务执行完成
state.update_current_step("complete")

# 激活完成通知
state.activate_system_flow(
    CompletedSystemContext(
        step_id="notify_complete",
        previous_flow_name="退货申请"
    )
)

# 返回提示后结束系统流程
state.end_system_flow()

# 清理任务状态
state.active_task = None
```

### 设计目的

- 明确告知用户任务已完成
- 提供结束反馈和后续指引
- 为新的对话轮次做准备

---

## 状态流转图

```
                    ┌─────────────────┐
                    │   用户发起请求   │
                    └────────┬────────┘
                             │
              ┌──────────────┼──────────────┐
              │              │              │
              ▼              ▼              ▼
        ┌──────────┐  ┌──────────┐  ┌──────────────┐
        │ 新任务    │  │ 恢复任务  │  │ 无法处理     │
        └────┬─────┘  └────┬─────┘  └──────┬───────┘
             │              │               │
             ▼              ▼               ▼
    ┌─────────────────┐ ┌─────────────────┐ ┌─────────────────────┐
    │StartedSystemCtx │ │ResumedSystemCtx │ │CannotHandleSystemCtx│
    └────────┬────────┘ └────────┬────────┘ └─────────────────────┘
             │                   │
             ▼                   ▼
    ┌─────────────────────────────────────┐
    │           执行业务流程               │
    └────────────────┬────────────────────┘
                     │
          ┌──────────┼──────────┐
          │          │          │
          ▼          ▼          ▼
    ┌──────────┐ ┌──────────┐ ┌──────────┐
    │ 缺少信息  │ │ 被打断   │ │ 被取消   │
    └────┬─────┘ └────┬─────┘ └────┬─────┘
         │            │            │
         ▼            ▼            ▼
    ┌──────────┐ ┌──────────────┐ ┌──────────────┐
    │ Collect  │ │InterruptedCtx│ │CanceledSysCtx│
    │ SystemCtx│ └──────────────┘ └──────────────┘
    └────┬─────┘
         │
         ▼
    ┌──────────┐
    │ 收集完成  │
    └────┬─────┘
         │
         ▼
    ┌─────────────────┐
    │CompletedSystemCtx│
    └─────────────────┘
```

---

## 使用场景总结

| 场景 | 使用的 Context | 示例回复 |
|------|----------------|----------|
| 用户发起退货 | `StartedSystemContext` | "好的，开始处理退货" |
| 需要订单号 | `CollectSystemContext` | "请提供订单号" |
| 用户突然查订单 | `InterruptedSystemContext` | "退货已暂停，开始查询订单" |
| 用户说继续退货 | `ResumedSystemContext` | "继续之前的退货申请" |
| 用户说不退了 | `CanceledSystemContext` | "退货已取消" |
| 用户说转账 | `CannotHandleSystemContext` | "抱歉，不支持转账功能" |
| 退货完成 | `CompletedSystemContext` | "退货申请已提交" |

---

## 设计原则

1. **用户友好**: 每个状态变化都有明确反馈
2. **可追溯**: 记录任务的生命周期
3. **可恢复**: 支持任务暂停和恢复
4. **可扩展**: 新增系统流程只需添加新的子类
