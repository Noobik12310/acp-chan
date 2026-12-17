"""ACP agent provider registry, executable resolution, and custom agent parsing."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import IS_WINDOWS


@dataclass(frozen=True)
class AgentProvider:
    id: str
    name: str
    commands: tuple[tuple[str, ...], ...]
    hint: str
    default_mascot: str = "agy"
    builtin: bool = True


BUILTIN_PROVIDERS: tuple[AgentProvider, ...] = (
    AgentProvider(
        id="agy",
        name="Antigravity (agy)",
        commands=(("agy", "acp"),),
        hint="Run `agy` (or `agy login`) in a terminal if not signed in.",
        default_mascot="agy",
    ),
    AgentProvider(
        id="claude-code",
        name="Claude Code",
        commands=(
            ("claude-agent-acp",),
            ("claude-acp",),
            ("npx", "-y", "@agentclientprotocol/claude-agent-acp"),
        ),
        hint="Install @agentclientprotocol/claude-agent-acp (requires Node.js & Claude Code login).",
        default_mascot="claude",
    ),
    AgentProvider(
        id="codex",
        name="Codex CLI",
        commands=(
            ("codex-acp",),
            ("npx", "-y", "@agentclientprotocol/codex-acp"),
        ),
        hint="Install @agentclientprotocol/codex-acp (requires Node.js & Codex login).",
        default_mascot="codex",
    ),
    AgentProvider(
        id="opencode",
        name="OpenCode",
        commands=(("opencode", "acp"),),
        hint="Install OpenCode CLI (`opencode`) and ensure it is in PATH.",
        default_mascot="cyber",
    ),
    AgentProvider(
        id="cursor",
        name="Cursor Agent",
        commands=(("cursor-agent", "acp"),),
        hint="Install Cursor CLI (`cursor-agent`) and sign in.",
        default_mascot="cyber",
    ),
    AgentProvider(
        id="deepseek",
        name="DeepSeek Harness",
        commands=(
            ("dsh", "--profile", "acp"),
            ("dsh-acp",),
            ("npx", "-y", "@deepseek-ai/dsh-acp"),
        ),
        hint="Install DeepSeek Harness (`dsh`) or `@deepseek-ai/dsh-acp`.",
        default_mascot="cyber",
    ),
)


def find_executable(binary: str) -> str | None:
    """Resolve an executable from PATH, explicit paths, or known install directories."""
    if not binary:
        return None
    found = shutil.which(binary)
    if found:
        return found

    p = Path(binary).expanduser()
    if (os.sep in binary or (os.altsep and os.altsep in binary)) and p.is_file():
        return str(p)

    if binary == "agy":
        if IS_WINDOWS:
            candidates = [
                Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe",
                Path.home() / ".local" / "bin" / "agy.exe",
            ]
            for cand in candidates:
                if cand.is_file():
                    return str(cand)
        elif Path("/usr/bin/agy").exists():
            return "/usr/bin/agy"

    if IS_WINDOWS and Path(binary).suffix == "":
        for ext in (".exe", ".cmd", ".bat"):
            w = shutil.which(binary + ext)
            if w:
                return w

    return None


def resolve_provider_command(provider: AgentProvider) -> list[str] | None:
    """Return the first resolvable command argv for the given provider, or None."""
    for candidate in provider.commands:
        if not candidate:
            continue
        exe = find_executable(candidate[0])
        if exe:
            return [exe, *candidate[1:]]
    return None


def is_provider_available(provider: AgentProvider) -> bool:
    """Return True if at least one command candidate for provider is resolvable."""
    return resolve_provider_command(provider) is not None


def _parse_custom_provider(raw: object) -> AgentProvider | None:
    if not isinstance(raw, dict):
        return None
    pid = raw.get("id")
    name = raw.get("name")
    cmd = raw.get("command")
    if not isinstance(pid, str) or not pid.strip():
        return None
    if not isinstance(name, str) or not name.strip():
        return None
    if not isinstance(cmd, list) or not cmd or not all(isinstance(part, str) and part.strip() for part in cmd):
        return None
    hint = raw.get("hint") if isinstance(raw.get("hint"), str) else ""
    mascot = raw.get("default_mascot") if isinstance(raw.get("default_mascot"), str) and raw.get("default_mascot") else "agy"
    return AgentProvider(
        id=pid.strip(),
        name=name.strip(),
        commands=(tuple(part.strip() for part in cmd),),
        hint=hint.strip() or f"Check `{cmd[0].strip()}` is installed and signed in.",
        default_mascot=mascot.strip(),
        builtin=False,
    )


def load_providers(custom_agents: list[dict] | None = None) -> list[AgentProvider]:
    """Return built-in ACP providers merged with validated custom_agents from config."""
    by_id: dict[str, AgentProvider] = {p.id: p for p in BUILTIN_PROVIDERS}
    order: list[str] = [p.id for p in BUILTIN_PROVIDERS]
    if isinstance(custom_agents, list):
        for entry in custom_agents:
            parsed = _parse_custom_provider(entry)
            if parsed is None:
                continue
            if parsed.id not in by_id:
                order.append(parsed.id)
            by_id[parsed.id] = parsed
    return [by_id[pid] for pid in order]


def get_provider(provider_id: str, custom_agents: list[dict] | None = None) -> AgentProvider:
    """Look up a provider by id, falling back to built-in `agy`."""
    providers = load_providers(custom_agents)
    for p in providers:
        if p.id == provider_id:
            return p
    return BUILTIN_PROVIDERS[0]
