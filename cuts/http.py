from cuts.drafts import InvalidCut, ParentProjectConflict, freeze_cut
from cuts.revisions import RevisionStore
from http_support import Problem


def post_cut(connection, body):
    try:
        revision = freeze_cut(
            connection, body.get('project_id'), body.get('parent_revision_id'),
            body.get('reels'), body.get('seams', []),
        )
    except InvalidCut as error:
        raise Problem(400, str(error)) from error
    except ParentProjectConflict as error:
        raise Problem(409, str(error)) from error
    return {
        'revision_id': revision.revision_id,
        'project_id': revision.project_id,
        'parent_revision_id': revision.parent_revision_id,
        'total_frames': revision.total_frames,
        'reels': revision.describe_reels(),
        'seams': revision.describe_seams(),
    }


def get_seams(connection, revision_id):
    revision = RevisionStore(connection).get(revision_id)
    if revision is None:
        raise Problem(404, 'unknown revision')
    return {
        'revision_id': revision.revision_id,
        'seams': revision.describe_seams(),
    }
