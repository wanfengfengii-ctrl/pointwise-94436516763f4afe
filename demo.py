import json
from pathlib import Path

from tests.support import Workspace, decode_package, reel


def check(actual, expected):
    if actual != expected:
        raise AssertionError(f'expected {expected!r}, received {actual!r}')


def call(work, method, path, body=None, status=200):
    result_status, response = work.request(method, path, body)
    if result_status != status:
        raise AssertionError(f'{method} {path}: expected {status}, received {result_status}: {response}')
    return response


def listen_whole(work, revision_id):
    audition = call(work, 'POST', '/auditions', {'revision_id': revision_id}, 201)['audition_id']
    total = len(call(work, 'GET', f'/cuts/{revision_id}/preview')['samples'])
    call(work, 'POST', f'/auditions/{audition}/transport', {'op': 'advance', 'frames': total})
    return call(work, 'POST', f'/auditions/{audition}/confirm', {})['confirmation_id']


def main():
    sample = json.loads((Path(__file__).parent / 'examples' / 'restoration.json').read_text(encoding='utf-8'))
    rate = sample['sample_rate']
    report = {'case_id': 'v7.adjacent_reels_declick', 'steps': []}

    with Workspace(sample_rate=rate, block_frames=2) as work:
        front_v1 = call(work, 'POST', '/assets', {
            'source': sample['front_v1']['source'], 'sample_rate': rate,
            'samples': sample['front_v1']['samples'],
        }, 201)['asset_id']
        front_v2 = call(work, 'POST', '/assets', {
            'source': sample['front_v2']['source'], 'sample_rate': rate,
            'samples': sample['front_v2']['samples'],
        }, 201)['asset_id']
        back = call(work, 'POST', '/assets', {
            'source': sample['back']['source'], 'sample_rate': rate,
            'samples': sample['back']['samples'],
        }, 201)['asset_id']

        # 1. 冻结第一版：前卷 4 帧，接缝前两拍为 [2,6]，后卷首两拍 [10,14]。
        v1 = call(work, 'POST', '/cuts', {
            'project_id': sample['project_id'],
            'reels': [
                reel(sample['front_v1']['reel_code'], front_v1, 0, 4),
                reel(sample['back']['reel_code'], back, 0, 4),
            ],
            'seams': sample['seams'],
        }, 201)['revision_id']
        v1_preview = call(work, 'GET', f'/cuts/{v1}/preview')['samples']
        check(v1_preview, [1, 1, 2, 6, 6, 6, 9, 9])
        check(v1_preview[4:6], [6, 6])
        report['steps'].append({'step': 'v1_declick_two_beats', 'output': v1_preview[4:6]})

        # 2. 先听后卷；让前卷末端块 [2,4) 初次缺失，接缝两拍只能补零试放。
        work.server.cache.defer_once(v1, 2, 4)
        trial_audition = call(work, 'POST', '/auditions', {'revision_id': v1}, 201)['audition_id']
        call(work, 'POST', f'/auditions/{trial_audition}/transport',
             {'op': 'seek', 'position': 4})
        trial = call(work, 'POST', f'/auditions/{trial_audition}/transport',
                     {'op': 'advance', 'frames': 4})
        check(trial['samples'], [0, 0, 9, 9])
        check(trial['padded_windows'], [[4, 6]])
        call(work, 'POST', f'/auditions/{trial_audition}/confirm', {}, 409)
        report['steps'].append({
            'step': 'zero_filled_trial_not_signable',
            'samples': trial['samples'], 'padded_windows': trial['padded_windows'],
        })

        # 3. 重开（后补前卷边缘依据）：先消除补位截面待听，再完整审听签听。
        work.reopen()
        backfill = call(work, 'POST', f'/auditions/{trial_audition}/transport',
                        {'op': 'seek', 'position': 0})
        check(backfill['padded_windows'], [[4, 6]])
        healed = call(work, 'POST', f'/auditions/{trial_audition}/transport',
                      {'op': 'advance', 'frames': 8})
        check(healed['samples'], [1, 1, 2, 6, 6, 6, 9, 9])
        check(healed['padded_windows'], [])
        check(healed['pending'], [])
        v1_confirmation = call(work, 'POST', f'/auditions/{trial_audition}/confirm', {})[
            'confirmation_id'
        ]
        report['steps'].append({
            'step': 'reopen_backfill_clears_pending',
            'samples': healed['samples'], 'padded_windows': healed['padded_windows'],
        })

        # 4. 单独领取任一卷；两卷连续放等于整轨，后卷自带去响无需前卷文件。
        front_release = call(work, 'POST', '/releases', {
            'revision_id': v1, 'reel_ordinal': 0, 'confirmation_id': v1_confirmation,
        }, 201)['release_id']
        back_release = call(work, 'POST', '/releases', {
            'revision_id': v1, 'reel_ordinal': 1, 'confirmation_id': v1_confirmation,
        }, 201)['release_id']
        front_package = call(work, 'GET', f'/releases/{front_release}')
        back_package = call(work, 'GET', f'/releases/{back_release}')
        front_wav = decode_package(front_package)['samples']
        back_wav = decode_package(back_package)['samples']
        check(front_wav + back_wav, v1_preview)
        check(front_package['seam_sources'], [])
        check([beat['output_pcm'] for beat in back_package['seam_sources'][0]['beats']], [6, 6])
        report['steps'].append({
            'step': 'v1_single_reel_claims',
            'front_wav': front_wav, 'back_wav': back_wav,
            'continuous_equals_full_track': front_wav + back_wav == v1_preview,
        })

        # 5. 剪辑另冻新稿：前末替换为 [4,4]（同 reel_code、同后卷）。
        v2 = call(work, 'POST', '/cuts', {
            'project_id': sample['project_id'], 'parent_revision_id': v1,
            'reels': [
                reel(sample['front_v2']['reel_code'], front_v2, 0, 4),
                reel(sample['back']['reel_code'], back, 0, 4),
            ],
            'seams': sample['seams'],
        }, 201)['revision_id']
        v2_preview = call(work, 'GET', f'/cuts/{v2}/preview')['samples']
        check(v2_preview, [1, 1, 4, 4, 6, 7, 9, 9])
        check(v2_preview[4], 6)
        check(v2_preview[5], 7)
        report['steps'].append({
            'step': 'v2_front_tail_replaced',
            'first_beat_still_six': v2_preview[4],
            'second_beat_becomes_seven': v2_preview[5],
        })

        # 6. 审听员对照新旧两版：第一拍同值但接缝来源已改，旧听证不可转用。
        compared = call(work, 'POST', '/auditions',
                        {'revision_id': v2, 'compare_revision_id': v1}, 201)
        check(compared['heard'], [[6, 8]])
        check(compared['pending'], [[0, 6]])
        reasons = {tuple(item['window']): item['reason'] for item in compared['invalidations']}
        check(reasons[(4, 5)], 'seam-source-changed')
        check(reasons[(5, 6)], 'playback-value-changed')
        report['steps'].append({
            'step': 'v2_comparison_requires_rehearing',
            'heard': compared['heard'], 'pending': compared['pending'],
            'invalidations': compared['invalidations'],
        })

        # 7. 新稿完整复听并发行后卷。
        v2_confirmation = listen_whole(work, v2)
        v2_back_release = call(work, 'POST', '/releases', {
            'revision_id': v2, 'reel_ordinal': 1, 'confirmation_id': v2_confirmation,
        }, 201)['release_id']
        v2_back_package = call(work, 'GET', f'/releases/{v2_back_release}')
        check(decode_package(v2_back_package)['samples'], [6, 7, 9, 9])

        # 8. 换稿与重开不得改已发行卷；两版发行可对照。
        work.server.cache.reclaim()
        work.reopen()
        check(call(work, 'GET', f'/releases/{back_release}'), back_package)
        check(call(work, 'GET', f'/releases/{front_release}'), front_package)
        check(decode_package(call(work, 'GET', f'/releases/{back_release}'))['samples'],
              [6, 6, 9, 9])
        check(decode_package(call(work, 'GET', f'/releases/{v2_back_release}'))['samples'],
              [6, 7, 9, 9])
        report['steps'].append({
            'step': 'released_reels_immutable_across_draft_and_reopen',
            'v1_back_wav': [6, 6, 9, 9], 'v2_back_wav': [6, 7, 9, 9],
        })

    print('POINTWISE_SCENARIO ' + json.dumps(report, ensure_ascii=False, separators=(',', ':')))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
