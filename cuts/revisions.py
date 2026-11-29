from dataclasses import dataclass

from cuts.segments import Reel
from cuts.seams import Seam, build_seams
from cuts.timeline import Placement, placement_at


@dataclass(frozen=True)
class Revision:
    revision_id: int
    project_id: str
    parent_revision_id: int | None
    total_frames: int
    placements: tuple[Placement, ...]
    seams: tuple[Seam, ...]

    def describe_reels(self):
        return [
            {
                'reel_id': f'{self.revision_id}:{placement.ordinal}',
                'ordinal': placement.ordinal,
                'reel_code': placement.reel.reel_code,
                'asset_id': placement.reel.asset_id,
                'source_window': [placement.reel.start, placement.reel.end],
                'output_window': [placement.start, placement.end],
            }
            for placement in self.placements
        ]

    def describe_seams(self):
        return [
            {
                'boundary': seam.boundary,
                'seam_position': seam.seam_position,
                'affected_window': [seam.affected_window[0], seam.affected_window[1]],
                'reference_frame_instance_ids': list(seam.reference_ids(self.placements)),
                'affected_frame_instance_ids': list(seam.affected_ids(self.placements)),
            }
            for seam in self.seams
        ]

    def frame_instance_id_at(self, position):
        placement = placement_at(self.placements, position)
        return placement.reel.frame_instance_id(position - placement.start)

    def seam_at(self, position):
        for seam in self.seams:
            if seam.affected_window[0] <= position < seam.affected_window[1]:
                return seam
        return None

    def reel_ordinal_at(self, position):
        return placement_at(self.placements, position).ordinal


class RevisionStore:
    def __init__(self, connection):
        self.connection = connection

    @staticmethod
    def initialize(connection):
        connection.execute('''
            CREATE TABLE IF NOT EXISTS revisions (
                revision_id INTEGER PRIMARY KEY,
                project_id TEXT NOT NULL,
                parent_revision_id INTEGER REFERENCES revisions(revision_id),
                total_frames INTEGER NOT NULL CHECK (total_frames > 0)
            )
        ''')
        connection.execute('''
            CREATE TABLE IF NOT EXISTS reels (
                revision_id INTEGER NOT NULL REFERENCES revisions(revision_id),
                ordinal INTEGER NOT NULL,
                reel_code TEXT NOT NULL,
                asset_id INTEGER NOT NULL REFERENCES assets(asset_id),
                source_start INTEGER NOT NULL,
                source_end INTEGER NOT NULL,
                output_start INTEGER NOT NULL,
                output_end INTEGER NOT NULL,
                PRIMARY KEY (revision_id, ordinal),
                UNIQUE (revision_id, reel_code)
            )
        ''')
        connection.execute('''
            CREATE TABLE IF NOT EXISTS seam_marks (
                revision_id INTEGER NOT NULL REFERENCES revisions(revision_id),
                boundary INTEGER NOT NULL,
                PRIMARY KEY (revision_id, boundary)
            )
        ''')

    def insert_frozen(self, project_id, parent_revision_id, placements, boundaries, total_frames):
        result = self.connection.execute(
            'INSERT INTO revisions(project_id, parent_revision_id, total_frames) VALUES (?, ?, ?)',
            (project_id, parent_revision_id, total_frames),
        )
        revision_id = result.lastrowid
        self.connection.executemany('''
            INSERT INTO reels(revision_id, ordinal, reel_code, asset_id, source_start, source_end,
                              output_start, output_end)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            (revision_id, p.ordinal, p.reel.reel_code, p.reel.asset_id, p.reel.start, p.reel.end,
             p.start, p.end)
            for p in placements
        ))
        self.connection.executemany(
            'INSERT INTO seam_marks(revision_id, boundary) VALUES (?, ?)',
            ((revision_id, boundary) for boundary in sorted(set(boundaries))),
        )
        return Revision(
            revision_id, project_id, parent_revision_id, total_frames, placements,
            build_seams(placements, boundaries),
        )

    def get(self, revision_id):
        header = self.connection.execute(
            'SELECT project_id, parent_revision_id, total_frames FROM revisions WHERE revision_id = ?',
            (revision_id,),
        ).fetchone()
        if header is None:
            return None
        reel_rows = self.connection.execute('''
            SELECT ordinal, reel_code, asset_id, source_start, source_end, output_start, output_end
            FROM reels WHERE revision_id = ? ORDER BY ordinal
        ''', (revision_id,)).fetchall()
        placements = tuple(
            Placement(
                row['ordinal'], row['output_start'], row['output_end'],
                Reel(row['reel_code'], row['asset_id'], row['source_start'], row['source_end']),
            )
            for row in reel_rows
        )
        boundaries = tuple(
            row['boundary']
            for row in self.connection.execute(
                'SELECT boundary FROM seam_marks WHERE revision_id = ? ORDER BY boundary', (revision_id,)
            )
        )
        return Revision(
            revision_id, header['project_id'], header['parent_revision_id'],
            header['total_frames'], placements, build_seams(placements, boundaries),
        )
