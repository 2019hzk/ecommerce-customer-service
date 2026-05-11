# Domain 层核心文件业务分析

## 概述

本文档分析了 `customer-service-backend` 项目中 `atguigu/domain` 目��下的三个核心文件的业务作用：

- `contexts.py` - 上下文类型层
- `message.py` - 消息模型层
- `state.py` - 对话状态管理层

---

## 1. message.py - 消息模型层

### 核心职责
定义对话系统中所有消息的数据结构

### 类结构

```
┌────────────���────────────────────────────────────────────┐
│                    Message (用户消息)                     │
├─────────────────────────────────────────────────────────┤
│  message_id, sender_id                                   │
│  type: TEXT | OBJECT                                     │
│  ├─ text: "我要退货"                                      │
│  └─ object: MessageObject (结构化数据)                    │
└─────────────────────────────────────────────────────────┘

┌────────���────────────────────────────────────────────────┐
│                   BotMessage (机器人回复)                 │
├─────────────────────────────────────────────────────────┤
│  text: "好的，我来帮您处理退货" (引导语)                   │
│  object: MessageObject (卡片/按钮等)                      │
└─────────────────────────────────────────────────────────┘
```

### 关键类定义

#### MessageType (枚举)
```python
class MessageType(str, Enum):
    TEXT = "text"      # 普通文本
    OBJECT = "object"  # 对象
```

#### MessageObject
```python
@dataclass(slots=True)
class MessageObject:
    type: str                              # 业务类型 (如 "image", "link_card", "payment_button")
    id: str                                # 消息ID
    title: str = ""                        # 消息标题
    attributes: Dict[str, Any]             # 消息属性
```

#### Message (用户消息)
```python
@dataclass(slots=True)
class Message:
    message_id: str
    sender_id: str
    type: MessageType           # TEXT 或 OBJECT
    text: str | None = None
    object: MessageObject | None = None
```

#### BotMessage (机器人回复)
```python
@dataclass(slots=True)
class BotMessage:
    text: str | None = None             # 文字负责引导和语气
    object: MessageObject | None = None # 对象负责展示核心业务数据
```

#### ProcessResult
```python
@dataclass(slots=True)
class ProcessResult:
    sender_id: str
    message_id: str
    messages: List[BotMessage]
```

### 设计亮点

**双层 type 设计**:
- 外层 `MessageType` 决定大形态 (text/object)
- 内层 `object.type` 决定具体业务类型 (订单卡片、商品链接等)

**分离关注点**:
- `text` 负责说什么 (语气/引导)
- `object` 负责展示什么 (结构化业务数据)

---

## 2. contexts.py - 上下文类型层

### 核心职责
定义对话流程的执行上下文，支持**多任务/中断/恢复**机制

### 类层次结构

```
                    ┌──────────────────┐
                    │  TaskContext     │ ← 用户发起的业务流程
                    │  (业务任务)       │   如: 退货流程、查询订单
                    ├──────────────────┤
                    │ flow_id          │
                    │ step_id          │
                    │ slots (槽位数据)  │
                    └──────────────────┘
                           ▲
                           │ 暂停/恢复
                           ▼
                    ┌──────────────────┐
                    │ SystemContext    │ ← 系统发起的交互流程
                    │ (系统流程)        │   如: 收集信息、确认、纠错
                    ├──────────────────┤
         ┌──────────┤   type 字段      │ ────────────┐
         │          └──────────────────┘             │
         │                                         │
    ┌────┴────┐   ┌──────────┐   ┌──────────┐      │
    │ Collect │   │ Started  │   │Interrupted│     │
    │(收集信息)│   │(任务开始)│   │ (任务打断) │     ...
    └─────────┘   └──────────┘   └──────────┘
```

### TaskContext (业务任务上下文)

```python
@dataclass(slots=True)
class TaskContext:
    """业务任务执行快照（对应用户发起的对话流程）"""

    flow_id: str                    # 流程ID (如 "return_flow")
    step_id: str | None = None      # 当前步骤ID
    slots: Dict[str, Any]           # 槽位数据 (收集的用户信息)
```

### SystemContext (系统流程上下文)

**基类**:
```python
@dataclass(slots=True)
class SystemContext:
    """系统流程执行快照（对应系统发起的交互）"""
    flow_id: str
    step_id: str | None = None
```

### flow_id 与 step_id 的区别

#### 在 TaskContext 中

| 字段 | 含义 | 粒度 | 示例 |
|------|------|------|------|
| `flow_id` | **流程标识** | 整个业务流程 | `return_flow` (退货流程) |
| `step_id` | **步骤标识** | 流程中的某个节点 | `collect_order_id` (收集订单号) |

**层级关系**:
```
flow_id: return_flow (退货流程)
│
├── step_id: init              (初始化)
├── step_id: collect_order_id  (收集订单号)    ← 当前执行到这里
├── step_id: verify_order      (验证订单)
├── step_id: confirm_return    (确认退货)
└── step_id: complete          (完成)
```

**类比理解**:
- **flow_id** = 电影名称（整个故事）
- **step_id** = 章节编号（故事的某个片段）

`flow_id` 在整个流程中不变，`step_id` 随着流程推进不断变化。

#### 在 SystemContext 中

| 字段 | 含义 | 特性 |
|------|------|------|
| `flow_id` | 系统流程类型标识 | **固定值**，标识这是哪种系统流程 |
| `step_id` | 系统流程中的步骤标识 | **动态值**，标识系统流程执行到哪一步 |

**flow_id 示例** (每个子类固定):
```python
CollectSystemContext.flow_id = "system_collect_information"
StartedSystemContext.flow_id = "system_task_started"
ResumedSystemContext.flow_id = "system_task_resumed"
# ...
```

**step_id 示例** (动态变化):
```python
CollectSystemContext(step_id="ask_order_id")   # 询问订单号
CollectSystemContext(step_id="ask_reason")     # 询问退货原因
```

#### 为什么子类需要封装 step_id？

**设计意图：状态机管理**

每个系统流程内部也是一个**状态机**，需要记录当前执行到哪一步：

```
CollectSystemContext 状态机：
┌─────────────┐
│ ask_order_id │ ← 当前 step_id
├─────────────┤
│ ask_reason   │
├─────────────┤
│ confirm_info │
└─────────────┘
```

**实际场景示例**:
```python
# 退货流程需要收集多个信息
state.activate_system_flow(
    CollectSystemContext(
        step_id="ask_order_id",      # 第1步：问订单号
        slot_name="order_id"
    )
)

# 用户回复订单号后
state.set_slot("order_id", "12345")
state.update_current_step("ask_reason")  # 更新到第2步

# 激活新的收集流程
state.activate_system_flow(
    CollectSystemContext(
        step_id="ask_reason",         # 第2步：问原因
        slot_name="reason"
    )
)
```

#### TaskContext 与 SystemContext 对比

| 维度 | TaskContext (业务任务) | SystemContext (系统流程) |
|------|------------------------|--------------------------|
| **flow_id** | 业务类型：`return_flow` | 系统流程类型：`system_collect_information` |
| **step_id** | 业务步骤：`collect_info` | 系统流程步骤：`ask_order_id` |
| **层级关系** | 业务 > 步骤 | 系统流程 > 步骤 |
| **变化频率** | 随业务推进变化 | 随系统交互推进变化 |

#### 嵌套关系示例

```
用户退货场景：
┌─────────────────────────────────────┐
│ TaskContext                         │
│ flow_id: "return_flow"              │
│ step_id: "collect_info"             │ ← 业务步骤：收集信息
├─────────────────────────────────────┤
│ SystemContext (嵌套在业务步骤中)      │
│ flow_id: "system_collect_information"│
│ step_id: "ask_order_id"             │ ← 系统步骤：问订单号
└─────────────────────────────────────┘
```

**关键点**:
1. `SystemContext.step_id` 管理**系统流程内部**的状态
2. `TaskContext.step_id` 管理**业务流程**的状态
3. 系统流程是嵌套在业务步骤中的**子状态机**

### 7种系统流程类型

| 类型 | 类名 | flow_id | 场景示例 |
|------|------|---------|----------|
| 收集信息 | `CollectSystemContext` | `system_collect_information` | "请问订单号是多少？" |
| 任务开始 | `StartedSystemContext` | `system_task_started` | "好的，开始为您处理退货" |
| 任务恢复 | `ResumedSystemContext` | `system_task_resumed` | "继续之前的查询订单流程" |
| 任务打断 | `InterruptedSystemContext` | `system_task_interrupted` | "当前退货被打断，开始新任务" |
| 任务取消 | `CanceledSystemContext` | `system_task_canceled` | "退货已取消" |
| 无法处理 | `CannotHandleSystemContext` | `system_cannot_handle` | "抱歉，无法处理您的请求" |
| 流程完成 | `CompletedSystemContext` | `system_completed` | "退货流程已完成" |

### 各子类详细定义

#### CollectSystemContext (收集槽位信息)
```python
@dataclass(slots=True)
class CollectSystemContext(SystemContext):
    flow_id: str = "system_collect_information"
    slot_name: str = ""               # 要收集的槽位名称
    response: Dict[str, Any]          # 收集到的响应数据
```

#### StartedSystemContext (任务开始通知)
```python
@dataclass(slots=True)
class StartedSystemContext(SystemContext):
    flow_id: str = "system_task_started"
    started_flow_id: str = ""         # 被启动的任务ID
    started_flow_name: str = ""       # 被启动的任务名称
```

#### InterruptedSystemContext (任务打断通知)
```python
@dataclass(slots=True)
class InterruptedSystemContext(SystemContext):
    flow_id: str = "system_task_interrupted"
    interrupted_flow_id: str = ""     # 被打断的任务ID
    interrupted_flow_name: str = ""   # 被打断的任务名称
    started_flow_id: str = ""         # 新启动的任务ID
    started_flow_name: str = ""       # 新启动的任务名称
```

#### ResumedSystemContext (任务恢复通知)
```python
@dataclass(slots=True)
class ResumedSystemContext(SystemContext):
    flow_id: str = "system_task_resumed"
    resumed_flow_id: str = ""         # 被恢复的任务ID
    resumed_flow_name: str = ""       # 被恢复的任务名称
```

#### CanceledSystemContext (任务取消通知)
```python
@dataclass(slots=True)
class CanceledSystemContext(SystemContext):
    flow_id: str = "system_task_canceled"
    canceled_flow_id: str = ""        # 被取消的任务ID
    canceled_flow_name: str = ""      # 被取消的任务名称
```

#### CannotHandleSystemContext (无法处理)
```python
@dataclass(slots=True)
class CannotHandleSystemContext(SystemContext):
    flow_id: str = "system_cannot_handle"
    reason: str | None = None         # 无法处理的原因
```

#### CompletedSystemContext (流程完成)
```python
@dataclass(slots=True)
class CompletedSystemContext(SystemContext):
    flow_id: str = "system_completed"
    previous_flow_name: str = ""      # 已完成的流程名称
```

---

## 3. state.py - 对话状态管理层

### 核心职责
管理完整的对话状态，是整个对话系统的**状态中枢**

### 核心数据结构

#### DialogueState (主状态类)

```
┌─────────────────────────────────────────────────────────────────┐
│                      DialogueState                              │
├─────────────────────────────────────────────────────────────────┤
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ 任务轨道 (Task Track)                                    │   │
│  │  active_task: TaskContext          当前执行的业务任务     │   │
│  │  paused_tasks: List[TaskContext]   被中断/挂起的任务     │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ 系统流程 (System Flow)                                   │   │
│  │  active_system_flow              系统发起的交互         │   │
│  │                                 优先级高于业务任务       │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ 聚焦对象 (Focused Object)                                 │   │
│  │  focused_object                 当前关注的订单/商品     │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │ 会话历史 (Session History)                                │   │
│  │  sessions: List[Session]            历史会话记录          │   │
│  │  current_session_id                当前活跃会话          │   │
│  │  pending_turn: Turn                 处理中的轮次         │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│  current_context = active_system_flow OR active_task            │
└─────────────────────────────────────────────────────────────────┘
```

### 辅助数据结构

#### Turn (对话轮次)
```python
@dataclass(slots=True)
class Turn:
    """一次对话轮次"""
    turn_id: str
    input_message: Message               # 用户输入消息
    assistant_messages: List[BotMessage]  # 助手回复消息
```

#### Session (会话)
```python
@dataclass(slots=True)
class Session:
    """一个会话，将多个轮次按活跃窗口分组"""
    session_id: str
    started_at: float
    last_activity_at: float
    closed_at: float | None = None
    turns: List[Turn]
```

#### FocusedObject (聚焦对象)
```python
@dataclass(slots=True)
class FocusedObject:
    """当前对话聚焦的业务对象（如订单、商品）"""
    type: str                              # 对象类型
    id: str                                # 对象ID
    title: str = ""                        # 对象标题
    attributes: Dict[str, Any]             # 对象属性
```

### 关键方法

#### 任务管理
```python
start_new_task(flow_id: str, step_id: str) -> TaskContext
# 创建并激活一个新的业务任务

pause_active_task() -> Optional[TaskContext]
# 将当前活跃任务移入暂停列表，返回被暂停的任务

resume_task(flow_id: str | None = None) -> Optional[TaskContext]
# 从暂停列表中恢复任务，返回恢复的任务

cancel_active_task() -> Optional[TaskContext]
# 取消当前活跃任务，返回被取消的任务
```

#### 系统流程管理
```python
activate_system_flow(ctx: SystemContext) -> None
# 激活一个系统流程（替换当前系统流程）

end_system_flow() -> Optional[SystemContext]
# 结束当前系统流程，返回被结束的系统流程
```

#### 槽位管理
```python
set_slot(name: str, value: Any) -> None
# 存储槽位数据到当前活跃任务

get_slot(name: str, default: Any = None) -> Any
# 从当前活跃任务获取槽位数据

visible_slots() -> Dict[str, Any]
# 获取当前活跃任务的所有可见槽位
```

#### 执行上下文辅助
```python
current_context -> TaskContext | SystemContext | None
# 当前正在执行的上下文（系统流程优先）

current_flow_id() -> str | None
# 获取当前流程ID

current_step_id() -> str | None
# 获取当前步骤ID

update_current_step(step_id: str) -> None
# 更新当前步骤ID
```

#### 聚焦对象管理
```python
set_focused_object(message_object: MessageObject) -> None
# 设置聚焦的业务对象
```

#### 会话管理
```python
start_session(session_id: str) -> Session
# 启动新会话

close_current_session() -> Optional[Session]
# 关闭当前会话

ensure_active_session() -> Session
# 确保有活跃会话，没有则创建

begin_turn(message: Message) -> Turn
# 开始新的对话轮次

commit_pending_turn() -> Optional[Turn]
# 提交待处理的轮次到会话

recent_turns(max_turns: int) -> List[Turn]
# 获取最近的对话轮次
```

#### 状态重置
```python
reset_runtime_state_for_new_session() -> None
# 重置运行时状态（任务、系统流程、聚焦对象等）

clone() -> DialogueState
# 深拷贝当前状态
```

---

## 三者协作关系

### 数据流转图

```
┌─────────────┐
│ 用户输入    │
│ "我要退货"  │
└──────┬──────┘
       ▼
┌─────────────────────────────────────────┐
│  Message                                │
│  - type: TEXT                           │
│  - text: "我要退货"                      │
└──────┬──────────────────────────────────┘
       ▼
┌─────────────────────────────────────────┐
│  DialogueEngine 处理                     │
│  - 识别意图                              │
│  - 决策流程                              │
└──────┬──────────────────────────────────┘
       ▼
┌─────────────────────────────────────────┐
│  操作 DialogueState                     │
│  - start_new_task("return_flow")        │
│  - set_slot("intent", "return")         │
└──────┬──────────────────────────────────┘
       ▼
┌─────────────────────────────────────────┐
│  更新 Context                           │
│  - TaskContext.flow_id = "return_flow"  │
│  - TaskContext.step_id = "collect_info" │
└──────┬──────────────────────────────────┘
       ▼
┌─────────────────────────────────────────┐
│  缺少订单号 → 激活系统流程               │
│  - activate_system_flow(                │
│      CollectSystemContext("order_id"))  │
└──────┬──────────────────────────────────┘
       ▼
┌─────────────────────────────────────────┐
│  生成 BotMessage 返回                    │
│  - text: "请提供订单号"                  │
│  - object: 订单输入卡片                  │
└─────────────────────────────────────────┘
```

### 典型流程示例：用户退货

```
步骤1: 用户说"我要退货"
├─ Message(text="我要退货")
├─ state.start_new_task("return_flow")
└─ TaskContext(flow_id="return_flow", step_id="init")

步骤2: 发现缺少订单号
├─ state.activate_system_flow(CollectSystemContext("order_id"))
└─ 返回 BotMessage(text="请提供您的订单号")

步骤3: 用户提供订单号 "12345"
├─ Message(text="12345")
├─ state.set_slot("order_id", "12345")
├─ state.end_system_flow()
└─ state.update_current_step("verify_order")

步骤4: 继续退货流程
├─ 验证订单...
├─ state.update_current_step("process_return")
└─ 返回 BotMessage(text="退货申请已提交")
```

### 中断与恢复示例

```
场景: 用户在退货流程中突然想查订单

1. 当前状态
   active_task = TaskContext(flow_id="return_flow", slots={"order_id": "123"})

2. 用户说"先帮我查一下订单状态"
   state.pause_active_task()
   → paused_tasks = [TaskContext(flow_id="return_flow")]

3. 启动新任务
   state.start_new_task("query_order")
   state.activate_system_flow(InterruptedSystemContext(...))
   → active_task = TaskContext(flow_id="query_order")

4. 查询完成后
   state.cancel_active_task()
   state.resume_task("return_flow")
   → active_task = TaskContext(flow_id="return_flow", slots={"order_id": "123"})
```

---

## 设计模式总结

### 1. 状态模式 (State Pattern)
- `DialogueState` 维护整个对话的状态
- 通过 `current_context` 属性动态获取当前执行上下文

### 2. 策略模式 (Strategy Pattern)
- `SystemContext` 的多个子类实现不同的系统流程策略
- 通过 `type` 字段动态选择具体实现

### 3. 命令模式 (Command Pattern)
- `Message` 和 `BotMessage` 封装了消息的传递
- 支持序列化/反序列化 (`to_dict` / `from_dict`)

### 4. 备忘录模式 (Memento Pattern)
- `paused_tasks` 保存被中断的任务状态
- 支持任务的恢复 (`resume_task`)

---

## 数据持久化

### 数据库模型 (models/dialogue_state.py)

```python
class DialogueStateRecord(Base):
    """dialogue_states 表：每个用户一行，state_json 存储完整对话状态"""
    __tablename__ = "dialogue_states"

    sender_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    state_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
```

### 序列化流程

```
DialogueState.to_dict()
    ↓
JSON 序列化
    ↓
存储到 state_json 字段
    ↓
DialogueState.from_dict()
    ↓
还原为 DialogueState 对象
```

---

## 总结

| 文件 | 核心职责 | 关键类 |
|------|----------|--------|
| `message.py` | 定义消息数据结构 | `Message`, `BotMessage`, `MessageObject` |
| `contexts.py` | 定义流程执行上下文 | `TaskContext`, `SystemContext` 及7个子类 |
| `state.py` | 管理完整对话状态 | `DialogueState`, `Session`, `Turn` |

**三者关系**:
- `Message` 是输入/输出的载体
- `Context` 是流程执行的快照
- `DialogueState` 是整个对话的状态中枢，协调 Message 和 Context

这个设计支持:
- ✅ 多任务并发与切换
- ✅ 任务中断与恢复
- ✅ 系统流程与业务流程分离
- ✅ 槽位数据收集与管理
- ✅ 完整的会话历史记录
