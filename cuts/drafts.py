from cuts.revisions import RevisionStore
from cuts.segments import InvalidReel, validate_reel, validate_seam
from cuts.timeline import place_reels
from sources.catalog import AssetCatalog
from workspace import transaction


class InvalidCut(ValueError):
    pass


class ParentProjectConflict(ValueError):
    pass


def _valid_id(value):
    return type(value) is int and 1 <= value < 1 << 63


def freeze_cut(connection, project_id, parent_revision_id, draft_reels, draft_seams):
    if not isinstance(project_id, str) or not project_id.strip():
        raise InvalidCut('project_id must be a non-empty label')
    try:
        project_id.encode('utf-8')
    except UnicodeError as error:
        raise InvalidCut('project_id must contain valid Unicode') from error
    if not isinstance(draft_reels, list) or not draft_reels:
        raise InvalidCut('reels must be a non-empty array')
    if parent_revision_id is not None and not _valid_id(parent_revision_id):
        raise InvalidCut('invalid parent revision ID')
    if not isinstance(draft_seams, list):
        raise InvalidCut('seams must be an array')

    revisions = RevisionStore(connection)
    catalog = AssetCatalog(connection)
    with transaction(connection):
        if parent_revision_id is not None:
            parent = revisions.get(parent_revision_id)
            if parent is None:
                raise InvalidCut('unknown parent revision')
            if parent.project_id != project_id:
                raise ParentProjectConflict('parent revision belongs to another project')

        frame_counts = {}
        reels = []
        reel_codes = set()
        for ordinal, item in enumerate(draft_reels):
            if isinstance(item, dict) and _valid_id(item.get('asset_id')):
                asset_id = item['asset_id']
                if asset_id not in frame_counts:
                    asset = catalog.get(asset_id)
                    if asset is None:
                        raise InvalidCut(f'reel {ordinal} references an unknown asset')
                    frame_counts[asset_id] = asset.frames
                try:
                    reel = validate_reel(item, ordinal, frame_counts[asset_id])
                except InvalidReel as error:
                    raise InvalidCut(str(error)) from error
            else:
                raise InvalidCut(f'reel {ordinal} must identify an asset')
            if reel.reel_code in reel_codes:
                raise InvalidCut(f'reel_code {reel.reel_code!r} is repeated within the revision')
            reel_codes.add(reel.reel_code)
            reels.append(reel)

        placements, total_frames = place_reels(reels)
        boundaries = []
        for item in draft_seams:
            try:
                boundaries.append(validate_seam(item, len(reels)))
            except InvalidReel as error:
                raise InvalidCut(str(error)) from error
        for seam_index, boundary in enumerate(boundaries):
            left = placements[boundary - 1].reel
            right = placements[boundary].reel
            if left.length < 2 or right.length < 2:
                raise InvalidCut(
                    f'seam {seam_index} needs two reference beats and two de-click beats'
                )
        revision = revisions.insert_frozen(
            project_id, parent_revision_id, placements, boundaries, total_frames
        )
    return revision
