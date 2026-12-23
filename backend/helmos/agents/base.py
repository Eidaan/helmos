"""Shared types for agents.

An agent never touches the database directly to change anything. It reads, then returns a
:class:`Plan`: proposed commands plus flags for people. The runtime decides, per proposal,
whether it runs, waits in the Agent Inbox, or is blocked, from the agent's autonomy level,
its limits, the approval rules, and the tool-call guard.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar, Protocol

from ..kernel.config import AgentConfig
from ..kernel.context import Actor, Ctx
from .llm import LLMClient


@dataclass
class Trigger:
    type: str  # email | schedule | manual | question | event
    text: str | None = None
    ref: str | None = None
    sender: str | None = None
    subject: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class Proposal:
    command: str
    payload: dict[str, Any]
    confidence: float
    reason: str
    title: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class Flag:
    title: str
    summary: str
    confidence: float = 1.0
    evidence: dict[str, Any] = field(default_factory=dict)
    doc_type: str | None = None
    doc_id: str | None = None


@dataclass
class Plan:
    proposals: list[Proposal] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    summary: str = ""
    answer: dict[str, Any] | None = None
    planner: str = "rules"


@dataclass
class AgentCtx:
    """What an agent sees while planning."""

    ctx: Ctx  # runs as the agent actor; use it for reads only
    config: AgentConfig
    trigger: Trigger
    masked_text: str
    llm: LLMClient | None
    run_id: str
    asker: Actor  # who started the run; an answer may only hold what this person may read

    def setting(self, key: str, default: Any) -> Any:
        return self.config.settings.get(key, default)


class Agent(Protocol):
    name: ClassVar[str]
    reads_untrusted: ClassVar[bool]

    def plan(self, actx: AgentCtx) -> Plan: ...


AGENTS: dict[str, Agent] = {}


def register(agent: Agent) -> Agent:
    AGENTS[agent.name] = agent
    return agent
