"""All supported agents. To support another one, write an adapter and add it here."""

from __future__ import annotations

from midturn.agents.base import Agent
from midturn.agents.claude import Claude
from midturn.agents.codex import Codex

AGENTS: dict[str, Agent] = {agent.key: agent for agent in (Claude(), Codex())}

__all__ = ["AGENTS", "Agent"]
