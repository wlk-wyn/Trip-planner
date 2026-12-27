import unittest

from eval.scorecard import scorecard, summarize


def sample(seconds):
    return dict(case_id='demo', status='completed', cache_policy='cold',
                context={'git_revision': '1234'}, measurements={'seconds': seconds},
                checks={'schedule_passed': True})


class ScorecardTests(unittest.TestCase):
    def test_unknown_and_failed_are_not_successful_zeroes(self):
        row = sample(2)
        row.update(usage_coverage='known_incomplete')
        row['measurements'].update(prompt_tokens=1, completion_tokens=2)
        result = summarize([row, {'status': 'failed'}])
        self.assertEqual(result['完成/尝试'], '1/2')
        self.assertEqual(result['参考检查通过/已测'], '—')
        self.assertEqual(result['Token样本'], 0)
        self.assertEqual(result['中位秒'], 2)
        self.assertEqual(result['P95秒'], '—')

    def test_preview_is_distinct_from_progress_and_missing_is_unknown(self):
        row = sample(8)
        row['measurements'].update(first_progress_seconds=0.6, first_preview_seconds=3.25, first_schedule_seconds=5.8)
        result = summarize([row, sample(7)])
        self.assertEqual(result['首份时间表中位秒'], 5.8)
        self.assertEqual(result['首份路线预览中位秒'], 3.25)
        self.assertEqual(result['首次进度中位秒'], 0.6)
        self.assertEqual(summarize([sample(7)])['首份路线预览中位秒'], '—')

    def test_percentile_and_missing_times(self):
        result = summarize([sample(i) for i in range(1, 21)] + [sample(None)])
        self.assertEqual(result['中位秒'], 10.5)
        self.assertEqual(result['P95秒'], 19)

    def test_separate_cache_and_revision_and_deduplicate(self):
        rows = [sample(1), dict(sample(2), cache_policy='warm'), dict(sample(3), context=None)]
        for enabled in (True, False):
            row = sample(4)
            row['context']['fast_day_trips_enabled'] = enabled
            rows.append(row)
        multi = sample(5)
        multi['context']['fast_multiday_enabled'] = True
        rows.append(multi)
        report = dict(schema_version=1, public_case_file_sha256='suite',
                      sources=[dict(source_sha256_raw_bytes='abc', observations=rows)])
        lines = list(scorecard([report, report]))
        self.assertEqual(len(lines), 8)
        self.assertTrue(all('1/1' in line for line in lines[2:]))
