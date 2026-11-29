from dataclasses import dataclass

DECLICK_BEATS = 2


@dataclass(frozen=True)
class Seam:
    """A marked joint between placement ordinal ``boundary - 1`` and ``boundary``.

    Only the two beats at the head of the following reel are re-rendered. The
    reference beats are the two original PCM samples immediately before the
    seam; both beats at the preceding reel's end always count.
    """

    boundary: int
    seam_position: int
    affected_window: tuple[int, int]

    def reference_ids(self, placements):
        left = placements[self.boundary - 1]
        return tuple(
            left.reel.frame_instance_id(left.reel.length - DECLICK_BEATS + offset)
            for offset in range(DECLICK_BEATS)
        )

    def affected_ids(self, placements):
        right = placements[self.boundary]
        return tuple(right.reel.frame_instance_id(offset) for offset in range(DECLICK_BEATS))

    def reference_positions(self):
        """Global positions of the two beats immediately before the seam."""
        return [self.seam_position - DECLICK_BEATS, self.seam_position - 1]


def build_seams(placements, boundaries):
    seams = []
    for boundary in sorted(set(boundaries)):
        seam_position = placements[boundary].start
        affected_window = (seam_position, seam_position + DECLICK_BEATS)
        seams.append(Seam(boundary, seam_position, affected_window))
    return tuple(seams)
