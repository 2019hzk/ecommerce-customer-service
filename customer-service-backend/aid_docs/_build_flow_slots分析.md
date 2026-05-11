# _build_flow_slots 分析

`_build_flow_slots` 的目的是**为 LLM prompt 构建当前任务已填了哪些槽位的信息**，让 LLM 知道"还缺什么、已经有什么"。

## 两个数据来源

这个方法合并两个来源的数据：

| 来源 | 变量 | 含义 | 举例 |
|------|------|------|------|
| `current_flow.slots` | 流程的槽位**定义** | 该流程中所有 `CollectSlotStep` 声明的槽位 | `[FlowSlot("order_number")]` |
| `task.slots` | 任务的槽位**数据** | 运行时已收集的全部槽位值 | `{"order_number": "E2024001", "order_status": "已发货"}` |

注意：`Flow.slots` 是 loader 的 `_collect_flow_slots` 生成的，它只扫描 `CollectSlotStep`，不包含其他方式写入的槽位。

## 逻辑分三步

### 第一步：从流程定义取槽位定义

```python
slot_defs = list(current_flow.slots)
```

以 `order_status_query` 为例，该流程只有一个 CollectSlotStep `ask_order_number`，所以：

```python
slot_defs = [FlowSlot(name="order_number", type="text", description="用户的订单号")]
```

### 第二步：从任务运行时数据取已填值

```python
task_slots = dict(getattr(task, "slots", {}) or {})
# {"order_number": "E2024001", "order_status": "已发货", "order_summary": "您的订单预计3天内送达"}
```

`task.slots` 里除了用户收集的 `order_number`，还有 Action 执行后回写的衍生数据。比如 `action_lookup_order_status` 调后端接口后写入了 `order_status` 和 `order_summary`：

```python
# lookup_order_status.py
return ActionResult(slot_updates={
    "order_status": payload.get("status_desc") or "未知",
    "order_summary": _build_order_summary(payload),
})
```

这两个槽位没有对应的 `CollectSlotStep`，所以不在 `current_flow.slots` 中。

### 第三步：额外循环——补入有值但流程未声明的槽位

```python
for slot_name, slot_value in task_slots.items():
    if slot_value in (None, ""):
        continue
    slot_def = flows.slot_by_name(slot_name)  # 去全局 FlowsList.slots 查定义
    slot_defs.append(slot_def)
```

遍历 `task.slots` 中所有有值的槽位，去全局仓库找到定义后补入：

| 槽位 | 在 `Flow.slots` 中？ | 在 `task.slots` 中？ | 额外循环处理 |
|------|---------------------|---------------------|-------------|
| `order_number` | ✅ CollectSlotStep | `"E2024001"` | 已有，后续去重跳过 |
| `order_status` | ❌ 来自 Action 回写 | `"已发货"` | **从全局仓库补定义** |
| `order_summary` | ❌ 来自 Action 回写 | `"您的订单..."` | **从全局仓库补定义** |

### 第四步：去重后组装输出

```python
[
    {"name": "order_number", "value": "E2024001", ...},         # Flow 定义 + Task 数据
    {"name": "order_status", "value": "已发货", ...},            # ← 额外循环补入
    {"name": "order_summary", "value": "您的订单预计3天内送达", ...}, # ← 额外循环补入
]
```

## 一句话

这个方法解决的核心问题是：**`Flow.slots` 只包含 CollectSlotStep 声明的槽位定义，但 `task.slots` 里还有 Action 执行后回写的衍生数据（如查单返回的订单状态、物流信息）。额外循环把这些"有值但流程未声明"的槽位补进来，让 LLM 看到任务的完整状态。**
