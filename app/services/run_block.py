"""Spam run block: while a spam run is going on, hide what comes through the circle.

The same rule as `filter geo run` in the fork's repeater firmware. A run is on
while one of these is true:

- **Fast:** ``geofence_run_fast_count`` or more messages hidden by a spam rule in
  the last ``geofence_run_fast_minutes`` (reasons in :data:`FAST_REASONS`, plus
  ``replay`` on the run channels).
- **Slow:** ``geofence_run_slow_count`` or more channel messages through the circle
  on the run channels in the last ``geofence_run_slow_minutes``, hidden or not.

While it is on, a live message on a run channel that came through the circle (at
least one hop whose candidates all lie inside) is hidden as ``run_block``, unless
it mentions this radio or arrives within the reply window. A live message that came
from the radio's queue without its path (too long for the RX log) can't be judged, so
it is hidden as well, unless it was heard directly (0 hops). It counts for neither trigger.

Counted once per packet: RemoteTerm processes a packet again for every route it
arrives by, so the times are keyed by the packet hash. Only live messages count;
historical decryption neither counts nor hides. Kept in memory: after a restart
it starts at zero. No database access here.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.models import AppSettings

# Spam rules whose drops count for the fast trigger. `replay` counts only on the
# run channels (people really do repeat "Test" on #mc-radar); `one_byte`,
# `malformed` and `age` say nothing about a spam run; `run_block` itself never counts.
FAST_REASONS = frozenset({"repeated_hop", "made_up_hops", "blocked_hop", "geofence"})

# Longest window any trigger can have (the slow window's maximum), in seconds.
_KEEP_SECONDS = 120 * 60


@dataclass(frozen=True)
class RunStatus:
    enabled: bool
    active: bool
    since: int | None
    fast_now: int
    slow_now: int
    runs: int
    dropped: int


def run_settings_on(settings: AppSettings) -> bool:
    return bool(settings.geofence_run_enabled) and bool(settings.geofence_run_channels)


class RunBlock:
    def __init__(self) -> None:
        self._through: dict[str, int] = {}
        self._hits: dict[str, int] = {}
        self._since: int | None = None
        self.runs = 0
        self.dropped = 0

    def reset(self) -> None:
        self.__init__()

    def _prune(self, now: int) -> None:
        cutoff = now - _KEEP_SECONDS
        for times in (self._through, self._hits):
            for key in [k for k, t in times.items() if t < cutoff]:
                del times[key]

    def note_through(self, now: int, key: str) -> None:
        """A live message on a run channel came through the circle (once per packet)."""
        self._prune(now)
        self._through.setdefault(key, now)

    def note_hit(self, now: int, key: str) -> None:
        """A live message was hidden by a spam rule (once per packet)."""
        self._prune(now)
        self._hits.setdefault(key, now)

    def note_dropped(self) -> None:
        self.dropped += 1

    @staticmethod
    def _count(times: dict[str, int], now: int, minutes: int) -> int:
        cutoff = now - minutes * 60
        return sum(1 for t in times.values() if cutoff < t <= now)

    def counts(self, now: int, settings: AppSettings) -> tuple[int, int]:
        """(fast, slow): hits and messages through the circle in their windows."""
        return (
            self._count(self._hits, now, settings.geofence_run_fast_minutes),
            self._count(self._through, now, settings.geofence_run_slow_minutes),
        )

    def active(self, now: int, settings: AppSettings) -> bool:
        """Whether a run is on now; also keeps track of when it started."""
        if not run_settings_on(settings):
            self._since = None
            return False
        fast, slow = self.counts(now, settings)
        on = (
            settings.geofence_run_fast_count > 0 and fast >= settings.geofence_run_fast_count
        ) or (settings.geofence_run_slow_count > 0 and slow >= settings.geofence_run_slow_count)
        if on and self._since is None:
            self._since = now
            self.runs += 1
        elif not on:
            self._since = None
        return on

    def status(self, now: int, settings: AppSettings) -> RunStatus:
        active = self.active(now, settings)
        fast, slow = self.counts(now, settings)
        return RunStatus(
            enabled=run_settings_on(settings),
            active=active,
            since=self._since,
            fast_now=fast,
            slow_now=slow,
            runs=self.runs,
            dropped=self.dropped,
        )


run_block = RunBlock()
