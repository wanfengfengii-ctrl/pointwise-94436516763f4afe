from render.declick import declick_pair, floor_mean, saturate
from tests.support import HTTPCase, reel, seam


class TestDeclickMath(HTTPCase):
    def test_problem_example_pair(self):
        # 接缝前 [2,6]，后 [10,14] -> [6,6]
        self.assertEqual(declick_pair((10, 14), (2, 6)), (6, 6))

    def test_front_tail_replacement_keeps_first_beat_value_only(self):
        # 前末替为 [4,4]：第一拍仍为 6，第二拍变为 7
        self.assertEqual(declick_pair((10, 14), (4, 4)), (6, 7))

    def test_floor_mean_negative(self):
        self.assertEqual(floor_mean(-5, -2), -4)
        self.assertEqual(floor_mean(-1, 0), -1)
        self.assertEqual(floor_mean(3, 6), 4)

    def test_saturation(self):
        self.assertEqual(saturate(40000), 32767)
        self.assertEqual(saturate(-40000), -32768)

    def test_saturated_seam_pair(self):
        pair = declick_pair((32767, 32767), (-32768, -32768))
        self.assertEqual(pair, (32767, 32767))


class TestPreparation(HTTPCase):
    def _two_reels(self, front, back, marked=True):
        a = self.asset(front, source='前卷')
        b = self.asset(back, source='后卷')
        seams = [seam(1)] if marked else []
        return a, b, self.cut([reel('F', a, 0, len(front)), reel('B', b, 0, len(back))], seams)

    def test_declick_only_at_marked_seam(self):
        _, _, cut = self._two_reels([2, 6], [10, 14, 9, 9])
        revision = cut['revision_id']
        self.assertEqual(cut['total_frames'], 6)
        self.assertEqual(self.preview(revision)['samples'], [2, 6, 6, 6, 9, 9])
        payload = self.seams(revision)
        self.assertEqual(payload['seams'][0]['affected_window'], [2, 4])
        self.assertEqual(
            payload['seams'][0]['reference_frame_instance_ids'], ['F#1:0', 'F#1:1']
        )

    def test_unmarked_joint_keeps_original_pcm(self):
        _, _, cut = self._two_reels([2, 6], [10, 14, 9, 9], marked=False)
        self.assertEqual(self.preview(cut['revision_id'])['samples'], [2, 6, 10, 14, 9, 9])
        self.assertEqual(self.seams(cut['revision_id'])['seams'], [])

    def test_front_reel_renders_without_back_reel_file(self):
        a, b, cut = self._two_reels([2, 6], [10, 14])
        revision = cut['revision_id']
        self.assertEqual(self.preview(revision, '?start=0&end=2')['samples'], [2, 6])
        self.assertEqual(self.preview(revision, '?start=2&end=4')['samples'], [6, 6])

    def test_window_endpoints_half_open(self):
        _, _, cut = self._two_reels([2, 6], [10, 14, 9, 9])
        revision = cut['revision_id']
        self.assertEqual(self.preview(revision, '?start=2&end=3')['samples'], [6])
        self.assertEqual(self.preview(revision, '?start=4&end=4')['samples'], [])
        for query in ('?start=-1&end=1', '?start=0&end=99', '?start=3&end=1', '?start=x'):
            with self.subTest(query=query):
                self.preview(revision, query, status=400)
        self.preview(999, status=404)

    def test_asset_input(self):
        body = {'source': '卷一正片', 'sample_rate': 8000, 'samples': [0, 3]}
        asset = self.call('POST', '/assets', body, 201)
        self.assertEqual(asset, {'asset_id': asset['asset_id'], 'source': '卷一正片',
                                 'sample_rate': 8000, 'frames': 2})
        for overrides in (
            {'samples': []}, {'samples': [32768]}, {'samples': [-32769]},
            {'samples': [True]}, {'samples': [None]}, {'samples': [1.5]}, {'samples': ['1']},
            {'samples': None}, {'sample_rate': 44100}, {'sample_rate': True},
            {'sample_rate': None}, {'source': ''}, {'source': None},
        ):
            with self.subTest(overrides=overrides):
                self.call('POST', '/assets', body | overrides, 400)
        self.assertEqual(self.work.count('assets'), 1)

    def test_reel_validation(self):
        asset = self.asset([1, 2, 3])
        for bad_reels in (
            [], None,
            [reel('F', 999, 0, 1)],
            [{'reel_code': 'F', 'asset_id': asset, 'start': 1, 'end': 4}],
            [{'reel_code': 'F', 'asset_id': asset, 'start': 2, 'end': 2}],
            [{'reel_code': '', 'asset_id': asset, 'start': 0, 'end': 1}],
            [reel('F', asset, 0, 1), reel('F', asset, 1, 2)],
        ):
            with self.subTest(bad_reels=bad_reels):
                self.call('POST', '/cuts', {'project_id': 'film', 'reels': bad_reels}, 400)
        for bad_seam in ([{'boundary': 0}], [{'boundary': 2}], [{'boundary': '1'}]):
            with self.subTest(bad_seam=bad_seam):
                self.call('POST', '/cuts', {
                    'project_id': 'film',
                    'reels': [reel('F', asset, 0, 2), reel('B', asset, 2, 3)],
                    'seams': bad_seam,
                }, 400)

    def test_seam_needs_two_beats_on_both_sides(self):
        short_front = self.asset([7])
        back = self.asset([10, 14])
        self.call('POST', '/cuts', {
            'project_id': 'film',
            'reels': [reel('F', short_front, 0, 1), reel('B', back, 0, 2)],
            'seams': [seam(1)],
        }, 400)

    def test_frozen_revisions_are_independent(self):
        first = self.asset([2, 3])
        second = self.asset([6, 7])
        original = self.cut([reel('A', first, 0, 2), reel('B', second, 0, 2)])
        update = self.cut(
            [reel('B', second, 0, 2), reel('A', first, 0, 2)],
            parent=original['revision_id'],
        )
        self.assertEqual(update['parent_revision_id'], original['revision_id'])
        self.assertEqual(self.preview(original['revision_id'])['samples'], [2, 3, 6, 7])
        self.assertEqual(self.preview(update['revision_id'])['samples'], [6, 7, 2, 3])

    def test_parent_scope(self):
        asset = self.asset([7, 8, 9, 10])
        original = self.cut([reel('R', asset, 0, 2)], project='north')
        self.call('POST', '/cuts', {
            'project_id': 'south', 'parent_revision_id': original['revision_id'],
            'reels': [reel('R', asset, 0, 2)],
        }, 409)
        self.call('POST', '/cuts', {
            'project_id': 'north', 'parent_revision_id': 999,
            'reels': [reel('R', asset, 0, 2)],
        }, 400)

    def test_repeated_source_instances_keep_distinct_identity(self):
        asset = self.asset([20, -20])
        cut = self.cut([reel('X', asset, 0, 2), reel('Y', asset, 0, 2)])
        reels = cut['reels']
        self.assertEqual([item['reel_code'] for item in reels], ['X', 'Y'])
        self.assertEqual([item['output_window'] for item in reels], [[0, 2], [2, 4]])
        self.assertEqual(len({item['reel_id'] for item in reels}), 2)
