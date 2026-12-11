"""Agents: planners that propose typed commands, governed by one runtime."""

from . import (  # noqa: F401  (registers)
    ask,
    bank_reco,
    books_watch,
    collections,
    credit_guard,
    gst_watch,
    memory,
    order_intake,
    payables,
    payroll_prep,
    production_planner,
    project_watch,
    promotion,
    setup_agent,
    stock_agents,
)
from .base import AGENTS, Trigger
from .runtime import RunResult, run_agent

__all__ = ["AGENTS", "RunResult", "Trigger", "run_agent"]
