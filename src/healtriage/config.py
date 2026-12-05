"""Dependency-injection-friendly configuration and app profile loader."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from healtriage.models import AppProfile, HealMode, LLMProvider


class RepoMetadata(BaseModel):
    """Canonical GitHub repository metadata loaded from pyproject.toml."""

    github_owner: str = Field(..., min_length=1)
    repo_name: str = Field(..., min_length=1)

    @property
    def remote_url(self) -> str:
        return f"https://github.com/{self.github_owner}/{self.repo_name}.git"

    @property
    def pages_url(self) -> str:
        return f"https://{self.github_owner}.github.io/{self.repo_name}/"


def load_repo_metadata(pyproject_path: str | Path = "pyproject.toml") -> RepoMetadata:
    """Load repository owner and name from ``[tool.healtriage]`` in pyproject.toml."""
    path = Path(pyproject_path)
    if not path.exists():
        raise FileNotFoundError(f"pyproject.toml not found: {path}")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    healtriage_cfg = data.get("tool", {}).get("healtriage")
    if not isinstance(healtriage_cfg, dict):
        raise ValueError(f"Missing [tool.healtriage] section in {path}")
    return RepoMetadata.model_validate(healtriage_cfg)


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Invalid boolean environment value: {raw!r}")


class HealTriageSettings(BaseModel):
    """Runtime settings for HealTriage-QA with cost-aware local defaults."""

    llm_provider: LLMProvider = LLMProvider.MOCK
    anthropic_model: str = "claude-sonnet-4-20250514"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    storage_url: str = "sqlite:///data/healtriage.db"
    heal_confidence_threshold: float = Field(default=0.85, ge=0.0, le=1.0)
    heal_mode: HealMode = HealMode.SUGGEST_PATCH
    app_profile_path: str = "apps/saucedemo.yaml"
    vector_backend: str = "numpy"
    redact_pii: bool = True
    otel_endpoint: str | None = None
    kafka_bootstrap_servers: str | None = None
    max_cost_usd: float = Field(default=5.0, gt=0.0)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> HealTriageSettings:
        """Construct settings from an environment mapping without mutating globals."""
        source = os.environ if env is None else env
        defaults = cls()

        provider_raw = source.get("HEALTRIAGE_LLM_PROVIDER")
        threshold_raw = source.get("HEALTRIAGE_HEAL_CONFIDENCE_THRESHOLD")
        mode_raw = source.get("HEALTRIAGE_HEAL_MODE")
        vec_raw = source.get("HEALTRIAGE_VECTOR_BACKEND")
        otel_raw = source.get("OTEL_EXPORTER_OTLP_ENDPOINT")
        kafka_raw = source.get("KAFKA_BOOTSTRAP_SERVERS")
        max_cost_raw = source.get("HEALTRIAGE_MAX_COST_USD")

        return cls(
            llm_provider=LLMProvider(provider_raw.strip().lower())
            if provider_raw
            else defaults.llm_provider,
            anthropic_model=source.get("HEALTRIAGE_ANTHROPIC_MODEL") or defaults.anthropic_model,
            ollama_base_url=source.get("OLLAMA_BASE_URL") or defaults.ollama_base_url,
            ollama_model=source.get("OLLAMA_MODEL") or defaults.ollama_model,
            storage_url=source.get("HEALTRIAGE_STORAGE_URL") or defaults.storage_url,
            heal_confidence_threshold=float(threshold_raw)
            if threshold_raw
            else defaults.heal_confidence_threshold,
            heal_mode=HealMode(mode_raw.strip().lower()) if mode_raw else defaults.heal_mode,
            app_profile_path=source.get("HEALTRIAGE_APP_PROFILE") or defaults.app_profile_path,
            vector_backend=vec_raw.strip().lower() if vec_raw else defaults.vector_backend,
            redact_pii=_parse_bool(source.get("HEALTRIAGE_REDACT_PII"), defaults.redact_pii),
            otel_endpoint=otel_raw.strip() if otel_raw and otel_raw.strip() else None,
            kafka_bootstrap_servers=(
                kafka_raw.strip() if kafka_raw and kafka_raw.strip() else None
            ),
            max_cost_usd=float(max_cost_raw) if max_cost_raw else defaults.max_cost_usd,
        )


def load_app_profile(path: str | Path) -> AppProfile:
    """Load and validate an application profile YAML file.

    Imports PyYAML lazily so core schema/config modules remain usable before
    optional dependencies are installed.
    """
    profile_path = Path(path)
    if not profile_path.exists():
        raise FileNotFoundError(f"App profile not found: {profile_path}")

    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError(
            "PyYAML is required to load app profile YAML files. Run 'poetry install' first."
        ) from exc

    raw_data: Any = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, dict):
        raise ValueError(f"App profile {profile_path} must deserialize to a mapping")

    return AppProfile.model_validate(raw_data)
