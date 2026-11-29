import base64

from http_support import Problem, require_id
from releases.eligibility import IneligibleRelease
from releases.issue import UnknownReel, UnknownReleaseRevision, issue_release
from releases.packages import PackageStore


def _reel_ordinal(value):
    if type(value) is not int or value < 0:
        raise Problem(400, 'reel_ordinal must be a non-negative integer')
    return value


def post_release(connection, renderer, sample_rate, body):
    revision_id = require_id(body.get('revision_id'), 'revision_id')
    reel_ordinal = _reel_ordinal(body.get('reel_ordinal'))
    try:
        package = issue_release(
            connection, renderer, sample_rate, revision_id, reel_ordinal, body.get('confirmation_id')
        )
    except UnknownReleaseRevision as error:
        raise Problem(404, str(error)) from error
    except UnknownReel as error:
        raise Problem(404, str(error)) from error
    except IneligibleRelease as error:
        raise Problem(409, str(error)) from error
    return {
        'release_id': package.release_id,
        'revision_id': package.revision_id,
        'reel_ordinal': package.reel_ordinal,
    }


def get_release(connection, release_id):
    package = PackageStore(connection).get(release_id)
    if package is None:
        raise Problem(404, 'unknown release')
    return {
        'release_id': package.release_id,
        'revision_id': package.revision_id,
        'reel_ordinal': package.reel_ordinal,
        'confirmation_id': package.confirmation_id,
        'cue_sheet': package.cue_sheet,
        'seam_sources': package.seam_sources,
        'wav_base64': base64.b64encode(package.wav).decode('ascii'),
    }
