# CollectSlotStep 中的 validation 详解

## 概述

`validation` 是 `CollectSlotStep` 中的一个可选字段，用于验证用户输入的槽位数据。它的配置来源于外部 YAML 文件。

---

## 一、validation 的数据来源

### 1.1 YAML 配置示例

```yaml
# user_flows.yml
flows:
  order_status_query:
    steps:
      - id: ask_order_number
        type: collect
        slot_name: order_number
        response:
          text: "请告诉我你的订单号。"
        validation:                        # ← YAML 中配置
          condition: "len(slots.get('order_number', '')) >= 5"
          failure_response:
            text: "订单号格式不正确，请重新输入。"
            mode: "static"
        next: lookup_order
```

### 1.2 数据流转过程

```
                    validation 数据流转
                    
    YAML 文件
    ┌─────────────────────────────────────────────────────────────┐
    │ validation:                                                 │
    │   condition: "len(slots.get('order_number', '')) >= 5"      │
    │   failure_response:                                         │
    │     text: "订单号格式不正确，请重新输入。"                    │
    │     mode: "static"                                          │
    └─────────────────────────────────────────────────────────────┘
                    │
                    │ loader.py 解析 YAML
                    ▼
    ┌─────────────────────────────────────────────────────────────┐
    │ data = {                                                    │
    │   "validation": {                                           │
    │     "condition": "len(slots.get('order_number', '')) >= 5", │
    │     "failure_response": {                                   │
    │       "text": "订单号格式不正确...",                        │
    │       "mode": "static"                                      │
    │     }                                                       │
    │   }                                                         │
    │ }                                                           │
    └──────────────���──────────────────────────────────────────────┘
                    │
                    │ CollectSlotStep.from_json(data)
                    ▼
    ┌─────────────────────────────────────────────────────────────┐
    │ SlotValidation(                                             │
    │   condition="len(slots.get('order_number', '')) >= 5",      │
    │   failure_response=ResponseDefinition(                      │
    │     text="订单号格式不正确...",                             │
    │     mode="static"                                           │
    │   )                                                         │
    │ )                                                           │
    └─────────────────────────────────────────────────────────────┘
```

---

## 二、类定义结构

### 2.1 SlotValidation 类

```python
@dataclass(slots=True)
class SlotValidation:
    condition: str | None = None              # 验证条件表达式
    failure_response: ResponseDefinition | None = None  # 验证失败时的回复
```

### 2.2 ResponseDefinition 类

```python
@dataclass(slots=True)
class ResponseDefinition:
    mode: str = "static"        # 响应模式：static 或 rephrase
    text: str | None = None     # 响应文本
    prompt: str | None = None   # LLM 提示词（rephrase 模式）
```

### 2.3 CollectSlotStep 类

```python
@dataclass(slots=True)
class CollectSlotStep(FlowStep):
    type: FlowStepType = FlowStepType.COLLECT
    slot_name: str = ""                      # 要收集的槽位名称
    response: ResponseDefinition             # 收集时的回复
    validation: Optional[SlotValidation] = None  # ← 槽位验证规则（可选）
```

---

## 三、from_json 解析代码

### 3.1 解析逻辑

```python
@classmethod
def from_json(cls, data: Dict[str, Any]) -> "CollectSlotStep":
    raw_rule = data.get("validation")  # ← 从 YAML 解析的数据中获取
    
    validation = (
        SlotValidation(
            condition=(
                None if raw_rule.get("condition") is None
                else str(raw_rule["condition"])  # ← 解析 condition
            ),
            failure_response=(
                ResponseDefinition.from_json(raw_rule["failure_response"])
                # ↑ 解析 failure_response
                if isinstance(raw_rule.get("failure_response"), dict)
                else None
            ),
        )
        if raw_rule is not None else None  # ← 如果 YAML 没配置，则为 None
    )
    
    return cls(
        slot_name=str(data["slot_name"]),
        response=response,
        validation=validation,  # ← 传入解析后的 validation
        **load_base_step_fields(data),
    )
```

### 3.2 解析流程图

```
                    validation 解析流程
                    
    data.get("validation")
        │
        ├── raw_rule is None
        │       │
        │       ▼
        │   validation = None  (不验证)
        │
        └── raw_rule is not None
                │
                ├─ 解析 condition
                │   raw_rule.get("condition")
                │       │
                │       ├── None → condition = None
                │       └── 有值 → condition = str(...)
                │
                ├─ 解析 failure_response
                │   raw_rule.get("failure_response")
                │       │
                │       ├── 不是 dict → failure_response = None
                │       └── 是 dict → ResponseDefinition.from_json(...)
                │
                ▼
            validation = SlotValidation(...)
```

---

## 四、validation 的执行流程

### 4.1 执行时机

```
                    validation 执行时机
                    
    用户输入
        │
        ▼
    CollectSlotStep 收集槽位
        │
        ├─ 存入 slots
        │   state.set_slot("order_number", "用户输入值")
        │
        ├─ 检查 validation 是否存在
        │       │
        │       ├── 无 validation → 直接通过，继续下一步
        │       │
        │       └── 有 validation → 执行验证
        │
        ├─ 执行验证
        │   评估 condition 表达式
        │       │
        │       ├── True → 验证通过，继续下一步
        │       │
        │       └── False → 验证失败
        │               │
        │               ▼
        │           返回 failure_response
        │           要求用户重新输入
        │
        ▼
    继续流程或等待用户重新输入
```

### 4.2 执行示例

```
                    validation 执行示例
                    
    YAML 配置:
    validation:
      condition: "len(slots.get('order_number', '')) >= 5"
      failure_response:
        text: "订单号格式不正确，请重新输入。"
    
    ────────��────────────────────────────────────────────────────
    
    用户输入: "12" (只有2位)
        │
        ▼
    CollectSlotStep 执行
        │
        ├─ 存入槽位
        │   slots["order_number"] = "12"
        │
        ├─ 检查 validation
        │   存在 validation，执行验证
        │
        ├─ 评估 condition
        │   len(slots.get('order_number', '')) >= 5
        │   len("12") >= 5
        │   2 >= 5 → False
        │
        ├─ 验证失败
        │   清空槽位: slots["order_number"] = None
        │
        └─ 返回 failure_response
            BotMessage(text="订单号格式不正确，请重新输入。")
            
    ─────────────────────────────────────────────────────────────
    
    用户重新输入: "12345" (5位)
        │
        ▼
    CollectSlotStep 再次执行
        │
        ├─ 存入槽位
        │   slots["order_number"] = "12345"
        │
        ├─ 评估 condition
        │   len("12345") >= 5 → True
        │
        ├─ 验证通过
        │
        └─ 继续下一步
```

---

## 五、YAML 配置的两种情况

### 5.1 有 validation（验证规则）

```yaml
- id: ask_order_number
  type: collect
  slot_name: order_number
  response:
    text: "请提供订单号。"
  validation:
    condition: "len(slots['order_number']) >= 5"
    failure_response:
      text: "订单号至少5位，请重新输入。"
  next: lookup_order
```

解析结果：
```python
CollectSlotStep(
    slot_name="order_number",
    response=ResponseDefinition(text="请提供订单号。"),
    validation=SlotValidation(
        condition="len(slots['order_number']) >= 5",
        failure_response=ResponseDefinition(text="订单号至少5位...")
    )
)
```

执行流程：
```
┌─────────────────────────────────────────────────────────────────┐
│ 用户输入 → 存入槽位 → 验证 condition →                          │
│   ├─ True → 继续下一步                                           │
│   └─ False → 返回 failure_response，要求重新输入                  │
└──────────────────────────────────────────��──────────────────────┘
```

### 5.2 无 validation（不验证）

```yaml
- id: ask_order_number
  type: collect
  slot_name: order_number
  response:
    text: "请提供订单号。"
  next: lookup_order
```

解析结果：
```python
CollectSlotStep(
    slot_name="order_number",
    response=ResponseDefinition(text="请提供订单号。"),
    validation=None  # ← 没有配置，直接接受用户输入
)
```

执行流程：
```
┌─────────────────────────────────────────────────────────────────┐
│ 用户输入 → 存入槽位 → 无验证 → 直接继续下一步                      │
└─────────────────────────────────────────────────────────────────┘
```

---

## 六、validation 可用的表达式

### 6.1 表达式求值环境

```python
# executor.py 中的评估逻辑
def _evaluate_condition(expression: str, state: DialogueState, flow: Flow, step: FlowStep) -> bool:
    document = {
        "slots": state.visible_slots(),       # 当前槽位数据
        "context": dict(state.current_context_data()),  # 当前上下文
        "flow_id": flow.id,                   # 当前流程ID
        "step_id": step.id,                   # 当前步骤ID
    }
    return bool(eval(expression, {"__builtins__": {}}, document))
```

### 6.2 常用表达式示例

```yaml
validation:
  condition: "..."

# ─────────────────────────────────────────────────────────────────

# 示例1：检查长度
condition: "len(slots.get('order_number', '')) >= 5"
# 说明：订单号至少5位

# ─────────────────────────────────────────────────────────────────

# 示例2：检查是否为数字
condition: "slots.get('phone', '').isdigit()"
# 说明：手机号必须是纯数字

# ─────────────────────────────────────────────────────────────────

# 示例3：检查邮箱格式
condition: "'@' in slots.get('email', '')"
# 说明：邮箱必须包含 @ 符号

# ─────────────────────────────────────���───────────────────────────

# 示例4：检查年龄范围
condition: "int(slots.get('age', 0)) >= 18"
# 说明：年龄必须大于等于18

# ─────────────────────────────────────────────────────────────────

# 示例5：检查非空
condition: "slots.get('name') is not None and slots.get('name') != ''"
# 说明：姓名不能为空

# ─────────────────────────────────────────────────────────────────

# 示例6：检查枚举值
condition: "slots.get('reason') in ['quality', 'damage', 'wrong_item']"
# 说明：退货原因必须是预定义值之一

# ─────────────────────────────────────────────────────────────────

# 示例7：组合条件
condition: "len(slots.get('password', '')) >= 8 and 'A' in slots.get('password', '')"
# 说明：密码至少8位且包含大写字母
```

---

## 七、condition 表达式求值原理

### 7.1 eval 函数使用

```python
eval(expression, {"__builtins__": {}}, document)
#       │              │                │
#       │              │                │
#       │              │                ▼
#       │              │         求值上下文（document）
#       │              │         - slots: {...}
#       │              │         - context: {...}
#       │              │         - flow_id: "..."
#       │              │         - step_id: "..."
#       │              │
#       │              ▼
#       │         禁用内置函数
#       │         安全限制，防止恶意代码
#       │
#       ▼
    条件表达式字符串
```

### 7.2 安全机制

```python
{"__builtins__": {}}
# 禁用所有 Python 内置函数
# 只允许访问 document 中定义的变量
# 防止执行危险操作（如 import、exec 等）
```

---

## 八、failure_response 的两种模式

### 8.1 static 模式（静态文本）

```yaml
validation:
  condition: "len(slots['order_number']) >= 5"
  failure_response:
    mode: "static"
    text: "订单号至少5位，请重新输入。"
```

执行：
```python
# 直接返回固定文本
BotMessage(text="订单号至少5位，请重新输入。")
```

### 8.2 rephrase 模式（LLM 重写）

```yaml
validation:
  condition: "len(slots['feedback']) >= 10"
  failure_response:
    mode: "rephrase"
    text: "反馈内容太短了，请详细描述您的问题。"
    prompt: "请用更友好的语气告诉用户反馈内容太短"
```

执行：
```python
# 使用 LLM 重写文本
# 根据 prompt 生成更自然的回复
BotMessage(text="您的反馈内容有点简短，能详细说说遇到的问题吗？")
```

---

## 九、完整配置示例

### 9.1 订单号验证

```yaml
- id: ask_order_number
  type: collect
  slot_name: order_number
  response:
    text: "请提供您的订单号。"
  validation:
    condition: "len(slots.get('order_number', '')) >= 8 and slots.get('order_number', '').startswith('ORD')"
    failure_response:
      text: "订单号格式不正确，应为8位且以ORD开头。"
  next: verify_order
```

### 9.2 手机号验证

```yaml
- id: ask_phone
  type: collect
  slot_name: phone
  response:
    text: "请提供您的手机号。"
  validation:
    condition: "len(slots.get('phone', '')) == 11 and slots.get('phone', '').startswith('1')"
    failure_response:
      text: "手机号应为11位数字且以1开头。"
  next: verify_phone
```

### 9.3 退货原因验证

```yaml
- id: ask_reason
  type: collect
  slot_name: reason
  response:
    text: "请选择退货原因。"
  validation:
    condition: "slots.get('reason') in ['质量问题', '商品损坏', '发错商品', '其他']"
    failure_response:
      mode: "rephrase"
      text: "请从给定选项中选择退货原因。"
      prompt: "用友好的语气引导用户选择正确的退货原因选项"
  next: submit_refund
```

---

## 十、设计总结

### 10.1 validation 的作用

| 作用 | 说明 |
|------|------|
| **数据质量** | 确保用户输入符合预期格式 |
| **用户体验** | 提供明确的错误提示 |
| **流程控制** | 阻止无效数据进入后续流程 |
| **灵活配置** | 通过 YAML 配置，无需修改代码 |

### 10.2 validation 配置要素

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `condition` | str | ❌ | 验证条件表达式 |
| `failure_response` | dict | ❌ | 验证失败时的回复 |
| `failure_response.mode` | str | ❌ | 响应模式（static/rephrase） |
| `failure_response.text` | str | ❌ | 响应文本 |
| `failure_response.prompt` | str | ❌ | LLM 提示词（rephrase 模式） |

### 10.3 执行流程总结

```
┌─────────────────────────────────────────────────────────────────────────┐
│                          validation 执行总结                            │
│                                                                         │
│   用户输入 → CollectSlotStep → 存入 slots → 检查 validation            │
│                                                                         │
│   ┌───────────────────────────────────────────────────────────────┐    │
│   │ 无 validation                                                 │    │
│   │   → 直接继续下一步                                             │    │
│   └───────────────────────────────────────────────────────────────┘    │
│                                                                         │
│   ┌───────────────────────────────────────────────────────────────┐    │
│   │ 有 validation                                                  │    │
│   │   → 评估 condition                                             │    │
│   │       ├─ True → 验证通过 → 继续下一步                          │    │
│   │       └─ False → 验证失败                                      │    │
│   │           → 清空 slots                                         │    │
│   │           → 返回 failure_response                              │    │
│   │           → 等待用户重新输入                                    │    │
│   └───────────────────────────────────────────────────────────────┘    │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 附录：常见问题

### Q1: validation 是否必填？

**答**: 不是必填。如果不配置 `validation`，则 `CollectSlotStep` 会直接接受用户输入，不进行验证。

### Q2: condition 表达式中可以使用哪些变量？

**答**: 可以使用以下变量：
- `slots`: 当前所有槽位数据
- `context`: 当前执行上下文数据
- `flow_id`: 当前流程ID
- `step_id`: 当前步骤ID

### Q3: 验证失败后槽位会发生什么？

**答**: 验证失败后，系统会：
1. 清空该槽位的值（设置为 `None`）
2. 返回 `failure_response` 给用户
3. 等待用户重新输入

### Q4: failure_response 可以使用模板吗？

**答**: 可以在 `text` 中使用 Jinja2 模板，引用 `slots` 中的数据：
```yaml
failure_response:
  text: "您输入的订单号 {{ slots.order_number }} 格式不正确。"
```

### Q5: 如何实现复杂的验证逻辑？

**答**: 可以在 `condition` 中使用 Python 表达式语法：
```yaml
condition: "len(slots.get('password', '')) >= 8 and any(c.isupper() for c in slots.get('password', ''))"
```

但由于安全限制（禁用 `__builtins__`），不能使用 `any`、`all` 等内置函数。建议使用简单表达式或拆分为多个验证步骤。