from releases.service import initialize_workspace
from tests.support import HTTPCase, Workspace, decode_package, reel, seam


class TestRelease(HTTPCase):
    def _project(self, front=(2, 6), back=(10, 14, 9, 9)):
        front_asset = self.asset(list(front), source='前卷')
        back_asset = self.asset(list(back), source='后卷')
        cut = self.cut(
            [reel('F', front_asset, 0, len(front)), reel('B', back_asset, 0, len(back))],
            [seam(1)],
        )
        revision = cut['revision_id']
        confirmation = self.confirm_all(revision, cut['total_frames'])
        return revision, confirmation

    def test_each_reel_is_claimable_alone_and_continuous_play_equals_full_track(self):
        revision, confirmation = self._project()
        front_release = self.release(revision, 0, confirmation)['release_id']
        back_release = self.release(revision, 1, confirmation)['release_id']
        front_package = self.package(front_release)
        back_package = self.package(back_release)
        front_samples = decode_package(front_package)['samples']
        back_samples = decode_package(back_package)['samples']
        self.assertEqual(front_samples, [2, 6])
        self.assertEqual(back_samples, [6, 6, 9, 9])
        full_preview = self.preview(revision)['samples']
        self.assertEqual(front_samples + back_samples, full_preview)
        self.assertEqual(front_package['seam_sources'], [])
        self.assertEqual(
            [beat['output_pcm'] for beat in back_package['seam_sources'][0]['beats']],
            [6, 6],
        )

    def test_seam_source_list_carries_references_and_saturation_flag(self):
        revision, confirmation = self._project()
        package = self.package(self.release(revision, 1, confirmation)['release_id'])
        source = package['seam_sources'][0]
        first, second = source['beats']
        self.assertEqual(first['original_pcm'], 10)
        self.assertEqual(first['reference_floor_mean'], 4)
        self.assertEqual(first['reference_frame_instance_ids'], ['F#1:0', 'F#1:1'])
        self.assertFalse(first['saturated'])
        self.assertEqual(second['reference_frame_instance_ids'], ['F#1:1', 'B#2:0'])
        self.assertEqual(second['reference_floor_mean'], 8)

    def test_saturated_seam_is_flagged_in_source_list(self):
        front = self.asset([-32768, -32768], source='极端前卷')
        back = self.asset([32767, 32767], source='极端后卷')
        cut = self.cut(
            [reel('F', front, 0, 2), reel('B', back, 0, 2)], [seam(1)]
        )
        revision = cut['revision_id']
        confirmation = self.confirm_all(revision, cut['total_frames'])
        package = self.package(self.release(revision, 1, confirmation)['release_id'])
        beats = package['seam_sources'][0]['beats']
        self.assertEqual([beat['output_pcm'] for beat in beats], [32767, 32767])
        self.assertTrue(all(beat['saturated'] for beat in beats))
        self.assertEqual(beats[0]['raw_difference'], 65535)

    def test_package_survives_reopen_and_reclaim(self):
        revision, confirmation = self._project()
        release_id = self.release(revision, 1, confirmation)['release_id']
        before = self.package(release_id)
        self.assertGreater(self.work.server.cache.reclaim(), 0)
        self.work.reopen()
        self.assertEqual(self.package(release_id), before)
        self.assertEqual(self.work.server.cache.reclaim(), 0)

    def test_new_draft_and_reopen_never_change_issued_reel(self):
        front_asset = self.asset([2, 6], source='前卷')
        back_asset = self.asset([10, 14, 9, 9], source='后卷')
        cut = self.cut(
            [reel('F', front_asset, 0, 2), reel('B', back_asset, 0, 4)], [seam(1)]
        )
        revision = cut['revision_id']
        confirmation = self.confirm_all(revision, cut['total_frames'])
        release_id = self.release(revision, 0, confirmation)['release_id']
        issued = self.package(release_id)
        front_v2 = self.asset([4, 4], source='前卷新稿')
        child = self.cut(
            [reel('F', front_v2, 0, 2), reel('B', back_asset, 0, 4)], [seam(1)],
            parent=revision,
        )['revision_id']
        self.work.reopen()
        self.assertEqual(self.package(release_id), issued)
        self.assertEqual(decode_package(issued)['samples'], [2, 6])
        self.assertEqual(self.preview(child)['samples'], [4, 4, 6, 7, 9, 9])

    def test_unconfirmed_or_partial_reel_rejected(self):
        revision, _ = self._project()
        self.call('POST', '/releases',
                  {'revision_id': revision, 'reel_ordinal': 0}, 409)
        for invalid in ('confirm-999', None, 'confirm-x'):
            with self.subTest(invalid=invalid):
                self.call('POST', '/releases', {
                    'revision_id': revision, 'reel_ordinal': 0,
                    'confirmation_id': invalid,
                }, 409)
        self.assertEqual(self.work.count('packages'), 0)
        self.package(1, status=404)

    def test_reel_ordinal_validation(self):
        revision, confirmation = self._project()
        self.call('POST', '/releases', {
            'revision_id': revision, 'reel_ordinal': 9, 'confirmation_id': confirmation,
        }, 404)
        self.call('POST', '/releases', {
            'revision_id': revision, 'reel_ordinal': -1, 'confirmation_id': confirmation,
        }, 400)
        self.call('POST', '/releases', {
            'revision_id': 999, 'reel_ordinal': 0, 'confirmation_id': confirmation,
        }, 404)

    def test_confirmation_must_match_revision(self):
        revision, confirmation = self._project()
        other_asset = self.asset([1, 2])
        other = self.cut([reel('R', other_asset, 0, 2)])['revision_id']
        self.release(other, 0, confirmation, status=409)
        self.assertEqual(self.work.count('packages'), 0)
        self.assertEqual(self.release(revision, 0, confirmation)['revision_id'], revision)

    def test_reissue_is_idempotent(self):
        revision, confirmation = self._project()
        first = self.release(revision, 1, confirmation)
        second = self.release(revision, 1, confirmation)
        self.assertEqual(first['release_id'], second['release_id'])
        self.assertEqual(self.work.count('packages'), 1)

    def test_failed_issue_does_not_publish(self):
        revision, confirmation = self._project()
        old_release = self.release(revision, 0, confirmation)['release_id']
        before = self.package(old_release)
        with self.work.connection() as connection:
            connection.executescript('''
                CREATE TABLE test_commit_parent (id INTEGER PRIMARY KEY);
                CREATE TABLE test_commit_guard (
                    id INTEGER REFERENCES test_commit_parent(id) DEFERRABLE INITIALLY DEFERRED
                );
                CREATE TRIGGER test_reject_package_commit AFTER INSERT ON packages
                BEGIN
                    INSERT INTO test_commit_guard VALUES (NEW.release_id);
                END;
            ''')
        response = self.release(revision, 1, confirmation, status=500)
        self.assertNotIn('release_id', response)
        self.assertEqual(self.work.count('packages'), 1)
        self.assertEqual(self.package(old_release), before)

    def test_render_must_be_complete_for_release(self):
        revision, confirmation = self._project()
        self.work.server.cache.defer_once(revision, 2, 4)
        self.release(revision, 1, confirmation, status=503)
        self.assertEqual(self.work.count('packages'), 0)
        package = self.package(self.release(revision, 1, confirmation)['release_id'])
        self.assertEqual(decode_package(package)['samples'], [6, 6, 9, 9])

    def test_schema_reopen_keeps_sample_rate(self):
        self.work = self.enterContext(Workspace(sample_rate=11025))
        asset = self.asset([6, 0])
        revision = self.cut([reel('R', asset, 0, 2)])['revision_id']
        confirmation = self.confirm_all(revision, 2)
        release_id = self.release(revision, 0, confirmation)['release_id']
        package = self.package(release_id)
        with self.assertRaises(ValueError):
            initialize_workspace(self.work.database, 8000)
        self.work.reopen()
        self.assertEqual(decode_package(self.package(release_id))['sample_rate'], 11025)
        self.assertEqual(self.package(release_id), package)
