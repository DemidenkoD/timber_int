"""Deterministic REPLAY machinery (P1-16, BR-04, BR-10, AC-06, AC-17).

The replay namespace is disposable: :func:`app.replay.service.reset_replay`
deletes only ``REPLAY`` rows, re-seeds the checked-in dataset in the same
namespace and records one audit row. No function here calls a provider, the
network or the wall clock: the scenario clock comes from
``Settings.replay_now``.
"""

from app.replay.service import (
    ReplayResetResult,
    reset_replay,
    scenario_clock,
)

__all__ = ["ReplayResetResult", "reset_replay", "scenario_clock"]
