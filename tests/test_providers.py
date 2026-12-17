"""Tests for ACP provider registry, command resolution, and custom agent validation."""
from __future__ import annotations

from agy_chan.providers import (
    BUILTIN_PROVIDERS,
    get_provider,
    load_providers,
    resolve_provider_command,
)


def test_builtin_providers_present():
    ids = {p.id for p in BUILTIN_PROVIDERS}
    assert {"agy", "claude-code", "codex", "opencode", "cursor", "deepseek"} <= ids


def test_resolve_provider_command_prefers_first_available_and_npx_fallback(monkeypatch):
    claude = get_provider("claude-code")

    monkeypatch.setattr(
        "agy_chan.providers.find_executable",
        lambda b: "/usr/bin/npx" if b == "npx" else None,
    )
    assert resolve_provider_command(claude) == ["/usr/bin/npx", "-y", "@agentclientprotocol/claude-agent-acp"]

    monkeypatch.setattr(
        "agy_chan.providers.find_executable",
        lambda b: "/usr/local/bin/claude-agent-acp" if b == "claude-agent-acp" else "/usr/bin/npx",
    )
    assert resolve_provider_command(claude) == ["/usr/local/bin/claude-agent-acp"]


def test_load_providers_parses_custom_agents_and_ignores_invalid():
    custom = [
        {"id": "my-agent", "name": "My Agent", "command": ["my-cli", "--acp"], "default_mascot": "cyber"},
        {"id": "codex", "name": "Custom Codex", "command": ["my-codex", "acp"]},
        "not-a-dict",
        {"id": "", "name": "Empty ID", "command": ["x"]},
        {"id": "bad-cmd", "name": "Bad", "command": "string-not-list"},
        {"id": "empty-cmd", "name": "Empty", "command": []},
    ]
    providers = load_providers(custom)
    by_id = {p.id: p for p in providers}

    assert "my-agent" in by_id
    assert by_id["my-agent"].commands == (("my-cli", "--acp"),)
    assert by_id["my-agent"].default_mascot == "cyber"
    assert by_id["my-agent"].builtin is False

    # Builtin override by id
    assert by_id["codex"].name == "Custom Codex"
    assert by_id["codex"].commands == (("my-codex", "acp"),)

    # Invalid entries ignored
    assert "bad-cmd" not in by_id
    assert "empty-cmd" not in by_id
    assert get_provider("nonexistent").id == "agy"
