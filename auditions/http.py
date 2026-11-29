from auditions.confirmations import ConfirmationStore, InsufficientCoverage
from auditions.progress import pending_windows
from auditions.sessions import (
    AuditionStore, ComparisonConflict, UnknownAudition, UnknownRevision,
)
from auditions.transport import InvalidTransport, apply_transport
from http_support import Problem, require_id


def _state(session):
    return {
        'audition_id': session.audition_id,
        'revision_id': session.revision_id,
        'compare_revision_id': session.compare_revision_id,
        'position': session.position,
        'paused': session.paused,
        'heard': [list(window) for window in session.heard],
        'pending': [list(window) for window in pending_windows(session.heard, session.total_frames)],
        'padded_windows': [list(window) for window in session.padded],
        'invalidations': list(session.invalidations),
    }


def post_audition(connection, renderer, block_frames, body):
    revision_id = require_id(body.get('revision_id'), 'revision_id')
    compare_id = body.get('compare_revision_id')
    if compare_id is not None:
        compare_id = require_id(compare_id, 'compare_revision_id')
    try:
        session = AuditionStore(connection).open_session(
            revision_id, compare_id, renderer, block_frames
        )
    except ComparisonConflict as error:
        raise Problem(409, str(error)) from error
    except UnknownRevision as error:
        raise Problem(404, str(error)) from error
    return _state(session)


def post_transport(connection, renderer, audition_id, body):
    try:
        result = apply_transport(connection, renderer, audition_id, body)
    except UnknownAudition as error:
        raise Problem(404, str(error)) from error
    except InvalidTransport as error:
        raise Problem(400, str(error)) from error
    response = _state(result.session)
    response.update(output_window=[result.start, result.end], samples=list(result.samples))
    response['output_padded_windows'] = [list(window) for window in result.padded_window]
    return response


def post_confirmation(connection, audition_id, body):
    if body:
        raise Problem(400, 'confirmation body must be empty')
    try:
        confirmation = ConfirmationStore(connection).confirm(audition_id)
    except UnknownAudition as error:
        raise Problem(404, str(error)) from error
    except InsufficientCoverage as error:
        raise Problem(409, str(error)) from error
    return {
        'confirmation_id': confirmation.confirmation_id,
        'audition_id': confirmation.audition_id,
        'revision_id': confirmation.revision_id,
    }
