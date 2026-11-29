from dataclasses import dataclass

from cuts.segments import Reel


@dataclass(frozen=True)
class Placement:
    ordinal: int
    start: int
    end: int
    reel: Reel


def place_reels(reels):
    placements = []
    position = 0
    for ordinal, reel in enumerate(reels):
        end = position + reel.length
        placements.append(Placement(ordinal, position, end, reel))
        position = end
    return tuple(placements), position


def placement_at(placements, position):
    """Return the placement containing a global output position."""
    for placement in placements:
        if placement.start <= position < placement.end:
            return placement
    raise IndexError('position is outside the timeline')


def iter_intersections(placements, start, end):
    for placement in placements:
        if placement.end <= start:
            continue
        if placement.start >= end:
            break
        left = max(start, placement.start)
        right = min(end, placement.end)
        if left < right:
            yield placement, left, right
