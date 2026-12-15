"""PacketIR: unified typed contract across all 11 compression pipeline stages."""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from .optional_deps import OptionalDeps


@dataclass
class PacketIR:
    """Canonical intermediate representation preventing context loss between pipeline modules.

    Renders sections in strict Prefix-Caching order:
      1. [SYSTEM_RULES] + [PROJECT_STATE] (frozen prefix)
      2. [DELTA_STATE] (only when small delta buffered under TTL)
      3. [ACTIVE_SKILL]
      4. [CODE_SLICES]
      5. [COMPRESSED_LOGS]
      6. [TASK_SPEC]
      7. [MUST_KEEP_ANCHORS] (appended by IntegrityGate if anything dropped)
    """

    raw_prompt: str
    goal: str = ""
    constraints: list[str] = field(default_factory=list)
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    locked_anchors: list[str] = field(default_factory=list)
    system_rules: str = ""
    state_snapshot: str = ""
    frozen_prefix: str = ""
    delta_state: str = ""
    active_skill: str = ""
    target_slices: list[str] = field(default_factory=list)
    compressed_logs: str = ""
    route_target: str = "antigravity"
    output_contract: str = "Return minimal SEARCH/REPLACE (with FILE: path) or unified diff only."
    project_alias: str = ""
    project_stack: list[str] = field(default_factory=list)
    project_branch: str = ""
    redacted_secret_count: int = 0
    kv_cache_hit: bool = False
    semantic_cache_hit: bool = False
    wire_format: str = "standard"  # "standard" | "compact_ir"

    def render_for_llm(self, wire_format: str | None = None) -> str:
        """Render sections in deterministic Prefix-Caching order (standard or ultra-dense compact_ir)."""
        fmt = (wire_format or self.wire_format).lower().strip()
        if fmt == "compact_ir":
            return self._render_compact_ir()

        sections: list[str] = []

        if self.frozen_prefix.strip():
            sections.append(self.frozen_prefix.strip())
        else:
            if self.system_rules.strip():
                sections.append(f"[SYSTEM_RULES]\n{self.system_rules.strip()}")
            if self.state_snapshot.strip():
                sections.append(f"[PROJECT_STATE]\n{self.state_snapshot.strip()}")

        if self.delta_state.strip():
            sections.append(self.delta_state.strip())

        if self.active_skill.strip():
            skill_text = self.active_skill.strip()
            if not skill_text.startswith("[ACTIVE_SKILL]"):
                skill_text = f"[ACTIVE_SKILL]\n{skill_text}"
            sections.append(skill_text)

        non_empty_slices = [s.strip() for s in self.target_slices if s and s.strip()]
        if non_empty_slices:
            sections.append("[CODE_SLICES]\n" + "\n\n".join(non_empty_slices))

        if self.compressed_logs.strip():
            sections.append(f"[COMPRESSED_LOGS]\n{self.compressed_logs.strip()}")

        task_payload: dict[str, Any] = {
            "request_id": self.request_id,
            "goal": self.goal.strip() or self.raw_prompt.strip(),
        }
        if self.project_alias:
            task_payload["project"] = self.project_alias
        if self.project_stack:
            task_payload["stack"] = self.project_stack
        if self.project_branch:
            task_payload["branch"] = self.project_branch
        if self.constraints:
            task_payload["constraints"] = self.constraints
        if self.output_contract:
            task_payload["output_contract"] = self.output_contract

        sections.append("[TASK_SPEC]\n" + json.dumps(task_payload, ensure_ascii=False))
        return "\n\n".join(sections)

    def _render_compact_ir(self) -> str:
        """Ultra-compact machine-oriented wire format keeping Prefix-Cache stability and exact target slices."""
        sections: list[str] = []
        if self.frozen_prefix.strip():
            sections.append(self.frozen_prefix.strip())
        else:
            if self.system_rules.strip():
                sections.append(f"@R\n{self.system_rules.strip()}")
            if self.state_snapshot.strip():
                sections.append(f"@S\n{self.state_snapshot.strip()}")

        if self.delta_state.strip():
            sections.append(f"@D\n{self.delta_state.strip()}")
        if self.active_skill.strip():
            sections.append(f"@K\n{self.active_skill.strip()}")

        non_empty_slices = [s.strip() for s in self.target_slices if s and s.strip()]
        if non_empty_slices:
            sections.append("@C\n" + "\n".join(non_empty_slices))
        if self.compressed_logs.strip():
            sections.append(f"@L\n{self.compressed_logs.strip()}")

        spec: dict[str, Any] = {
            "id": self.request_id,
            "g": self.goal.strip() or self.raw_prompt.strip(),
        }
        if self.project_alias:
            spec["p"] = self.project_alias
        if self.project_stack:
            spec["st"] = self.project_stack
        if self.project_branch:
            spec["br"] = self.project_branch
        if self.constraints:
            spec["c"] = self.constraints
        if self.output_contract:
            spec["out"] = self.output_contract
        sections.append("@T " + json.dumps(spec, ensure_ascii=False, separators=(",", ":")))
        return "\n".join(sections)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def validate_with_pydantic_if_available(self) -> bool:
        """Optionally validates structure with Pydantic v2 when installed in [pro]."""
        pydantic = OptionalDeps.get_module("pydantic")
        if pydantic is None:
            return True
        adapter = pydantic.TypeAdapter(dict[str, Any])
        adapter.validate_python(self.to_dict())
        return True
