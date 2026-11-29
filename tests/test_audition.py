from tests.support import HTTPCase, reel, seam


class TestTransport(HTTPCase):
    def _revision(self, samples):
        asset = self.asset(samples)
        return self.cut([reel('R', asset, 0, len(samples))])['revision_id']

    def test_seek_does_not_confirm_skipped_content(self):
        revision = self._revision([10, 20, 30])
        audition = self.audition(revision)['audition_id']
        self.assertEqual(self.transport(audition, 'advance', frames=1)['samples'], [10])
        seek = self.transport(audition, 'seek', position=2)
        self.assertEqual(seek['samples'], [])
        self.assertEqual(seek['heard'], [[0, 1]])
        final = self.transport(audition, 'advance', frames=1)
        self.assertEqual(final['samples'], [30])
        self.assertEqual(final['pending'], [[1, 2]])
        self.confirm(audition, status=409)
        self.transport(audition, 'seek', position=1)
        self.assertEqual(self.transport(audition, 'advance', frames=1)['samples'], [20])
        self.assertEqual(self.confirm(audition)['revision_id'], revision)

    def test_transport_bounds(self):
        revision = self._revision([10, 20, 30])
        audition = self.audition(revision)['audition_id']
        self.transport(audition, 'advance', frames=1)
        stopped = self.transport(audition, 'pause')
        self.assertTrue(stopped['paused'])
        self.assertEqual(stopped['output_window'], [1, 1])
        self.assertEqual(stopped['samples'], [])
        for op, fields in (
            ('seek', {'position': -1}), ('seek', {'position': 4}), ('seek', {'position': False}),
            ('seek', {}), ('advance', {'frames': 0}), ('advance', {'frames': -2}),
            ('advance', {'frames': 1.5}), ('advance', {'frames': True}), ('advance', {'frames': None}),
            ('pause', {'frames': 1}), ('unknown', {}),
        ):
            with self.subTest(op=op, fields=fields):
                self.transport(audition, op, status=400, **fields)
        resumed = self.transport(audition, 'advance', frames=99)
        self.assertFalse(resumed['paused'])
        self.assertEqual((resumed['samples'], resumed['position']), ([20, 30], 3))
        self.call('POST', '/auditions', {'revision_id': 99}, 404)
        self.transport(99, 'pause', status=404)
        self.confirm(99, status=404)

    def test_session_isolation(self):
        revision = self._revision([4, 5])
        first = self.audition(revision)['audition_id']
        second = self.audition(revision)['audition_id']
        self.transport(first, 'advance', frames=1)
        self.transport(second, 'seek', position=1)
        self.transport(second, 'advance', frames=1)
        self.confirm(first, status=409)
        self.confirm(second, status=409)
        self.transport(first, 'advance', frames=1)
        confirmation = self.confirm(first)
        self.assertEqual(self.confirm(first), confirmation)
        self.confirm(second, status=409)
        self.assertEqual(self.work.count('confirmations'), 1)

    def test_real_silence_is_heard(self):
        revision = self._revision([0, 0])
        genuine = self.audition(revision)['audition_id']
        result = self.transport(genuine, 'advance', frames=2)
        self.assertEqual((result['samples'], result['heard']), ([0, 0], [[0, 2]]))
        self.confirm(genuine)


class TestZeroFill(HTTPCase):
    def _seamed(self):
        front = self.asset([1, 1, 2, 6], source='前卷')
        back = self.asset([10, 14, 9, 9], source='后卷')
        cut = self.cut(
            [reel('F', front, 0, 4), reel('B', back, 0, 4)], [seam(1)]
        )
        return cut['revision_id']

    def test_zero_filled_trial_cannot_be_signed(self):
        revision = self._seamed()
        audition = self.audition(revision)['audition_id']
        self.work.server.cache.defer_once(revision, 2, 4)
        self.transport(audition, 'seek', position=4)
        trial = self.transport(audition, 'advance', frames=4)
        self.assertEqual(trial['samples'], [0, 0, 9, 9])
        self.assertEqual(trial['heard'], [[6, 8]])
        self.assertEqual(trial['padded_windows'], [[4, 6]])
        self.assertEqual(trial['pending'], [[0, 6]])
        self.confirm(audition, status=409)

    def test_backfill_after_reopen_clears_padded_section(self):
        revision = self._seamed()
        audition = self.audition(revision)['audition_id']
        self.work.server.cache.defer_once(revision, 2, 4)
        self.transport(audition, 'seek', position=4)
        trial = self.transport(audition, 'advance', frames=4)
        self.assertEqual(trial['padded_windows'], [[4, 6]])
        self.work.reopen()
        self.transport(audition, 'seek', position=0)
        backfilled = self.transport(audition, 'advance', frames=6)
        self.assertEqual(backfilled['samples'], [1, 1, 2, 6, 6, 6])
        self.assertEqual(backfilled['padded_windows'], [])
        self.assertEqual(backfilled['heard'], [[0, 8]])
        self.transport(audition, 'seek', position=6)
        self.transport(audition, 'advance', frames=2)
        self.assertEqual(self.confirm(audition)['revision_id'], revision)

    def test_missing_reference_block_zero_fills_dependent_seam_beats(self):
        # 块长 2：前末块 [2,4) 是接缝参考；它缺失时，接缝块 [4,6) 本身可用，
        # 但两拍仍须补零，而不是用残留/猜测数据去响。
        revision = self._seamed()
        self.work.server.cache.defer_once(revision, 2, 4)
        audition = self.audition(revision)['audition_id']
        whole = self.transport(audition, 'advance', frames=8)
        self.assertEqual(whole['samples'], [1, 1, 0, 0, 0, 0, 9, 9])
        self.assertEqual(whole['padded_windows'], [[2, 6]])
        self.confirm(audition, status=409)
        # 后补后整轨恢复为真实去响输出。
        self.work.reopen()
        fresh = self.audition(revision)['audition_id']
        healed = self.transport(fresh, 'advance', frames=8)
        self.assertEqual(healed['samples'], [1, 1, 2, 6, 6, 6, 9, 9])
        self.assertEqual(healed['padded_windows'], [])
        self.confirm(fresh)

    def test_preview_and_confirm_reject_padded_seam(self):
        revision = self._seamed()
        audition = self.audition(revision)['audition_id']
        self.work.server.cache.defer_once(revision, 2, 4)
        self.preview(revision, status=503)
        # The one-shot unavailable marker was consumed by the preview; arm it
        # again for the audition trial.
        self.work.server.cache.defer_once(revision, 2, 4)
        self.transport(audition, 'seek', position=4)
        trial = self.transport(audition, 'advance', frames=4)
        self.assertEqual(trial['padded_windows'], [[4, 6]])
        self.confirm(audition, status=409)

    def test_temporary_blocks_only_cover_current_audition_range(self):
        revision = self._seamed()
        audition = self.audition(revision)['audition_id']
        self.transport(audition, 'advance', frames=2)
        first_count = self.work.server.cache.reclaim()
        self.assertGreaterEqual(first_count, 1)
        self.assertEqual(self.work.server.cache.reclaim(), 0)
        # No whole-reel render cache: a fresh range rebuilds its own blocks.
        later = self.transport(audition, 'advance', frames=6)
        self.assertEqual(later['samples'], [2, 6, 6, 6, 9, 9])
        self.assertGreater(self.work.server.cache.reclaim(), 0)


class TestComparison(HTTPCase):
    def _confirmed(self, reels, seams=None, project='film', parent=None):
        cut = self.cut(reels, seams, parent=parent, project=project)
        revision = cut['revision_id']
        audition = self.audition(revision)['audition_id']
        self.transport(audition, 'advance', frames=cut['total_frames'])
        self.confirm(audition)
        return revision

    def test_front_tail_replacement_invalidates_seam_even_when_value_matches(self):
        front_v1 = self.asset([2, 6])
        front_v2 = self.asset([4, 4])
        back = self.asset([10, 14, 9, 9])
        v1 = self._confirmed(
            [reel('F', front_v1, 0, 2), reel('B', back, 0, 4)], [seam(1)]
        )
        v2 = self.cut(
            [reel('F', front_v2, 0, 2), reel('B', back, 0, 4)], [seam(1)], parent=v1
        )['revision_id']
        self.assertEqual(self.preview(v2)['samples'], [4, 4, 6, 7, 9, 9])
        state = self.audition(v2, compare=v1)
        self.assertEqual(state['heard'], [[4, 6]])
        self.assertEqual(state['pending'], [[0, 4]])
        reasons = {(tuple(item['window']), item['reason']) for item in state['invalidations']}
        self.assertIn(((2, 3), 'seam-source-changed'), reasons)
        self.assertIn(((3, 4), 'playback-value-changed'), reasons)
        self.assertIn(((0, 2), 'new-frame-instance'), reasons)

    def test_inserted_same_value_frame_must_be_reheard(self):
        original_asset = self.asset([5, 7, 9])
        inserted_asset = self.asset([5])
        v1 = self._confirmed([reel('R', original_asset, 0, 3)])
        v2 = self.cut(
            [reel('R', original_asset, 0, 3), reel('NEW', inserted_asset, 0, 1)], parent=v1
        )['revision_id']
        state = self.audition(v2, compare=v1)
        self.assertEqual(state['heard'], [[0, 3]])
        self.assertEqual(state['pending'], [[3, 4]])
        self.assertEqual(
            state['invalidations'],
            [{'window': [3, 4], 'reason': 'new-frame-instance'}],
        )

    def test_equal_value_different_antecedent_not_transferred(self):
        front_v1 = self.asset([2, 6])
        front_v2 = self.asset([4, 4])
        back = self.asset([10, 14])
        v1 = self._confirmed(
            [reel('P', front_v1, 0, 2), reel('Q', back, 0, 2)], [seam(1)], project='g'
        )
        v2 = self.cut(
            [reel('P', front_v2, 0, 2), reel('Q', back, 0, 2)], [seam(1)],
            parent=v1, project='g',
        )['revision_id']
        state = self.audition(v2, compare=v1)
        self.assertEqual(state['heard'], [])
        self.assertEqual(state['pending'], [[0, 4]])
        invalidation = next(
            item for item in state['invalidations'] if item['window'] == [2, 3]
        )
        self.assertEqual(invalidation['reason'], 'seam-source-changed')

    def test_comparison_requires_confirmed_old_revision(self):
        asset = self.asset([1, 2])
        v1 = self.cut([reel('R', asset, 0, 2)])['revision_id']
        self.audition(v1)
        self.call('POST', '/auditions',
                  {'revision_id': v1, 'compare_revision_id': 999}, 404)
        self.call('POST', '/auditions',
                  {'revision_id': v1, 'compare_revision_id': v1}, 404)

    def test_reorder_keeps_values_but_breaks_continuity_and_seam_sources(self):
        first = self.asset([2, 3])
        second = self.asset([6, 7])
        v1 = self._confirmed([reel('A', first, 0, 2), reel('B', second, 0, 2)])
        v2 = self.cut(
            [reel('B', second, 0, 2), reel('A', first, 0, 2)], parent=v1
        )['revision_id']
        state = self.audition(v2, compare=v1)
        # 位置 2 是旧连续序列的断裂点，须复听；其后同实例同值帧另起转用
        self.assertEqual(state['heard'], [[0, 2], [3, 4]])
        self.assertEqual(state['pending'], [[2, 3]])
        self.assertEqual(
            state['invalidations'],
            [{'window': [2, 3], 'reason': 'range-no-longer-continuous'}],
        )
