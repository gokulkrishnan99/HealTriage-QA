"""Versioned prompt loader for HealTriage-QA."""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, Field

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", flags=re.DOTALL)
_VAR_TOKEN_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def _safe_substitute(template: str, variables: dict[str, str]) -> str:
    return _VAR_TOKEN_RE.sub(
        lambda m: variables[m.group(1)] if m.group(1) in variables else m.group(0),
        template,
    )


class PromptTemplate(BaseModel):
    """Parsed versioned prompt template with separate system and user sections."""

    version: str = Field(..., min_length=1)
    agent: str = Field(..., min_length=1)
    system_template: str = Field(..., min_length=1)
    user_template: str = Field(..., min_length=1)

    def render(self, **variables: str) -> tuple[str, str]:
        """Render system and user prompt strings safely without touching JSON braces."""
        return (
            _safe_substitute(self.system_template, variables),
            _safe_substitute(self.user_template, variables),
        )


def load_prompt(prompts_dir: Path, version: str) -> PromptTemplate:
    """Load a versioned Markdown prompt template from ``prompts/<version>.md``."""
    prompt_file = Path(prompts_dir) / f"{version}.md"
    if not prompt_file.is_file():
        raise FileNotFoundError(f"Prompt file not found: {prompt_file}")

    raw = prompt_file.read_text(encoding="utf-8")
    match = _FRONTMATTER_RE.match(raw)
    if not match:
        raise ValueError(f"Prompt file {prompt_file} missing YAML frontmatter block")

    meta_block, body = match.groups()
    meta: dict[str, str] = {}
    for line in meta_block.splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()

    if "SYSTEM:" not in body or "USER:" not in body:
        raise ValueError(f"Prompt file {prompt_file} must define SYSTEM: and USER: sections")

    _, after_sys = body.split("SYSTEM:", 1)
    sys_part, user_part = after_sys.split("USER:", 1)
    return PromptTemplate(
        version=meta.get("version", version),
        agent=meta.get("agent", "unknown"),
        system_template=sys_part.strip(),
        user_template=user_part.strip(),
    )
