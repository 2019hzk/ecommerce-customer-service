# ActionRunner 完整机制深度分析

## 一、整体定位

ActionRunner 是流程引擎与外部世界的**唯一出口**。FlowExecutor 推进到 `ActionFlowStep` 时产出 `FlowPause(action_name, action_kwargs)`，ActionRunner 负责找到对应的 Action 并执行它，然后将副作用（消息、槽位更新）通过 `ActionResult` 返回。

```
YAML Flow (编排) → FlowExecutor (推进) → FlowPause (指令) → ActionRunner (执行) → ActionResult (回写 state)
```

---

## 二、模块结构

```
task/actions/
├── base.py              ← Action 基类、ActionResult、ActionRegistry
├── runner.py            ← ActionRunner（调度器）
├── builder.py           ← build_action_runner() 装配入口
├── builtin/
│   ├── action_listen.py     ← ActionListen
│   ├── action_response.py   ← ActionResponse（最复杂的内置 Action）
│   └── registry.py          ← register_builtin_actions()
└── custom/
    ├── shared.py                ← HTTP 请求封装（fetch_order / fetch_logistics / fetch_product）
    ├── lookup_order_status.py   ← LookupOrderStatusAction
    ├── lookup_logistics.py      ← LookupLogisticsAction
    ├── recommend_similar_products.py ← RecommendSimilarProductsAction
    └── registry.py              ← register_custom_actions() 自动发现
```

---

## 三、核心类拆解

### 3.1 Action（抽象基类）

```python
# base.py
class Action(ABC):
    name: str  # 与 YAML 中 action: "xxx" 对应

    @abstractmethod
    async def run(self, state: DialogueState, **kwargs: Any) -> ActionResult:
        """子类实现具体业务逻辑"""
```

每个 Action 子类只有一个职责：实现 `run()` 方法。输入是**整个对话状态**和**YAML 中传入的 args**，输出是**ActionResult**。

### 3.2 ActionResult（执行结果）

```python
@dataclass(slots=True)
class ActionResult:
    messages: List[BotMessage]        # 要发给用户的消息
    slot_updates: Dict[str, Any]      # 要回写到 state 的槽位
```

这是 Action 与 FlowEngine 之间的**唯一协议**：

```
ActionResult
  ├── messages      → 被 run_task 收集到 result.messages，最终发给用户
  └── slot_updates  → 被 run_task 写回 state.set_slot()，影响后续流程分支
```

设计要点：Action **不直接修改 state**。它只返回数据，由 `run_task` 统一回写。这保证了：
- Action 是可测试的纯函数（输入 state + kwargs，输出 ActionResult）
- 状态修改有单一入口（`run_task` 的第 326-328 行）

### 3.3 ActionRegistry（注册表）

```python
class ActionRegistry:
    def __init__(self):
        self._actions: Dict[str, Action] = {}

    def register(self, action: Action) -> None:
        self._actions[action.name] = action  # 以 action.name 为 key

    def has(self, name: str) -> bool:
        return name in self._actions

    def get(self, name: str) -> Action:
        if name not in self._actions:
            raise KeyError(f"Unknown action '{name}'.")
        return self._actions[name]
```

本质是一个 `dict[str, Action]` 的封装。`action.name`（如 `"action_response"`）是注册 key。**没有优先级、没有拦截器、没有中间件**——是一个最简单的注册表模式。

### 3.4 ActionRunner（调度器）

```python
# runner.py
class ActionRunner:
    def __init__(self, registry: Optional[ActionRegistry] = None):
        self.registry = registry or ActionRegistry()

    async def run(self, action_name: str, state: DialogueState, **action_kwargs) -> ActionResult:
        if self.registry.has(action_name):
            action = self.registry.get(action_name)
            return await action.run(state, **action_kwargs)
        raise ValueError(f"Action '{action_name}' is not registered.")
```

**只有 15 行代码**，逻辑极简：

```
action_name ──→ registry.has()? ──→ registry.get() ──→ action.run(state, **kwargs) ──→ ActionResult
                        │
                        └── No → raise ValueError
```

---

## 四、Action 的三种形态

### 4.1 哨兵 Action：ActionListen

```python
class ActionListen(Action):
    name = "action_listen"

    async def run(self, state, **kwargs) -> ActionResult:
        return ActionResult()  # 空的，什么也不做
```

**唯一作用**：作为 `run_task` 循环的退出信号。不产生消息、不修改槽位、不调任何外部系统。它存在的意义是让 YAML 流程可以显式表达"这里需要等用户输入"。

### 4.2 消息 Action：ActionResponse

最复杂的 Action，支持三种模式。

```python
class ActionResponse(Action):
    name = "action_response"

    async def run(self, state, **kwargs) -> ActionResult:
        context = state.current_context_data()
        mode = str(kwargs.get("mode", "static"))
        text = kwargs.get("text")
        prompt_text = kwargs.get("prompt")
```

#### 三种模式对比

| 模式 | 机制 | 适用场景 | 输入 | 输出 |
|------|------|----------|------|------|
| `static` | Jinja2 模板渲染 | YAML 中已写死文案 | `text` 模板 | 渲染后的文本 |
| `rephrase` | LLM 改写 | 有建议回复但需要更自然 | `text` 模板 + `prompt` | LLM 润色后的文本 |
| `generate` | LLM 从零生成 | 没有预设回复 | `prompt` | LLM 生成的文本 |

#### static 模式

```python
if mode == "static":
    rendered = self._render(text or "", state, context)
    # 模板渲染：Template(text).render(slots=state.visible_slots(), context=context)
    return ActionResult(messages=[BotMessage(text=rendered)])
```

典型 YAML 配置：
```yaml
action: action_response
args:
  mode: static
  text: "订单{{ slots.order_number }}当前状态是：{{ slots.order_status }}。"
```

模板中可以访问 `slots` 和 `context` 两个变量，支持 Jinja2 完整语法。

#### rephrase 模式

```python
if mode == "rephrase":
    rendered = self._render(text or "", state, context)   # 先渲染基础模板
    result = await self._run_llm(                          # 再让 LLM 润色
        prompt_text=prompt_text,
        state=state,
        current_response=rendered,
        fallback_text=rendered,                            # LLM 失败时用原文
    )
    return ActionResult(messages=[BotMessage(text=result)])
```

典型 YAML 配置（`system_cannot_handle` 中）：
```yaml
action: action_response
args:
  mode: rephrase
  text: "我暂时没有查到合适的信息。你可以换个说法..."
  prompt: |
    你是一个中文电商客服助手，语气自然、友好、简洁。
    请基于下面的建议回复，生成一句更自然的中文回复...
    对话上下文：{history}
    用户最后一句：{user_message}
    建议回复：{current_response}
    改写后的回复：
```

LLM 调用链路：
```python
async def _run_llm(self, prompt_text, state, current_response, fallback_text):
    # 1. 构建对话历史
    transcript = self.transcript_builder.build_transcript(state.current_session_turns())

    # 2. 如果有 pending_turn（本轮用户消息），追加进去
    if state.pending_turn is not None:
        transcript = self.transcript_builder.append_user_message(transcript, pending_turn.input_message)
        user_message = pending_turn.input_message.text

    # 3. 构造 Prompt → LLM → 输出
    prompt = PromptTemplate.from_template(prompt_text)
    chain = prompt | self.llm | self.output_parser
    rewritten = (await chain.ainvoke({
        "history": transcript,
        "current_response": current_response,
        "user_message": user_message,
    })).strip()

    return rewritten or fallback_text or current_response
    #     ↑ 三层兜底：LLM 输出 → 原始文本 → 空字符串
```

#### generate 模式

```python
if mode == "generate":
    result = await self._run_llm(prompt_text=prompt_text, state=state,
                                  current_response="", fallback_text="")
    return ActionResult(messages=[BotMessage(text=result)])
```

没有预设的 `text`，完全由 LLM 根据 `prompt` 从零生成回复。当前 YAML 中暂时没有用到此模式，是预留的扩展点。

### 4.3 业务 Action：Lookup 系列

三个自定义 Action 共享同一个模式：

```
┌─────────────────────────────────────────┐
│ 1. 从 state 读取所需槽位                  │
│    state.get_slot("order_number")       │
│                                         │
│ 2. 调用外部 API（通过 shared.py）         │
│    await fetch_order(order_number)      │
│                                         │
│ 3. 将 API 返回转为 slot_updates           │
│    {"order_status": "...", ...}         │
│                                         │
│ 4. 返回 ActionResult(slot_updates={...})│
│    或 ActionResult(messages=[...])       │
└─────────────────────────────────────────┘
```

| Action | 读取槽位 | 调用的 API | 回填的槽位 |
|--------|----------|------------|------------|
| `LookupOrderStatusAction` | `order_number` | `GET /orders/{id}` | `order_status`, `order_summary` |
| `LookupLogisticsAction` | `order_number` | `GET /orders/{id}/logistics` | `tracking_number`, `logistics_company`, `logistics_status` |
| `RecommendSimilarProductsAction` | `product_id` | `GET /products/{id}` | 无（返回 messages） |

#### 以 LookupOrderStatusAction 为例

```python
class LookupOrderStatusAction(Action):
    name = "action_lookup_order_status"

    async def run(self, state, **kwargs):
        order_number = str(state.get_slot("order_number") or "").strip()
        payload = await fetch_order(order_number)  # HTTP GET

        if payload is None:  # API 调用失败
            return ActionResult(slot_updates={
                "order_status": "查询失败",
                "order_summary": "暂时无法查到该订单信息，请稍后再试。",
            })

        return ActionResult(slot_updates={
            "order_status": payload.get("status_desc") or "未知",
            "order_summary": _build_order_summary(payload),  # 拼装摘要文本
        })
```

**设计要点**：
- **不抛异常**：API 调用失败时返回降级数据，而不是让整个对话崩溃
- **不直接发消息**：只回填槽位，消息由后续的 `action_response` 步骤用模板拼接发出。这保持了"数据获取"和"消息渲染"的分离

---

## 五、注册机制

### 5.1 注册入口：build_action_runner

```python
# builder.py
def build_action_runner(llm=None, include_custom_actions=True) -> ActionRunner:
    action_runner = ActionRunner()
    register_builtin_actions(action_runner, llm=llm)       # 内置 Action
    if include_custom_actions:
        register_custom_actions(action_runner)              # 自定义 Action
    return action_runner
```

### 5.2 内置 Action 注册（手动）

```python
# builtin/registry.py
def register_builtin_actions(action_runner, llm=None):
    for action in (
        ActionListen(),
        ActionResponse(llm=llm),  # ← 注入 LLM 实例
    ):
        action_runner.registry.register(action)
```

内置 Action 是手动实例化并注册的。`ActionResponse` 需要 LLM 实例，在 `build_action_runner` 时注入。

### 5.3 自定义 Action 注册（自动发现）

```python
# custom/registry.py
def register_custom_actions(action_runner, package_name="atguigu.task.actions.custom"):
    package = importlib.import_module(package_name)

    for _, module_name, is_pkg in pkgutil.iter_modules(package.__path__):
        if is_pkg:
            continue
        module = importlib.import_module(module_name)  # 动态导入每个 .py 文件
        for action in _discover_actions(module):
            action_runner.registry.register(action)

def _discover_actions(module):
    actions = []
    for _, obj in inspect.getmembers(module, inspect.isclass):
        if not issubclass(obj, Action) or obj is Action:
            continue  # 跳过非 Action 子类
        if obj.__module__ != module.__name__:
            continue  # 跳过 import 进来的外部类
        actions.append(obj())  # 无参实例化
    actions.sort(key=lambda action: action.name)
    return actions
```

自动发现流程：
```
importlib.import_module("atguigu.task.actions.custom")
  │
  └── pkgutil.iter_modules() 遍历子模块
        ├── lookup_order_status.py → import → 扫描其中的 Action 子类
        ├── lookup_logistics.py    → import → 扫描其中的 Action 子类
        └── recommend_similar_products.py → import → 扫描其中的 Action 子类
              │
              └── 每个 Action 子类 → obj() 无参实例化 → registry.register()
```

**优点**：新增一个自定义 Action 只需在 `custom/` 目录下新建 `.py` 文件，无需修改任何注册代码。

---

## 六、基础设施层

### 6.1 HTTP 客户端

```python
# infrastructure/http_client.py
http_client = httpx.AsyncClient(timeout=5.0)
```

**模块级单例** `AsyncClient`，5 秒超时。所有自定义 Action 共享这一个客户端（连接复用、连接池）。

### 6.2 API 封装（shared.py）

```python
def _base_url() -> str:
    return settings.commerce_api_base_url.rstrip("/")

async def fetch_order(order_id: str) -> dict | None:
    try:
        r = await http_client.get(f"{_base_url()}/orders/{quote(order_id)}")
        return _extract_data(r.json())
    except Exception:
        return None  # 任何异常都吞掉，返回 None
```

三个 `fetch_*` 函数的共同模式：
1. 从 `settings.commerce_api_base_url` 获取基础 URL
2. URL 参数做 URL 编码（`quote`）
3. 用 `_extract_data` 从响应中取 `data` 字段
4. 任何异常 → 返回 `None`（不抛，由 Action 层做降级）

### 6.3 配置

```python
# conf/config.py — 从 .env 文件加载
class Settings(BaseSettings):
    llm_api_key: str
    llm_model: str
    llm_base_url: str
    commerce_api_base_url: str  # 商城 API 地址
    database_url: str
```

---

## 七、完整调用链路（end-to-end）

以用户说"查订单 20240501001"为例，追踪 ActionRunner 在其中的角色：

```
DialogueEngine.process()
  │
  ├── TurnPlanner → LLM 返回:
  │     {"task": {"commands": [
  │       {"command": "start_task", "flow": "order_status_query"},
  │       {"command": "set_slots", "slots": {"order_number": "20240501001"}}
  │     ]}}
  │
  ├── CommandProcessor.run()
  │     ├── start_new_task("order_status_query", step_id="start")
  │     └── set_slot("order_number", "20240501001")
  │
  └── FlowExecutor.run_task() → while 循环:

第1轮 advance_flows:
    start → ask_order_number(CollectSlotStep)
    → slot 已填 → 跳过
    → _select_next_step → lookup_order_status
    → run_step(lookup_order_status) → ActionFlowStep
    → FlowPause("action_lookup_order_status")

    ┌─────────────────────────────────────────────┐
    │ ActionRunner.run("action_lookup_order_status")│
    │   │                                           │
    │   ├── registry.get("action_lookup_order_status")
    │   │   → LookupOrderStatusAction 实例          │
    │   │                                           │
    │   ├── action.run(state)                       │
    │   │   ├── state.get_slot("order_number")      │
    │   │   │   → "20240501001"                     │
    │   │   ├── await fetch_order("20240501001")    │
    │   │   │   → GET /orders/20240501001           │
    │   │   │   → {"status_desc": "已发货", ...}    │
    │   │   └── return ActionResult(                │
    │   │         slot_updates={                    │
    │   │           "order_status": "已发货",        │
    │   │           "order_summary": "预计5月8日送达。"│
    │   │         }                                 │
    │   │       )                                   │
    │   └── 返回 ActionResult                       │
    └─────────────────────────────────────────────┘

    → run_task 回写:
        state.set_slot("order_status", "已发货")
        state.set_slot("order_summary", "预计5月8日送达。")
    → != "action_listen" → 继续 while

第2轮 advance_flows:
    _select_next_step → show_order_status
    → run_step(show_order_status) → ActionFlowStep
    → FlowPause("action_response", {
          mode: "static",
          text: "订单{{ slots.order_number }}当前状态是：{{ slots.order_status }}。{{ slots.order_summary }}"
      })

    ┌─────────────────────────────────────────────┐
    │ ActionRunner.run("action_response", ...)     │
    │   │                                           │
    │   ├── registry.get("action_response")        │
    │   │   → ActionResponse 实例（持有 LLM）       │
    │   │                                           │
    │   ├── action.run(state, mode="static", text=...)│
    │   │   ├── mode == "static"                    │
    │   │   ├── Template(text).render(              │
    │   │   │     slots={"order_number": "20240501001",│
    │   │   │            "order_status": "已发货",    │
    │   │   │            "order_summary": "预计5月8日送达。"},│
    │   │   │     context={}                        │
    │   │   │   )                                   │
    │   │   │   → "订单20240501001当前状态是：已发货。│
    │   │   │      预计5月8日送达。"                   │
    │   │   └── return ActionResult(                │
    │   │         messages=[BotMessage(text="...")]  │
    │   │       )                                   │
    │   └── 返回 ActionResult                       │
    └─────────────────────────────────────────────┘

    → run_task 回写:
        result.messages.append(BotMessage("订单20240501001当前状态是：已发货。预计5月8日送达。"))
    → != "action_listen" → 继续 while

第3轮 advance_flows:
    _select_next_step → end → EndFlowStep
    → end_current_flow() → system_completed
    → current_context = None → FlowPause("action_listen")

    ┌─────────────────────────────────────────────┐
    │ ActionRunner.run("action_listen")            │
    │   → ActionListen.run() → ActionResult() 空   │
    └─────────────────────────────────────────────┘

    → == "action_listen" → break → 返回 TaskRunResult
```

---

## 八、设计总结

| 设计点 | 说明 |
|--------|------|
| **注册表模式** | `name → Action 实例` 映射，解耦 YAML 中的 action 名和 Python 实现 |
| **ActionResult 协议** | Action 不直接修改 state，只返回数据。单一回写入口在 `run_task` |
| **无中间件** | 没有 before/after hook、没有拦截器、没有优先级。简单直接 |
| **自动发现** | `custom/` 目录下的 Action 通过 `importlib` + `inspect` 自动扫描注册 |
| **LLM 注入** | `ActionResponse` 在 `build_action_runner` 时注入 LLM 实例，而非全局依赖 |
| **HTTP 单例** | 模块级 `AsyncClient` 实例，所有 Action 共享连接池 |
| **优雅降级** | `fetch_*` 函数异常返回 `None`，Action 层返回降级 slot 值 |
| **三种响应模式** | static（模板）、rephrase（LLM 润色）、generate（LLM 生成），覆盖不同复杂度需求 |
| **空哨兵** | `ActionListen` 是纯哨兵，不做事，只作为 while 循环的退出条件 |

## 九、扩展指南

要新增一个自定义 Action（例如"查询优惠券"）：

1. 在 `custom/` 下新建 `lookup_coupon.py`
2. 继承 `Action`，设置 `name = "action_lookup_coupon"`
3. 实现 `async def run(self, state, **kwargs) -> ActionResult`
4. 从 `state.get_slot(...)` 读取输入
5. 调外部 API 或做业务逻辑
6. 返回 `ActionResult(slot_updates={...})` 或 `ActionResult(messages=[...])`
7. 在 YAML 中以 `action: action_lookup_coupon` 引用

无需修改任何注册代码——`register_custom_actions` 会自动发现它。