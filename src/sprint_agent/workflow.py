"""Versioned status semantics: explicit board settings or legacy sample aliases."""
from dataclasses import dataclass


@dataclass(frozen=True)
class WorkflowPolicy:
    mode: str
    version: int = 1

    def __post_init__(self):
        if self.mode not in {"explicit", "legacy_aliases"} or type(self.version) is not int or self.version != 1:
            raise ValueError("Unsupported workflow policy")

    @property
    def aliases(self):
        return self.mode == "legacy_aliases"

    def key(self, status):
        from .data_processor import status_key
        return status_key(status, normalize_aliases=self.aliases)

    def keys(self, statuses):
        return {self.key(s) for s in statuses if isinstance(s, str) and s.strip()}

    def matches(self, status, statuses):
        return self.key(status) in self.keys(statuses)

    def as_dict(self):
        return {"version": self.version, "mode": self.mode}


def policy_for(team):
    board_type = team.get("board_type", "scrum")
    configured = team.get("workflow_policy")
    if configured is None:
        # Presence of actual board statuses signals explicit mappings. Legacy
        # canonical Scrum exports without those mappings retain old behavior.
        mode = "explicit" if board_type == "kanban" or team.get("board_statuses") else "legacy_aliases"
        return WorkflowPolicy(mode)
    if not isinstance(configured, dict):
        raise ValueError("workflow_policy must be an object")
    policy = WorkflowPolicy(configured.get("mode"), configured.get("version"))
    if board_type == "kanban" and policy.aliases:
        raise ValueError("Kanban workflow policy must be explicit")
    return policy


def history_aliases(history, selected=None):
    """An archived policy cannot silently change when replayed in another view."""
    policy = history.workflow_policy
    if policy is not None and selected is not None and selected != policy.aliases:
        raise ValueError("Historical workflow policy disagrees with the selected configuration")
    return policy.aliases if policy is not None else True if selected is None else selected
