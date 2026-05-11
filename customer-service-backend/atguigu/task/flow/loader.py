from pathlib import Path
from typing import Any, Dict, List

import yaml

from atguigu.task.flow.steps import (
    CollectSlotStep,
    FlowStep,
    step_from_json,
)
from atguigu.task.flow.model import Flow, FlowsList, FlowSlot


class FlowLoader:
    """Load local flows from the YAML flow definition format."""

    def load_many(
            self,
            paths: List[str | Path],
    ) -> FlowsList:
        """
        加载
        :param paths:
        :return:
        """
        flows: List[Flow] = []
        slots: Dict[str, FlowSlot] = {}
        for path in paths:
            loaded = self.load(path)
            flows.extend(loaded.flows)
            duplicate_slots = set(slots).intersection(loaded.slots)
            if duplicate_slots:
                duplicates = ", ".join(sorted(duplicate_slots))
                raise ValueError(
                    f"Duplicate slot definitions found across flow files: {duplicates}."
                )
            slots.update(loaded.slots)
        return FlowsList(flows, slots=slots)

    def load(
            self,
            path: str | Path,
    ) -> FlowsList:
        """
        加载YAML文件
        :param path:
        :return:
        """
        flow_path = Path(path)
        with flow_path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}

        # 1. 获取流程
        flows_data = data.get("flows", {})

        # 2. 获取槽位对象
        slots = self._load_slots(data.get("slots", {}))

        flows = []

        # 3. 遍历所有流程（流程ID 流程数据）
        for flow_id, flow_data in flows_data.items():

            # 3.1 获取当前流程的步骤对象
            steps = [step_from_json(raw_step) for raw_step in flow_data.get("steps", [])]

            # 3.2 封装流程对象
            flows.append(
                Flow(
                    id=str(flow_id),  # 流程ID
                    name=None if flow_data.get("name") is None else str(flow_data.get("name")),  # 流程名字
                    description=str(flow_data.get("description", "")),                           # 流程描述
                    steps=steps,                                                                 # 当前流程步骤对象列表(1:n)
                    slots=self._collect_flow_slots(steps, slots),                                # 当前流程中步骤是收集步骤的槽位对象列表(1:n)
                )
            )
        return FlowsList(flows=flows, slots=slots)

    def _collect_flow_slots(
            self,
            steps: List[FlowStep],
            slots: Dict[str, FlowSlot],
    ) -> List[FlowSlot]:
        """
        收集流程槽位
        :param steps:
        :param slots:
        :return:
        """
        seen: set[str] = set()
        flow_slots: List[FlowSlot] = []

        for step in steps:
            if not isinstance(step, CollectSlotStep):
                continue
            slot_name = step.slot_name
            if slot_name in seen:
                continue
            seen.add(slot_name)

            # 获取槽位对象
            slot_definition = slots.get(slot_name)

            if slot_definition is not None:
                flow_slots.append(slot_definition)

        return flow_slots

    def _load_slots(self, raw_slots: Any) -> Dict[str, FlowSlot]:
        """
        加载槽位
        :param raw_slots:
        :return:
        """
        return {
            str(slot_name): FlowSlot(
                name=str(slot_name),
                type=str(slot_data.get("type", "any")),
                label=str(slot_data.get("label", "")),
                description=str(slot_data.get("description", "")),
            )
            for slot_name, slot_data in (raw_slots or {}).items()
        }
