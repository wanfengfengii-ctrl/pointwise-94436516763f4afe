from dataclasses import dataclass

from cuts.seams import DECLICK_BEATS
from cuts.timeline import iter_intersections
from render.declick import declick_pair, declick_value
from sources.catalog import AssetCatalog


@dataclass(frozen=True)
class RenderBlock:
    start: int
    end: int
    samples: tuple[int, ...]
    padded: tuple[int, ...]


class BlockUnavailable(Exception):
    def __init__(self, start, end):
        super().__init__(f'render unavailable for output window [{start},{end})')


class BlockRenderer:
    """Renders on demand into temporary blocks; no whole-reel render cache exists.

    Cached blocks hold *original* PCM. De-clicking is applied while reading a
    window so the same original blocks can answer preview, audition and release
    requests. A block whose source data is unavailable is zero-filled and every
    affected output position is reported as padded.
    """

    def __init__(self, connection, cache, block_frames):
        if type(block_frames) is not int or block_frames <= 0:
            raise ValueError('block size must be positive')
        self.catalog = AssetCatalog(connection)
        self.cache = cache
        self.block_frames = block_frames

    def _build_original_block(self, revision, start, end):
        samples = []
        assets = {}
        for placement, left, right in iter_intersections(revision.placements, start, end):
            reel = placement.reel
            if reel.asset_id not in assets:
                asset = self.catalog.get(reel.asset_id)
                if asset is None:
                    return None
                assets[reel.asset_id] = asset.samples
            source_start = reel.start + left - placement.start
            source_end = source_start + right - left
            raw = assets[reel.asset_id][source_start:source_end]
            if len(raw) != right - left:
                return None
            samples.extend(raw)
        if len(samples) != end - start:
            return None
        return tuple(samples)

    def _load_original_block(self, revision, start, end):
        key = (revision.revision_id, start, end)
        if self.cache.take_deferral(key):
            return None
        cached = self.cache.get(key)
        if cached is not None:
            if len(cached) == end - start:
                return cached
            self.cache.discard(key)
        samples = self._build_original_block(revision, start, end)
        if samples is not None:
            # Only real PCM enters the temporary block cache; an unavailable
            # block stays unavailable so a later request re-attempts the load.
            self.cache.put(key, samples)
        return samples

    def _ensure_original_block(self, revision, position, block_data):
        block_start = (position // self.block_frames) * self.block_frames
        block_end = min(block_start + self.block_frames, revision.total_frames)
        if block_start not in block_data:
            data = self._load_original_block(revision, block_start, block_end)
            # An unavailable block is recorded as None so repeated lookups do
            # not re-attempt the load within the same window, but it is still
            # visibly missing (never mistaken for a real all-zero block).
            block_data[block_start] = data

    def _original_at(self, revision, position, block_data):
        self._ensure_original_block(revision, position, block_data)
        block_start = (position // self.block_frames) * self.block_frames
        data = block_data[block_start]
        if data is None:
            return None
        return data[position - block_start]

    def _declick_window(self, revision, start, end, output, padded, block_data):
        for seam in revision.seams:
            head = seam.affected_window[0]
            tail = seam.affected_window[1]
            overlap_left = max(head, start)
            overlap_right = min(tail, end)
            if overlap_left >= overlap_right:
                continue
            original_two = tuple(
                self._original_at(revision, head + offset, block_data)
                for offset in range(DECLICK_BEATS)
            )
            reference_two = tuple(
                self._original_at(revision, position, block_data)
                for position in seam.reference_positions()
            )
            if any(value is None for value in (*original_two, *reference_two)):
                for position in range(overlap_left, overlap_right):
                    output[position - start] = 0
                    padded.add(position)
                continue
            # Beat 1 references the two beats before the seam. Beat 2 references
            # the two beats before it: the last pre-seam beat and beat 1's
            # original value slides into the reference window.
            per_beat = (
                declick_value(original_two[0], reference_two[0], reference_two[1]),
                declick_value(original_two[1], reference_two[1], original_two[0]),
            )
            for offset, value in enumerate(per_beat):
                position = head + offset
                if start <= position < end:
                    output[position - start] = value

    def iter_window(self, revision, start, end):
        if not 0 <= start <= end <= revision.total_frames:
            raise ValueError('output window is outside the revision')
        if start == end:
            return
        # Shared across blocks so a seam can reach references stored in a
        # neighbouring temporary block. A missing block is held as None.
        block_data = {}
        first_block = (start // self.block_frames) * self.block_frames
        for block_start in range(first_block, end, self.block_frames):
            block_end = min(block_start + self.block_frames, revision.total_frames)
            left = max(block_start, start)
            right = min(block_end, end)
            data = self._load_original_block(revision, block_start, block_end)
            block_data[block_start] = data
            window_padded = set()
            if data is None:
                samples = [0 for _ in range(right - left)]
                window_padded.update(range(left, right))
            else:
                samples = list(data[left - block_start:right - block_start])
            # Overlay de-clicked seam beats; this also zero-fills seam beats
            # whose references live in a currently unavailable block.
            self._declick_window(
                revision, left, right, samples, window_padded, block_data
            )
            padded = tuple(
                position for position in sorted(window_padded)
                if left <= position < right
            )
            yield RenderBlock(left, right, tuple(samples), padded)

    def render_strict(self, revision, start, end):
        samples = []
        padded_ranges = []
        for block in self.iter_window(revision, start, end):
            samples.extend(block.samples)
            if block.padded:
                padded_ranges.append((block.padded[0], block.padded[-1] + 1))
        if padded_ranges:
            raise BlockUnavailable(padded_ranges[0][0], padded_ranges[0][1])
        return tuple(samples)

    def original_at(self, revision, position):
        block_data = {}
        value = self._original_at(revision, position, block_data)
        return value

    def output_at(self, revision, position):
        """One output frame as (pcm, padded) without rendering the whole reel."""
        seam = revision.seam_at(position)
        if seam is None:
            value = self.original_at(revision, position)
            if value is None:
                return 0, True
            return value, False
        original_two = tuple(
            self.original_at(revision, seam.seam_position + offset)
            for offset in range(DECLICK_BEATS)
        )
        references = tuple(
            self.original_at(revision, ref_position)
            for ref_position in seam.reference_positions()
        )
        if any(value is None for value in (*original_two, *references)):
            return 0, True
        pair = declick_pair(original_two, references)
        return pair[position - seam.seam_position], False
