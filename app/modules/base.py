"""Base contract for pluggable GameEdit feature modules."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

ModuleStatus = Literal["active", "beta", "planned"]
ModulePosition = Literal["main", "bottom"]


@dataclass(frozen=True)
class ModuleDescriptor:
    id: str
    title: str
    short_title: str
    description: str
    icon: str
    status: ModuleStatus
    badge: str = ""
    order: int = 0
    position: ModulePosition = "main"
    capabilities: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["capabilities"] = list(self.capabilities)
        return data
