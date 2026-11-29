from dataclasses import dataclass
import json


@dataclass(frozen=True)
class FixedPackage:
    release_id: int
    revision_id: int
    reel_ordinal: int
    confirmation_id: str
    cue_sheet: dict
    seam_sources: list
    wav: bytes


class PackageStore:
    def __init__(self, connection):
        self.connection = connection

    @staticmethod
    def initialize(connection):
        connection.execute('''
            CREATE TABLE IF NOT EXISTS packages (
                release_id INTEGER PRIMARY KEY,
                revision_id INTEGER NOT NULL REFERENCES revisions(revision_id),
                reel_ordinal INTEGER NOT NULL,
                confirmation_id TEXT NOT NULL REFERENCES confirmations(confirmation_id),
                cue_sheet TEXT NOT NULL,
                seam_sources TEXT NOT NULL,
                wav BLOB NOT NULL CHECK (length(wav) > 0),
                UNIQUE (revision_id, reel_ordinal)
            )
        ''')

    def insert_package(self, revision_id, reel_ordinal, confirmation_id, cue_sheet, seam_sources, wav):
        result = self.connection.execute('''
            INSERT INTO packages(revision_id, reel_ordinal, confirmation_id, cue_sheet,
                                 seam_sources, wav)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            revision_id, reel_ordinal, confirmation_id, json.dumps(cue_sheet),
            json.dumps(seam_sources), wav,
        ))
        return FixedPackage(
            result.lastrowid, revision_id, reel_ordinal, confirmation_id,
            cue_sheet, seam_sources, wav,
        )

    def find_reel(self, revision_id, reel_ordinal):
        row = self.connection.execute('''
            SELECT release_id, revision_id, reel_ordinal, confirmation_id, cue_sheet,
                   seam_sources, wav
            FROM packages WHERE revision_id = ? AND reel_ordinal = ?
        ''', (revision_id, reel_ordinal)).fetchone()
        if row is None:
            return None
        return self._hydrate(row)

    def get(self, release_id):
        row = self.connection.execute('''
            SELECT release_id, revision_id, reel_ordinal, confirmation_id, cue_sheet,
                   seam_sources, wav
            FROM packages WHERE release_id = ?
        ''', (release_id,)).fetchone()
        if row is None:
            return None
        return self._hydrate(row)

    @staticmethod
    def _hydrate(row):
        return FixedPackage(
            row['release_id'], row['revision_id'], row['reel_ordinal'], row['confirmation_id'],
            json.loads(row['cue_sheet']), json.loads(row['seam_sources']), row['wav'],
        )
