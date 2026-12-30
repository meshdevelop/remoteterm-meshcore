"""Geofence filter for incoming channel messages.

Spam that keeps coming from one area can be recognised by where it enters the
mesh: the first repeaters in a flood packet's path are near the sender. Sender
names on channels are unsigned and the text can be anything, but the path is
added hop by hop by the repeaters that actually forward the packet.

The filter walks the path from the start and places each hop it can:

- every repeater the hop hash matches (only repeaters with a known location
  count) inside the circle  -> the hop votes "inside"
- every match outside the circle -> the hop votes "outside"
- matches both inside and outside -> resolved by the neighbouring hops (the
  candidate near the closest hop with a single known location); failing that,
  a 2- or 3-byte hop 1 votes "inside" if any candidate is inside, other hops
  don't vote
- no located match -> the hop doesn't vote
- a hash that occurs more than once in the path -> treated as unknown everywhere

The first three voting hops decide by majority; a tie, or no voting hop at
all, keeps the message. Exception: a hop 1 with a 3-byte hash that matches
exactly one located repeater decides on its own. A majority "outside" is
overruled when the route visibly heads out of the circle: the first voting hop
is inside and each next one (each with a single location) is further from the
centre than the one before. Unknown first hops (unlisted repeaters, or made-up
hashes) otherwise shift the vote window to where the packet has already left a
small circle. Locations come from adverts our
radio heard, plus (optionally) repeaters imported from the MeshCore map, see
``services/map_import.py``. Messages that @[mention] this
radio always come through, and so does anything arriving within the reply
window after one of our own messages on that channel, so replies to us from
inside the circle are not lost.

A sender can prepend made-up hops to a path, but cannot remove the real
repeaters that forward the packet afterwards. Made-up hops from another area
give themselves away by the step to where the packet really entered: no radio
link is that long. With ``geofence_jump_km`` set, a path that would be kept is
judged again from the hop behind each such step (``classify_with_jump``, the
same rule as the repeater firmware's `filter geo jump`). A path that starts
with hops from a known list is caught before this filter by the made-up hops
filter (``made_up_hops_start`` in ``path_utils.py``); listed hashes are not
used as locations here.
"""

import logging
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace

from app.models import AppSettings, Contact
from app.path_utils import path_hops
from app.repository import (
    AppSettingsRepository,
    ChannelRepository,
    ContactRepository,
    MapRepeaterLocationRepository,
    MessageRepository,
)

logger = logging.getLogger(__name__)

EARTH_RADIUS_KM = 6371.0


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine), same formula as the frontend route map."""
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2
    )
    return EARTH_RADIUS_KM * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


ORIGIN_VOTE_HOPS = 3


@dataclass(frozen=True)
class PlacedHop:
    """A hop whose located candidates are all inside or all outside the circle."""

    hop_index: int
    hop: str
    inside: bool
    repeater_names: tuple[str, ...]
    # Distance from the centre when the hop is placed on one location (a single
    # candidate, or one resolved by its neighbours); None with several candidates.
    distance_km: float | None = None


@dataclass(frozen=True)
class PathOrigin:
    """Where a path starts, decided by a majority of its first placed hops."""

    inside: bool
    votes: tuple[PlacedHop, ...]
    # The majority voted outside, but the route starts inside and heads straight out.
    heading_out: bool = False
    # Judged from the hop behind an impossible jump: its 0-based index, and the step in km.
    jump_hop_index: int | None = None
    jump_km: float | None = None

    @property
    def inside_votes(self) -> int:
        return sum(1 for v in self.votes if v.inside)

    def describe(self) -> str:
        text = "; ".join(
            f"hop {v.hop_index + 1} {v.hop} {'in' if v.inside else 'out'} "
            f"({', '.join(v.repeater_names)})"
            for v in self.votes
        )
        if self.heading_out:
            text += "; heading out from inside"
        if self.jump_hop_index is not None:
            text += f"; behind a jump of {self.jump_km:.0f} km to hop {self.jump_hop_index + 1}"
        return text


def heads_out_of_circle(votes: Sequence[PlacedHop], vote_hops: int = ORIGIN_VOTE_HOPS) -> bool:
    """True when the route starts inside and moves steadily away from the centre.

    All ``vote_hops`` voting hops must have a single location (several candidates
    give no usable distance), the first must be inside, and each next one must be
    further from the centre than the one before. A route that merely passes the
    circle comes closer first, or has an outside hop before it.
    """
    if len(votes) < vote_hops or not votes[0].inside:
        return False
    distances = [v.distance_km for v in votes[:vote_hops]]
    if any(d is None for d in distances):
        return False
    return all(b > a for a, b in zip(distances, distances[1:], strict=False))  # type: ignore[operator]


# An ambiguous hop is resolved to the candidate nearest a neighbouring hop with a
# single known location, if that candidate is within radio range of it and
# clearly nearer than the others.
NEIGHBOUR_RANGE_KM = 80.0
NEIGHBOUR_MARGIN = 2.0


def _single_location(candidates: list[Contact]) -> Contact | None:
    return candidates[0] if len(candidates) == 1 else None


def _resolve_by_neighbours(
    index: int, candidates: list[Contact], per_hop: list[list[Contact]]
) -> Contact | None:
    """Pick the candidate nearest the closest hop (before or after) with one location."""
    refs: list[Contact] = []
    for step in range(1, len(per_hop)):
        for j in (index - step, index + step):
            if 0 <= j < len(per_hop):
                ref = _single_location(per_hop[j])
                if ref is not None:
                    refs.append(ref)
        if refs:
            break
    if not refs:
        return None
    scored = sorted(
        (
            min(distance_km(c.lat, c.lon, r.lat, r.lon) for r in refs),  # type: ignore[arg-type]
            i,
        )
        for i, c in enumerate(candidates)
    )
    best_km, best_i = scored[0]
    second_km = scored[1][0] if len(scored) > 1 else float("inf")
    if best_km <= NEIGHBOUR_RANGE_KM and second_km >= best_km * NEIGHBOUR_MARGIN:
        return candidates[best_i]
    return None


def classify_path_origin(
    hops: Sequence[str],
    located_by_hop: dict[str, list[Contact]],
    center_lat: float,
    center_lon: float,
    radius_km: float,
    vote_hops: int = ORIGIN_VOTE_HOPS,
) -> PathOrigin | None:
    """Decide the origin by majority over the first ``vote_hops`` placed hops.

    A single hop is not trusted on its own: a short hash can match a repeater
    elsewhere while the real (unknown) one is near the sender, a heard location
    can be wrong, and a sender can prepend a fake hop. A tie keeps the message
    (``inside`` False).

    A hop is placed when all its located candidates lie on the same side of the
    circle. A hop with candidates on both sides is resolved by its neighbours
    (the candidate near the closest hop with a single known location). If that
    fails and it is the very first hop, it votes inside as soon as one candidate
    is inside: hop 1 is the repeater next to the sender. Otherwise it doesn't
    vote, nor does a hop with no located candidate.
    """

    def km(c: Contact) -> float:
        return distance_km(center_lat, center_lon, c.lat, c.lon)  # type: ignore[arg-type]

    def is_inside(c: Contact) -> bool:
        return km(c) <= radius_km

    def names(cs: list[Contact]) -> tuple[str, ...]:
        return tuple(c.name or c.public_key[:12] for c in cs)

    # A hash that occurs more than once can't be a normal flood path (a repeater
    # forwards a packet only once): it's a forged prefix, typically near the
    # spammer. Seen as B133 -> ... -> B133 (an outside hash, to escape the fence)
    # and as 66C2 -> A303 -> 8888 -> A303 -> 8888 (Amsterdam ping-pong). So a
    # repeated hash counts once (its first occurrence) and only with its inside
    # candidates: it can point to the circle but never help a message escape it.
    counts = Counter(hop.lower() for hop in hops)
    seen: set[str] = set()
    per_hop: list[list[Contact]] = []
    for hop in hops:
        key = hop.lower()
        candidates = [
            c for c in located_by_hop.get(key, []) if c.lat is not None and c.lon is not None
        ]
        if counts[key] > 1:
            candidates = [] if key in seen else [c for c in candidates if is_inside(c)]
            seen.add(key)
        per_hop.append(candidates)
    # A 3-byte (or longer) hop 1 that matches exactly one located repeater is
    # the repeater that heard the sender directly, with practically no chance of
    # a hash mix-up (1 in 16.7 million). It decides on its own: a sender in
    # Amsterdam whose packet jumps straight to a high site outside the circle
    # (Hilversum, Almere) would otherwise be outvoted. Shorter hashes can match
    # the wrong repeater, so those still go to the majority vote.
    if hops and len(hops[0]) >= 6 and counts[hops[0].lower()] == 1 and len(per_hop[0]) == 1:
        first = per_hop[0][0]
        return PathOrigin(
            inside=is_inside(first),
            votes=(PlacedHop(0, hops[0], is_inside(first), names([first]), km(first)),),
        )

    votes: list[PlacedHop] = []
    for index, hop in enumerate(hops):
        candidates = per_hop[index]
        if not candidates:
            continue
        sides = [is_inside(c) for c in candidates]
        placed: PlacedHop | None = None
        if all(sides) or not any(sides):
            single = km(candidates[0]) if len(candidates) == 1 else None
            placed = PlacedHop(index, hop, all(sides), names(candidates), single)
        else:
            chosen = _resolve_by_neighbours(index, candidates, per_hop)
            if chosen is not None:
                placed = PlacedHop(index, hop, is_inside(chosen), names([chosen]), km(chosen))
            elif index == 0 and len(hop) >= 4:
                # Not for 1-byte hashes: with hundreds of known repeaters one of the
                # candidates lies inside the circle by chance far too often.
                placed = PlacedHop(
                    index,
                    hop,
                    True,
                    names([c for c, inside in zip(candidates, sides, strict=True) if inside]),
                )
        if placed is not None:
            votes.append(placed)
            if len(votes) >= vote_hops:
                break
    if not votes:
        return None
    inside_votes = sum(1 for v in votes if v.inside)
    if inside_votes * 2 > len(votes):
        return PathOrigin(inside=True, votes=tuple(votes))
    if heads_out_of_circle(votes, vote_hops):
        return PathOrigin(inside=True, votes=tuple(votes), heading_out=True)
    return PathOrigin(inside=False, votes=tuple(votes))


# At least this many hops come before a jump, so that one repeater with a wrong
# location doesn't cause a drop.
JUMP_MIN_HOPS = 2


def classify_with_jump(
    hops: Sequence[str],
    located_by_hop: dict[str, list[Contact]],
    center_lat: float,
    center_lon: float,
    radius_km: float,
    jump_km: float,
) -> PathOrigin | None:
    """``classify_path_origin``, and for a path it would keep: again behind an impossible jump.

    A jump is a step between two consecutive located hops of more than ``jump_km``
    per hop. The step is taken between their nearest candidates, so a doubtful one
    counts as short. Every jump is tried: a real long link further on must not hide
    the made-up start. It only ever turns a "keep" into a drop. ``jump_km`` 0 = off;
    1-byte paths are left alone, their hashes match too many repeaters.
    """
    whole = classify_path_origin(hops, located_by_hop, center_lat, center_lon, radius_km)
    if jump_km <= 0 or not hops or len(hops[0]) < 4 or (whole is not None and whole.inside):
        return whole
    prev: list[Contact] | None = None
    prev_index = -1
    for index, hop in enumerate(hops):
        here = [
            c
            for c in located_by_hop.get(hop.lower(), [])
            if c.lat is not None and c.lon is not None
        ]
        if not here:
            continue
        if prev is not None and index >= JUMP_MIN_HOPS:
            step_km = min(
                distance_km(a.lat, a.lon, b.lat, b.lon)  # type: ignore[arg-type]
                for a in prev
                for b in here
            )
            if step_km > jump_km * (index - prev_index):
                rest = classify_path_origin(
                    hops[index:], located_by_hop, center_lat, center_lon, radius_km
                )
                if rest is not None and rest.inside:
                    votes = tuple(replace(v, hop_index=v.hop_index + index) for v in rest.votes)
                    return replace(rest, votes=votes, jump_hop_index=index, jump_km=step_km)
        prev, prev_index = here, index
    return whole


async def located_repeaters_for_hops(
    hops: Sequence[str], *, use_map: bool
) -> dict[str, list[Contact]]:
    """Located repeater candidates per hop: heard adverts first, then the map import.

    A repeater whose advert we heard with a location keeps that location; the
    imported map location is only used for repeaters we have no location for.
    """
    located = await ContactRepository.get_located_repeaters_by_prefixes(list(hops))
    if not use_map:
        return located
    imported = await MapRepeaterLocationRepository.get_by_prefixes(list(hops))
    for prefix, candidates in imported.items():
        have = {c.public_key for c in located.get(prefix, [])}
        extra = [c for c in candidates if c.public_key not in have]
        if extra:
            located.setdefault(prefix, []).extend(extra)
    return located


def geofence_active(settings: AppSettings) -> bool:
    """Centre and radius set; which channels it applies to is per channel."""
    return (
        settings.geofence_radius_km > 0
        and settings.geofence_lat is not None
        and settings.geofence_lon is not None
    )


async def _channel_selected(
    conversation_key: str, channel_name: str | None
) -> tuple[bool, str | None]:
    channel = await ChannelRepository.get_by_key(conversation_key)
    if channel is None:
        return False, channel_name
    return channel.filter_geofence, channel_name or channel.name


def _current_radio_name() -> str:
    from app.services.radio_runtime import radio_runtime

    mc = radio_runtime.meshcore
    return (mc.self_info.get("name") or "") if mc and mc.self_info else ""


async def check_channel_geofence(
    *,
    conversation_key: str,
    channel_name: str | None,
    text: str,
    path: str | None,
    path_len: int | None,
    received_at: int,
) -> PathOrigin | None:
    """Return the origin hop if this channel message should be dropped, else None."""
    settings = await AppSettingsRepository.get()
    if not geofence_active(settings) or not path:
        return None

    selected, channel_name = await _channel_selected(conversation_key, channel_name)
    if not selected:
        return None

    hops = path_hops(path, path_len)
    if not hops:
        return None
    # The map import adds hundreds of repeaters; matched against 1-byte hashes that
    # only produces noise (about six candidates per hop), so use it for 2- and
    # 3-byte paths only.
    use_map = settings.map_import_enabled and len(hops[0]) >= 4
    located = await located_repeaters_for_hops(hops, use_map=use_map)
    origin = classify_with_jump(
        hops,
        located,
        settings.geofence_lat,  # type: ignore[arg-type]
        settings.geofence_lon,  # type: ignore[arg-type]
        settings.geofence_radius_km,
        settings.geofence_jump_km,
    )
    if origin is None or not origin.inside:
        return None

    exempt = await geofence_exemption(conversation_key, text, received_at, settings)
    if exempt:
        logger.info("Geofence: kept message from inside the circle because %s", exempt)
        return None

    return origin


def first_hop_through_circle(
    hops: Sequence[str],
    located_by_hop: dict[str, list[Contact]],
    center_lat: float,
    center_lon: float,
    radius_km: float,
) -> int | None:
    """0-based index of the first hop whose located candidates all lie inside, or None.

    A packet with such a hop came through the circle, whatever its origin. Used by
    the spam run block; a hop without a known location doesn't count.
    """
    for index, hop in enumerate(hops):
        here = [
            c
            for c in located_by_hop.get(hop.lower(), [])
            if c.lat is not None and c.lon is not None
        ]
        if here and all(
            distance_km(center_lat, center_lon, c.lat, c.lon) <= radius_km  # type: ignore[arg-type]
            for c in here
        ):
            return index
    return None


async def hop_through_circle(
    path: str | None, path_len: int | None, settings: AppSettings
) -> tuple[int, str] | None:
    """(1-based index, hop) of the first hop of this path that lies inside the circle."""
    if not geofence_active(settings) or not path:
        return None
    hops = path_hops(path, path_len)
    if not hops:
        return None
    use_map = settings.map_import_enabled and len(hops[0]) >= 4
    located = await located_repeaters_for_hops(hops, use_map=use_map)
    index = first_hop_through_circle(
        hops,
        located,
        settings.geofence_lat,  # type: ignore[arg-type]
        settings.geofence_lon,  # type: ignore[arg-type]
        settings.geofence_radius_km,
    )
    return None if index is None else (index + 1, hops[index])


async def geofence_exemption(
    conversation_key: str, text: str, received_at: int, settings: AppSettings
) -> str | None:
    """Why a channel message the geofence-type rules would hide is shown anyway, or None.

    Shared by the geofence, the blocked repeaters and the spam run block: a message
    that @-mentions this radio, or one received within the reply window after our
    own post on that channel, is kept.
    """
    radio_name = _current_radio_name()
    if radio_name and f"@[{radio_name}]".casefold() in text.casefold():
        return "it mentions us"
    window = settings.geofence_reply_window_minutes
    if window > 0:
        last_own = await MessageRepository.get_last_outgoing_channel_at(
            conversation_key.upper(), received_at
        )
        if last_own is not None and received_at - last_own <= window * 60:
            return f"it came within {window} min of our own post"
    return None
