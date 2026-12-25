from __future__ import annotations

from dataclasses import dataclass, field
from app.schemas.chat import ArtifactItem, SourceItem


@dataclass
class AgentRunContext:
    """Per-request isolated context passed to tool closures to avoid global state races."""

    conversation_id: str
    artifacts: list[ArtifactItem] = field(default_factory=list)
    sources: list[SourceItem] = field(default_factory=list)

    def add_source(self, source: SourceItem) -> None:
        key = (source.source_type, source.title, source.url or "", source.kb_name or "")
        existing_keys = {(s.source_type, s.title, s.url or "", s.kb_name or "") for s in self.sources}
        if key not in existing_keys:
            self.sources.append(source)
