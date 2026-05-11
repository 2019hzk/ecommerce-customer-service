from dataclasses import dataclass, field
from typing import Dict
from jinja2 import Template


@dataclass(slots=True)
class DialogState:
    """模拟对话系统中的状态管理器"""
    # 存储 NLU 提取到的槽位信息
    _slots: Dict[str, str] = field(default_factory=dict)

    def visible_slots(self) -> Dict[str, str]:
        """返回当前可用的槽位数据"""
        # 在真实业务中，这里可能会包含过滤已过期槽位的逻辑
        return self._slots


def main():
    # ==========================================
    # 步骤 A：模拟后端系统当前的数据状态
    # ==========================================
    # 1. 实例化 state，并注入从用户话语中抽取到的 Entities (槽位)
    state = DialogState(_slots={"product": "手机壳", "date": "昨天"})

    # 2. 模拟 context，通常是查数据库或调 API 拿到的业务上下文
    context = {
        "user_name": "张三",
        "order_status": "已发货",
        "courier": "顺丰速运"
    }

    # 3. 定义前端或配置中心下发的动态模板
    template = "你好 {{ context.user_name }}，您{{ slots.date }}咨询的【{{ slots.product }}】目前状态为：{{ context.order_status }}，将由{{ context.courier }}为您派送。"

    # ==========================================
    # 步骤 B：执行您询问的核心代码
    # ==========================================
    final_message = str(Template(template).render(slots=state.visible_slots(), context=context))

    # ==========================================
    # 步骤 C：输出结果
    # ==========================================
    print("----- 渲染结果 -----")
    print(final_message)


if __name__ == "__main__":
    main()