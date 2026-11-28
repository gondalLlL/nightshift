"""Configuration loaded from environment variables (see .env.example).

Every setting has a safe default: sandbox mode, mock brain, dry-run forced
for real GitHub writes, kill switch armed. Nothing here reads files or
secrets from anywhere except the process environment.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass
class Config:
    mode: str = "sandbox"                    # sandbox | github
    brain: str = "mock"                      # mock | llm
    fixture_path: str = "fixtures/demo_repo.json"
    runs_dir: str = "runs"
    # GitHub mode
    github_token: str = ""
    github_repo: str = ""
    github_write_enabled: bool = False
    dry_run: bool = False
    # Safety kernel
    kill_switch_env: bool = False
    stop_file: str = "./STOP"
    max_actions_per_run: int = 25
    max_prs_per_run: int = 50
    # LLM mode
    llm_api_base: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout: int = 20
    # Deterministic clock for demos/tests
    now_override: str = ""
    # Demo pacing (seconds of pause between PRs, for recordings)
    pace_seconds: float = 0.0
    default_reviewer: str = "repo-maintainers"
    stale_days: int = 14

    def now(self) -> datetime:
        if self.now_override:
            try:
                return datetime.fromisoformat(self.now_override.replace("Z", "+00:00"))
            except ValueError:
                pass
        return datetime.now(timezone.utc)

    @property
    def effective_dry_run(self) -> bool:
        """Real GitHub writes are dry-run unless explicitly enabled twice."""
        if self.mode == "github":
            return not (self.github_write_enabled and not self.dry_run)
        return self.dry_run


def load_config() -> Config:
    cfg = Config()
    cfg.mode = os.environ.get("AGENT_MODE", cfg.mode).strip().lower()
    cfg.brain = os.environ.get("AGENT_BRAIN", cfg.brain).strip().lower()
    cfg.fixture_path = os.environ.get("AGENT_FIXTURE", cfg.fixture_path)
    cfg.github_token = os.environ.get("GITHUB_TOKEN", "")
    cfg.github_repo = os.environ.get("GITHUB_REPO", "")
    cfg.github_write_enabled = _bool("GITHUB_WRITE_ENABLED", False)
    cfg.dry_run = _bool("DRY_RUN", False)
    cfg.kill_switch_env = _bool("AGENT_KILL_SWITCH", False)
    cfg.stop_file = os.environ.get("AGENT_STOP_FILE", cfg.stop_file)
    cfg.max_actions_per_run = max(0, _int("MAX_ACTIONS_PER_RUN", 25))
    cfg.max_prs_per_run = max(1, _int("MAX_PRS_PER_RUN", 50))
    cfg.llm_api_base = os.environ.get("LLM_API_BASE", "")
    cfg.llm_api_key = os.environ.get("LLM_API_KEY", "")
    cfg.llm_model = os.environ.get("LLM_MODEL", "")
    cfg.llm_timeout = _int("LLM_TIMEOUT_SECONDS", 20)
    cfg.now_override = os.environ.get("AGENT_NOW", "")
    cfg.default_reviewer = os.environ.get("DEFAULT_REVIEWER", cfg.default_reviewer)
    cfg.stale_days = max(1, _int("STALE_DAYS", 14))
    try:
        cfg.pace_seconds = float(os.environ.get("AGENT_PACE_SECONDS", "0") or 0)
    except ValueError:
        cfg.pace_seconds = 0.0
    return cfg
