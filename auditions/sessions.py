from dataclasses import dataclass
import json

from cuts.comparison import compare_revisions
from cuts.revisions import RevisionStore
from render.blocks import BlockRenderer
from workspace import transaction


class UnknownRevision(LookupError):
    pass


class ComparisonConflict(LookupError):
    pass


class UnknownAudition(LookupError):
    pass


@dataclass(frozen=True)
class AuditionSession:
    audition_id: int
    revision_id: int
    compare_revision_id: int | None
    position: int
    paused: bool
    heard: tuple[tuple[int, int], ...]
    padded: tuple[tuple[int, int], ...]
    invalidations: tuple[dict, ...]
    total_frames: int


class AuditionStore:
    def __init__(self, connection):
        self.connection = connection

    @staticmethod
    def initialize(connection):
        connection.execute('''
            CREATE TABLE IF NOT EXISTS auditions (
                audition_id INTEGER PRIMARY KEY,
                revision_id INTEGER NOT NULL REFERENCES revisions(revision_id),
                compare_revision_id INTEGER REFERENCES revisions(revision_id),
                position INTEGER NOT NULL CHECK (position >= 0),
                paused INTEGER NOT NULL CHECK (paused IN (0, 1)),
                heard TEXT NOT NULL,
                padded TEXT NOT NULL,
                invalidations TEXT NOT NULL
            )
        ''')

    def open_session(self, revision_id, compare_revision_id, renderer: BlockRenderer, block_frames):
        with transaction(self.connection):
            revisions = RevisionStore(self.connection)
            revision = revisions.get(revision_id)
            if revision is None:
                raise UnknownRevision('unknown revision')
            initial_heard = ()
            invalidations = ()
            if compare_revision_id is not None:
                old = revisions.get(compare_revision_id)
                if old is None:
                    raise UnknownRevision('unknown comparison revision')
                if old.project_id != revision.project_id:
                    raise ComparisonConflict('comparison revision belongs to another project')
                confirmed = self.connection.execute(
                    'SELECT 1 FROM confirmations WHERE revision_id = ? LIMIT 1',
                    (compare_revision_id,),
                ).fetchone()
                if confirmed is None:
                    raise UnknownRevision('comparison revision has no confirmed audition')
                old_heard = ((0, old.total_frames),)
                initial_heard, _, invalidations = compare_revisions(
                    old, revision, renderer, old_heard
                )
            result = self.connection.execute('''
                INSERT INTO auditions(revision_id, compare_revision_id, position, paused, heard,
                                      padded, invalidations)
                VALUES (?, ?, 0, 1, ?, '[]', ?)
            ''', (
                revision_id, compare_revision_id, json.dumps(list(initial_heard)),
                json.dumps(list(invalidations)),
            ))
            session = AuditionSession(
                result.lastrowid, revision_id, compare_revision_id, 0, True,
                tuple(initial_heard), (), tuple(invalidations), revision.total_frames,
            )
        return session

    def get(self, audition_id):
        row = self.connection.execute('''
            SELECT a.audition_id, a.revision_id, a.compare_revision_id, a.position, a.paused,
                   a.heard, a.padded, a.invalidations, r.total_frames
            FROM auditions AS a JOIN revisions AS r ON r.revision_id = a.revision_id
            WHERE a.audition_id = ?
        ''', (audition_id,)).fetchone()
        if row is None:
            return None
        return AuditionSession(
            row['audition_id'], row['revision_id'], row['compare_revision_id'], row['position'],
            bool(row['paused']),
            tuple(tuple(window) for window in json.loads(row['heard'])),
            tuple(tuple(window) for window in json.loads(row['padded'])),
            tuple(json.loads(row['invalidations'])),
            row['total_frames'],
        )

    def save_transport(self, session):
        self.connection.execute('''
            UPDATE auditions SET position = ?, paused = ?, heard = ?, padded = ?
            WHERE audition_id = ?
        ''', (
            session.position, int(session.paused), json.dumps(list(session.heard)),
            json.dumps(list(session.padded)), session.audition_id,
        ))
