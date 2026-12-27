"""Offline scorecard for one or more share_evidence exports."""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from statistics import median


def summarize(rows):
    completed = [row for row in rows if row['status'] == 'completed']
    metrics = [row['measurements'] for row in completed]

    def values(key):
        return sorted(m[key] for m in metrics if m.get(key) is not None)

    def ratio(key):
        flags = [row['checks'][key] for row in completed if row['checks'].get(key) is not None]
        return f'{sum(flags)}/{len(flags)}' if flags else '—'

    def mid(samples):
        return round(median(samples), 2) if samples else '—'

    times = values('seconds')
    tokens = [m['prompt_tokens'] + m['completion_tokens'] for row, m in zip(completed, metrics)
              if row.get('usage_coverage') == 'instrumented_background_calls_only'
              and m.get('prompt_tokens') is not None and m.get('completion_tokens') is not None]
    routes = [row['routes'] for row in completed if row.get('routes')
              and all(row['routes'].get(k) is not None for k in ('verified', 'total'))]
    total = sum(route['total'] for route in routes)
    return {
        '完成/尝试': f'{len(completed)}/{len(rows)}',
        '排程通过/已测': ratio('schedule_passed'),
        '参考检查通过/已测': ratio('reference_checks_passed'),
        '核实路段/已报': f"{sum(r['verified'] for r in routes)}/{total}" if total else '—',
        '首份时间表中位秒': mid(values('first_schedule_seconds')),
        '首份路线预览中位秒': mid(values('first_preview_seconds')),
        '首次进度中位秒': mid(values('first_progress_seconds')),
        '耗时样本': len(times), '中位秒': mid(times),
        'P95秒': times[math.ceil(.95 * len(times)) - 1] if len(times) >= 20 else '—',
        '模型调用中位数': mid(values('model_calls')),
        'Token样本': len(tokens), 'Token中位数': mid(tokens),
    }


def scorecard(reports):
    groups = defaultdict(list)
    seen = set()
    for report in reports:
        if report.get('schema_version') != 1 or not report.get('public_case_file_sha256'):
            raise ValueError('请使用 share_evidence 导出的 v1 摘要')
        for source in report['sources']:
            digest = source['source_sha256_raw_bytes']
            if digest in seen:
                continue
            seen.add(digest)
            for row in source['observations']:
                context = row.get('context') or {}
                revision = context.get('git_revision')
                switches = ('fast_day_trips_enabled', 'fast_multiday_enabled')
                fast = '/'.join({True: '开', False: '关'}.get(context.get(k), '未知') for k in switches)
                key = (report['public_case_file_sha256'], row['case_id'], row['cache_policy'] or '未知',
                       revision or '未知-' + digest, fast)
                groups[key].append(row)
    yield '| 案例集 | 案例 | 缓存策略 | 版本 | 加速配置（单日/多日） | ' + ' | '.join(summarize([])) + ' |'
    yield '| --- ' * (5 + len(summarize([]))) + '|'
    for (suite, case, cache, revision, fast), rows in sorted(groups.items()):
        cells = [suite[:8], case, cache, revision[:12], fast, *summarize(rows).values()]
        yield '| ' + ' | '.join(map(str, cells)) + ' |'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reports', nargs='+', type=Path)
    args = parser.parse_args()
    for line in scorecard(json.loads(path.read_text(encoding='utf-8')) for path in args.reports):
        print(line)
