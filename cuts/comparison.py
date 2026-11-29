from cuts.revisions import Revision


NOT_REVIEWED = 'not-reviewed'
NEW_INSTANCE = 'new-frame-instance'
VALUE_CHANGED = 'playback-value-changed'
SEAM_SOURCE_CHANGED = 'seam-source-changed'
DISCONTINUOUS = 'range-no-longer-continuous'


def _seam_source(revision, position):
    seam = revision.seam_at(position)
    if seam is None:
        return None
    offset = position - seam.seam_position
    if offset == 0:
        return (
            seam.boundary,
            0,
            tuple(seam.reference_ids(revision.placements)),
        )
    return (
        seam.boundary,
        1,
        tuple(seam.reference_ids(revision.placements))
        + (seam.affected_ids(revision.placements)[0],),
    )


def _old_positions(old: Revision, heard):
    positions = set()
    for start, end in heard:
        positions.update(range(start, end))
    index = {}
    for position in range(old.total_frames):
        if position in positions:
            index[old.frame_instance_id_at(position)] = position
    return index


def _eligibility(old, new, renderer, position, old_index):
    """Return (eligible, reason, seam_boundary)."""
    instance_id = new.frame_instance_id_at(position)
    old_position = old_index.get(instance_id)
    if old_position is None:
        seam = new.seam_at(position)
        return False, NEW_INSTANCE, None if seam is None else seam.boundary
    old_value, old_padded = renderer.output_at(old, old_position)
    new_value, new_padded = renderer.output_at(new, position)
    if old_padded or new_padded:
        return False, NOT_REVIEWED, None
    if old_value != new_value:
        seam = new.seam_at(position)
        return False, VALUE_CHANGED, None if seam is None else seam.boundary
    old_source = _seam_source(old, old_position)
    new_source = _seam_source(new, position)
    if old_source != new_source and new_source is not None:
        return False, SEAM_SOURCE_CHANGED, new_source[0]
    return True, None, old_position


def compare_revisions(old: Revision, new: Revision, renderer, old_heard):
    """Map old heard coverage onto a freshly frozen revision.

    An old continuous range transfers only while, frame by frame, the original
    frame instance, playback value and seam provenance all match, and the
    matched old positions themselves stay adjacent. A reorder, an inserted
    frame or an equal-value frame with a different antecedent breaks the run.
    """
    old_index = _old_positions(old, old_heard)
    transferred = []
    pending_entries = []

    run_start = None
    run_last_old = None

    def flush_run(end):
        nonlocal run_start, run_last_old
        if run_start is not None and run_start < end:
            transferred.append((run_start, end))
        run_start = None
        run_last_old = None

    for position in range(new.total_frames):
        eligible, reason, payload = _eligibility(
            old, new, renderer, position, old_index
        )
        if eligible and run_last_old is not None and payload != run_last_old + 1:
            # Same frame instance and value, but the old continuous sequence
            # was broken (reorder/insertion). This frame must be reheard once.
            flush_run(position)
            pending_entries.append((
                position, DISCONTINUOUS,
                new.seam_at(position).boundary if new.seam_at(position) else None,
            ))
            continue

        if eligible:
            if run_start is None:
                run_start = position
            run_last_old = payload
        else:
            flush_run(position)
            pending_entries.append((position, reason, payload))

    flush_run(new.total_frames)

    transferred = tuple(transferred)
    pending_windows = []
    for position, reason, boundary in pending_entries:
        if (pending_windows and pending_windows[-1][1] == position
                and pending_windows[-1][2] == reason
                and pending_windows[-1][3] == boundary):
            previous = pending_windows[-1]
            pending_windows[-1] = (previous[0], position + 1, reason, boundary)
        else:
            pending_windows.append((position, position + 1, reason, boundary))

    invalidations = []
    for start, end, reason, boundary in pending_windows:
        entry = {'window': [start, end], 'reason': reason}
        if boundary is not None:
            entry['seam_boundary'] = boundary
        invalidations.append(entry)

    return (
        tuple(transferred),
        tuple((start, end) for start, end, _, _ in pending_windows),
        tuple(invalidations),
    )
