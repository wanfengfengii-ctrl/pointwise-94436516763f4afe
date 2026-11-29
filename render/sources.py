from cuts.seams import DECLICK_BEATS
from render.declick import floor_mean
from sources.pcm import PCM_MAX, PCM_MIN


def build_seam_sources(revision, renderer):
    """Full provenance list for every marked seam of one frozen revision."""
    sources = []
    for seam in revision.seams:
        references = tuple(
            renderer.original_at(revision, position)
            for position in seam.reference_positions()
        )
        original_two = tuple(
            renderer.original_at(revision, seam.seam_position + offset)
            for offset in range(DECLICK_BEATS)
        )
        output_values = tuple(
            renderer.output_at(revision, seam.seam_position + offset)[0]
            for offset in range(DECLICK_BEATS)
        )
        reference_ids = seam.reference_ids(revision.placements)
        affected_ids = seam.affected_ids(revision.placements)
        beats = []
        for offset in range(DECLICK_BEATS):
            current = original_two[offset]
            if offset == 0:
                mean = floor_mean(references[0], references[1])
                ref_positions = seam.reference_positions()
                ref_ids = list(reference_ids)
            else:
                mean = floor_mean(references[1], original_two[0])
                ref_positions = [seam.seam_position - 1, seam.seam_position]
                ref_ids = [reference_ids[1], affected_ids[0]]
            raw_difference = current - mean
            beats.append({
                'beat': offset,
                'output_position': seam.seam_position + offset,
                'frame_instance_id': affected_ids[offset],
                'original_pcm': current,
                'reference_floor_mean': mean,
                'raw_difference': raw_difference,
                'output_pcm': output_values[offset],
                'saturated': not PCM_MIN <= raw_difference <= PCM_MAX,
                'reference_positions': ref_positions,
                'reference_frame_instance_ids': ref_ids,
            })
        sources.append({
            'boundary': seam.boundary,
            'seam_position': seam.seam_position,
            'affected_window': [seam.affected_window[0], seam.affected_window[1]],
            'beats': beats,
        })
    return sources


def seam_sources_for_reel(revision, reel_ordinal, all_sources):
    """A claimed reel only carries the seam landing at its own head."""
    return [source for source in all_sources if source['boundary'] == reel_ordinal]
