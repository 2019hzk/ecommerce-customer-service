from dataclasses import dataclass, field

from atguigu.task.commands.models import Command


@dataclass(slots=True)
class TaskTurnPlan:
    commands: list[Command] = field(default_factory=list)


@dataclass(slots=True)
class KnowledgeTurnPlan:
    intent: str = ""


@dataclass(slots=True)
class ChitchatTurnPlan:
    pass


@dataclass(slots=True)
class TurnPlan:
    task: TaskTurnPlan | None = None
    knowledge: KnowledgeTurnPlan | None = None
    chitchat: ChitchatTurnPlan | None = None

    def active_tracks(self) -> list[str]:
        tracks: list[str] = []
        if self.task is not None:
            tracks.append("task")
        if self.knowledge is not None:
            tracks.append("knowledge")
        if self.chitchat is not None:
            tracks.append("chitchat")
        return tracks


@dataclass(slots=True)
class TurnPlanValidationResult:
    valid: bool
    selected_track: str | None = None
    reason: str | None = None
    clarify_target: str | None = None
    clarify_message: str | None = None


