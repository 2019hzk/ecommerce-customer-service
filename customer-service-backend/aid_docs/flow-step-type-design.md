# 流程步骤类型设计分析

## 两种流程的职责本质不同

| | 用户流程 (TaskContext) | 系统流程 (SystemContext) |
|---|---|---|
| **职责** | 定义"做什么" | 定义"怎么说" |
| **关注点** | 业务逻辑 | 交互体验 |
| **步骤类型** | `start`, `action`, `collect`, `set_slots`, `end` | `start`, `action`, `end` |

## 为什么系统流程不需要 `collect`？

**`collect` 的本质**：声明"我需要一个槽位值，请帮我收集"。

这个职责属于**业务流程**，因为：
- 只有业务流程知道需要收集什么（订单号？退款原因？）
- 只有业务流程知道验证规则是什么

**系统流程的职责**：统一的交互模板，如：
- "好的，我们先处理{{ context.started_flow_name }}" — 任务开始提示
- "请输入{{ slot_name }}" — 收集提示（由 `system_collect_information` 处理）
- "好的，{{ canceled_flow_name }}已取消" — 取消确认

## 具体例子

用户流程定义"收集订单号"：

```yaml
# user_flows.yml
- id: ask_order_number
  type: collect
  slot_name: order_number
  response:
    text: "请告诉我你的订单号。"
```

系统流程只负责"渲染提示语并等待"：

```yaml
# system_flows.yml - system_collect_information
- id: ask
  type: action
  action: action_response
  args: context.response  # 使用用户流程定义的 response
  next: listen

- id: listen
  type: action
  action: action_listen
```

## 设计优势

1. **复用性**：`system_collect_information` 可以服务所有用户流程的收集需求，不需要为每个槽位单独定义系统流程

2. **一致性**：所有收集交互走同一个系统流程，保证用户体验一致

3. **关注点分离**：
   - 用户流程：定义业务需要什么数据
   - 系统流程：定义如何与用户交互

4. **扩展性**：如果需要改变收集交互方式（如加入多轮澄清），只需修改 `system_collect_information` 一个地方

## 总结

系统流程只保留 `start`、`action`、`end` 是合理的，因为它是**交互模板层**，不需要知道业务细节。`collect` 这种声明"需要什么业务数据"的步骤，放在用户流程中更合适。

---

## 用户流程中的 `action_response` 是什么？

用户流程中存在 `type: action` 且 `action: action_response` 的步骤，这看起来和系统流程一样，但职责不同。

### 对比分析

| 场景 | 系统流程中的 `action_response` | 用户流程中的 `action_response` |
|---|---|---|
| **目的** | 交互模板（"怎么说"） | 业务结果展示（"展示什么"） |
| **内容** | 通用提示语 | 具体的业务数据 |
| **例子** | "请输入订单号" | "订单12345当前状态是：已发货" |

### 具体例子

```yaml
# user_flows.yml - order_status_query 流程
- id: show_order_status
  type: action
  action: action_response
  args:
    text: "订单{{ slots.order_number }}当前状态是：{{ slots.order_status }}。{{ slots.order_summary }}"
  next: end
```

这个 `action_response` 不是"询问"，而是**展示查询结果**。它发生在：
1. `action_lookup_order_status` 查询外部API，获取订单状态
2. 将结果存入 `slots.order_status` 和 `slots.order_summary`
3. `action_response` 展示格式化后的结果给用户

### 为什么不用 `collect` 类型？

因为 `collect` 是**等待用户输入**，而这里是**向用户输出**。

### 业务流程的数据流向

```
业务流程：收集数据 → 处理数据 → 展示结果
           ↑           ↑          ↑
        collect    action_xxx   action_response
```

### 步骤类型对比表

| 步骤类型 | 方向 | 目的 | 例子 |
|---|---|---|---|
| `collect` | 输入 | 从用户收集数据 | "请输入订单号" |
| `action_xxx` | 处理 | 调用外部服务 | `action_lookup_order_status` |
| `action_response` | 输出 | 展示业务结果 | "订单12345状态是已发货" |

### 总结

用户流程中的 `action_response` 是**业务结果展示层**，而系统流程中的 `action_response` 是**交互模板层**。虽然同名，但职责不同：

- 系统流程：定义**如何说**（语气、模板）
- 用户流程：定义**说什么**（具体业务数据）