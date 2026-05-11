from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class FlowStepLink:
    """
    流程边
    """
    target: str  # 目标流程节点 id


@dataclass(slots=True)
class StaticLink(FlowStepLink):
    """
     静态链接 顺序边直接跳转
     YAML 示例：
     next: target_step_id

     解析为：
     StaticLink(target="target_step_id")
    """

    @classmethod
    def from_json(cls, data: str) -> "StaticLink":
        """
        将YAML数据封装为顺序边对象
        :param data:
        :return:
        """
        return cls(target=str(data))


@dataclass(slots=True)
class ConditionalLink(FlowStepLink):
    """
    条件连接
    YAML 示例：
    next:
      - if: "slots.get('product_id')"
        then: recommend

    解析为：
    ConditionalLink(target="recommend", condition="slots.get('product_id')")
    """
    condition: str  # 条件表达式

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "ConditionalLink":
        """
        将YAML数据转成条件边对象
        :param data:
        :return:
        """
        return cls(target=str(data["then"]), condition=str(data["if"]))


@dataclass(slots=True)
class FallbackLink(FlowStepLink):
    """
    默认连接
    YAML 示例：
    next:
      - if: "slots.get('product_id')"
        then: recommend
      - else: missing_product
    """

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "FallbackLink":
        """
        将YAML数据封装为默认连接对象
        :param data:
        :return:
        """
        return cls(target=str(data["else"]))


def link_from_json(data: str | dict[str, Any]) -> FlowStepLink:
    """
    将字典对象转成流程边
    :param data:
    :return:
    """

    # 1. 如果是顺序边连接
    if isinstance(data, str):
        return StaticLink.from_json(data)

    # 2. 如果是条件边连接
    if "if" in data:
        return ConditionalLink.from_json(data)

    # 3. 如果是默认连接
    return FallbackLink.from_json(data)
