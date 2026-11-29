from dataclasses import dataclass, replace

from auditions.progress import merge_heard, merge_windows, remove_window
from auditions.sessions import AuditionSession, AuditionStore, UnknownAudition
from cuts.revisions import RevisionStore
from workspace import transaction


@dataclass(frozen=True)
class TransportResult:
    session: AuditionSession
    start: int
    end: int
    samples: tuple[int, ...]
    padded_window: tuple[tuple[int, int], ...]


class InvalidTransport(ValueError):
    pass


def _advance(connection, renderer, session, frames):
    if type(frames) is not int or frames <= 0:
        raise InvalidTransport('frames must be a positive integer')
    start = session.position
    end = min(start + frames, session.total_frames)
    revision = RevisionStore(connection).get(session.revision_id)
    samples = []
    real_ranges = []
    fresh_padded = []
    for block in renderer.iter_window(revision, start, end):
        samples.extend(block.samples)
        if block.padded:
            fresh_padded.append((block.padded[0], block.padded[-1] + 1))
            if block.padded[0] > block.start:
                real_ranges.append((block.start, block.padded[0]))
            if block.padded[-1] + 1 < block.end:
                real_ranges.append((block.padded[-1] + 1, block.end))
        else:
            real_ranges.append((block.start, block.end))

    # A later backfill clears the earlier zero-filled section first; only then
    # can those frames count as heard.
    padded = merge_windows(session.padded, fresh_padded)
    for real_start, real_end in real_ranges:
        padded = remove_window(padded, real_start, real_end)
    heard_merged = merge_heard(session.heard, tuple(real_ranges))
    heard = tuple(
        (s, e) for s, e in heard_merged if all(e <= ps or s >= pe for ps, pe in padded)
    )
    updated = replace(
        session, position=end, paused=False, heard=heard, padded=padded,
    )
    return TransportResult(updated, start, end, tuple(samples), tuple(fresh_padded))


def apply_transport(connection, renderer, audition_id, body):
    store = AuditionStore(connection)
    with transaction(connection):
        session = store.get(audition_id)
        if session is None:
            raise UnknownAudition('unknown audition')

        operation = body.get('op')
        if operation == 'advance' and body.keys() == {'op', 'frames'}:
            result = _advance(connection, renderer, session, body['frames'])
        elif operation == 'seek' and body.keys() == {'op', 'position'}:
            position = body['position']
            if type(position) is not int or not 0 <= position <= session.total_frames:
                raise InvalidTransport('position is outside the revision')
            result = TransportResult(
                replace(session, position=position), position, position, (), ()
            )
        elif operation == 'pause' and body.keys() == {'op'}:
            position = session.position
            result = TransportResult(replace(session, paused=True), position, position, (), ())
        else:
            raise InvalidTransport('invalid transport operation or fields')
        store.save_transport(result.session)
    return result
