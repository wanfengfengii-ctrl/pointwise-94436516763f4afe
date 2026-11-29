from auditions.progress import pending_windows
from auditions.sessions import AuditionStore
from cuts.revisions import RevisionStore
from releases.cues import build_cue_sheet
from releases.eligibility import IneligibleRelease, require_same_revision_confirmation
from releases.packages import PackageStore
from render.sources import build_seam_sources, seam_sources_for_reel
from render.wave import encode_wave
from workspace import transaction


class UnknownReleaseRevision(LookupError):
    pass


class UnknownReel(LookupError):
    pass


def _reel_cue_sheet(revision, sample_rate, reel_ordinal):
    sheet = build_cue_sheet(revision, sample_rate)
    placement = revision.placements[reel_ordinal]
    sheet['reel_ordinal'] = reel_ordinal
    sheet['reel_window'] = [placement.start, placement.end]
    sheet['reels'] = [revision.describe_reels()[reel_ordinal]]
    return sheet


def issue_release(connection, renderer, sample_rate, revision_id, reel_ordinal, confirmation_id):
    with transaction(connection):
        revision = RevisionStore(connection).get(revision_id)
        if revision is None:
            raise UnknownReleaseRevision('unknown revision')
        if type(reel_ordinal) is not int or not 0 <= reel_ordinal < len(revision.placements):
            raise UnknownReel('unknown reel ordinal')
        confirmation = require_same_revision_confirmation(connection, revision, confirmation_id)

        existing = PackageStore(connection).find_reel(revision_id, reel_ordinal)
        if existing is not None:
            return existing

        audition = AuditionStore(connection).get(confirmation.audition_id)
        if audition.padded:
            raise IneligibleRelease('zero-filled trial frames still await backfill')
        placement = revision.placements[reel_ordinal]
        missing = [
            window for window in pending_windows(audition.heard, audition.total_frames)
            if window[0] < placement.end and window[1] > placement.start
        ]
        if missing:
            raise IneligibleRelease(f'reel has unheard frames: {missing}')

        samples = renderer.render_strict(revision, placement.start, placement.end)
        wav = encode_wave(samples, sample_rate)
        all_sources = build_seam_sources(revision, renderer)
        seam_sources = seam_sources_for_reel(revision, reel_ordinal, all_sources)
        cue_sheet = _reel_cue_sheet(revision, sample_rate, reel_ordinal)
        package = PackageStore(connection).insert_package(
            revision.revision_id, reel_ordinal, confirmation.confirmation_id,
            cue_sheet, seam_sources, wav
        )
    return package
