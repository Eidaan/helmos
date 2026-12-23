"""Which agents wake up on a schedule. :mod:`helmos.tasks` queues one job for each, once a day."""

from __future__ import annotations

from .base import AGENTS


def scheduled_agents() -> list[str]:
    """Agents that wake on a schedule: everything that reads no outside text and answers no question."""
    return sorted(n for n, a in AGENTS.items() if not a.reads_untrusted and n != "ask")
