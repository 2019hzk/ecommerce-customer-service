from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class KnowledgeIntent:
    """
    知识与意图的声明式注册表
    三个设计目的：
    1。 LLM分类的"词表" 告诉LLM:只能从以下意图类型中选择，本质是一个受控分类标签集 约束LLM输出在预定义范围内。避免自由发挥

    2. 路由元数据
    2.1 每个 KnowledgeIntent 不光有标签，还携带处理策略 - provider_ids — 该意图查询哪些知识源（FAQ 数据库、RAG 检索）
    2.2 requires_object — 是否需要聚焦某个业务对象（比如查"商品信息"需要用户先选定一个商品）
    引擎根据匹配到的 intent 决定走哪个 provider、是否需要先引导用户聚焦对象。

    3. 校验白名单
    TurnPlanValidator._validate_knowledge 把 intent id 作为 key 建 map，校验 LLM 返回的意图是否在注册表中——防止模型幻觉出一个不存在的意图导致下游出错。

    一句话总结：它相当于一个知识问答能力的目录清单，把"系统能回答什么类型的问题"从各处散落的字符串变成了一个集中维护的数据结构，LLM 分类、校验、执行三个环节都以此为准



    """
    id: str
    description: str
    provider_ids: list[str] = field(default_factory=list)
    requires_object: str | None = None


KNOWLEDGE_INTENTS: list[KnowledgeIntent] = [
    KnowledgeIntent(
        id="product_info",
        description="商品信息咨询",
        provider_ids=["faq.default", "rag.default"],
        requires_object="product",
    ),
    KnowledgeIntent(
        id="order_info",
        description="订单信息咨询",
        provider_ids=["faq.default", "rag.default"],
        requires_object="order",
    ),
    KnowledgeIntent(
        id="refund_policy",
        description="退款政策咨询",
        provider_ids=["faq.default", "rag.default"],
    ),
    KnowledgeIntent(
        id="return_policy",
        description="退货政策咨询",
        provider_ids=["faq.default", "rag.default"],
    ),
    KnowledgeIntent(
        id="shipping_policy",
        description="配送政策咨询",
        provider_ids=["faq.default", "rag.default"],
    ),
    KnowledgeIntent(
        id="platform_rule",
        description="平台规则咨询",
        provider_ids=["rag.default"],
    ),
    KnowledgeIntent(
        id="general_ecommerce_info",
        description="电商通用信息咨询",
        provider_ids=["faq.default", "rag.default"],
    ),
]
