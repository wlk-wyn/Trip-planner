"""Offline, allowlisted summaries of the repository's public demo observations."""
import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re
from .observation_context import file_digest, utc_stamp

PUBLIC_CASES = Path(__file__).with_name('demo_cases.json')
PUBLIC_SUITES = {'demo': PUBLIC_CASES, 'latency': Path(__file__).with_name('latency_cases.json')}
NUMBERS = ('seconds', 'first_progress_seconds', 'first_preview_seconds', 'first_schedule_seconds', 'model_calls', 'prompt_tokens', 'completion_tokens',
           'model_seconds', 'rule_errors', 'rule_warnings', 'nested_attraction_groups')
FLAGS = ('schedule_passed', 'reference_checks_passed', 'official_hours_verified', 'booking_availability_verified')
COUNTS = set(NUMBERS) - {'seconds', 'first_progress_seconds', 'first_preview_seconds', 'first_schedule_seconds', 'model_seconds'}
EVENTS = {f'amap_{kind}_{metric}' for kind in ('metadata', 'poi', 'route')
          for metric in ('http_attempts', 'http_seconds', 'permit_wait_seconds')}
EVENTS |= {'route_memory_hits', 'route_disk_hits', 'route_shared_joins', 'amap_metadata_shared_joins'}
EVENTS |= {'meal_repair_search_contexts', 'meal_repair_reason_hours', 'meal_repair_reason_missing_route',
           'meal_repair_reason_timing', 'meal_repair_search_failures', 'meal_repair_proposals_checked', 'meal_repair_accepted'}
PACKAGES = {'openai', 'langgraph', 'langchain-core', 'langchain-openai', 'langchain-mcp-adapters',
            'fastapi', 'uvicorn', 'pydantic', 'httpx', 'aiohttp', 'fastmcp', 'mcp', 'ortools',
            'langgraph-checkpoint-sqlite', 'uv', 'python-dotenv', 'pydantic-settings'}


def number(value, *, integer=False):
    if value is None:
        return None
    if (type(value) not in (int, float) or value < 0 or value > 2**63-1
            or (isinstance(value, float) and not math.isfinite(value)) or (integer and type(value) is not int)):
        raise ValueError('Invalid numeric observation')
    return value


def flag(value):
    if value is not None and type(value) is not bool:
        raise ValueError('Invalid boolean observation')
    return value


def route_counts(value):
    if value is None:
        return None
    match = re.fullmatch(r'(\d+)/(\d+)', value) if isinstance(value, str) else None
    if not match or int(match[1]) > int(match[2]):
        raise ValueError('Invalid verified/total route observation')
    return {'verified': int(match[1]), 'total': int(match[2])}


def _hash(value, length=64):
    return value if isinstance(value, str) and re.fullmatch(r'[0-9a-f]{' + str(length) + r'}', value) else None


def _stamp(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(timezone.utc).isoformat() if parsed.tzinfo else None
    except (TypeError, ValueError):
        return None


def public_context(context):
    if not isinstance(context, dict) or context.get('schema_version') != 1:
        return None
    source = context.get('backend_source') if isinstance(context.get('backend_source'), dict) else {}
    runtime = context.get('runtime') if isinstance(context.get('runtime'), dict) else {}
    dependencies = context.get('dependencies') if isinstance(context.get('dependencies'), dict) else {}
    return {'git_revision': _hash(context.get('git_revision'), 40),
            'fast_multiday_enabled': flag(context.get('fast_multiday_enabled')),
            'fast_day_trips_enabled': flag(context.get('fast_day_trips_enabled')),
            'source_dirty': flag(context.get('source_dirty')),
            'backend_source_sha256': _hash(source.get('sha256')),
            'backend_source_algorithm': source.get('algorithm') if source.get('algorithm') == 'sha256-path-lf-v1' else None,
            'source_matches_at_finish': flag(context.get('source_matches_at_finish')),
            'case_file_sha256': _hash(context.get('case_file_sha256')),
            'started_at': _stamp(context.get('started_at')), 'finished_at': _stamp(context.get('finished_at')),
            'engine': context.get('engine') if context.get('engine') in ('agent', 'langgraph', 'helloagents') else None,
            'python': runtime.get('python') if re.fullmatch(r'\d+\.\d+\.\d+', str(runtime.get('python'))) else None,
            'system': runtime.get('system') if runtime.get('system') in ('Windows', 'Linux', 'Darwin') else None,
            'dependencies': {key: value for key, value in dependencies.items()
                             if key in PACKAGES and isinstance(value, str) and re.fullmatch(r'\d+(?:\.\d+){1,3}(?:(?:a|b|rc|post|dev)\d+)?', value)},
            'model_identity_included': False}


def _public_request(row, case):
    """IDs alone cannot turn a private/custom request into a public demo case."""
    request = row.get('case_request') or {}
    expected = {key: case[key] for key in ('city', 'start_date', 'transportation', 'accommodation', 'preferences',
                                          'party_size', 'room_count', 'budget_mode') if key in case}
    expected.update(travel_days=case['days'], free_text_input=case.get('free_text', ''),
                    end_date=(date.fromisoformat(case['start_date']) + timedelta(days=case['days']-1)).isoformat())
    if any(request.get(key) != value for key, value in expected.items()):
        raise ValueError('Observation does not match the public template')
    if any(request.get(key) for key in ('reference_content', 'reference_sources', 'reference_candidates')):
        raise ValueError('Custom references cannot be shared as public demo evidence')
    if row.get('case_expect') != case.get('expect', {}):
        raise ValueError('Observation criteria differ from the public template')


def summarize(sources, *, incomplete_usage_sources=(), public_cases=PUBLIC_CASES):
    cases = {row['id']: row for row in json.loads(Path(public_cases).read_text(encoding='utf-8'))}
    incomplete = {Path(path).resolve() for path in incomplete_usage_sources}
    paths = [Path(path) for path in sources]
    if incomplete - {path.resolve() for path in paths}:
        raise ValueError('Incomplete-usage annotations must refer to supplied sources')
    evidence, seen = [], set()
    for path in paths:
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest in seen:
            raise ValueError('Duplicate source report')
        seen.add(digest)
        report = json.loads(raw)
        if not isinstance(report, (dict, list)):
            raise ValueError('Unsupported report format')
        rows = report if isinstance(report, list) else report.get('rows', [])
        if not isinstance(rows, list) or not rows or not all(isinstance(row, dict) for row in rows):
            raise ValueError('Report contains no observations')
        observations = []
        for row in rows:
            case = cases.get(row.get('id'))
            if case is None:
                raise ValueError('Only approved public demo cases can be exported')
            _public_request(row, case)
            status = row.get('status')
            if status not in ('completed', 'failed', 'timeout', 'conflict', 'cancelled'):
                raise ValueError('Unsupported observation status')
            metrics = row.get('run_metrics') or {}
            events = row.get('provider_events') or metrics.get('events') or {}
            context = row.get('observation_context') if isinstance(report, list) else report.get('observation_context')
            observations.append({'case_id': row['id'], 'status': status,
                                 'cache_policy': row.get('cache_policy') if row.get('cache_policy') in (
                                     'isolated_cache_initial_wave', 'reuse_previous_wave_cache_not_guaranteed_hit',
                                     'reuse_existing_cache; cold/warm not classified') else None,
                                 'measurements': {key: number(row.get(key), integer=key in COUNTS) for key in NUMBERS},
                                 'checks': {key: flag(row.get(key)) for key in FLAGS},
                                 'routes': route_counts(row.get('routes')),
                                 'phases': {key: number(value) for key, value in (metrics.get('phases') or {}).items()
                                            if key in ('planning', 'pricing', 'saving')},
                                 'provider_events': {key: number(value) for key, value in events.items() if key in EVENTS},
                                 'planning_events': {key: number(value, integer=True) for key, value in events.items()
                                                     if key in {'agent_tool_rounds', 'agent_validation_failures', 'candidate_scope_pairs_shown', 'agent_prefetch_batches'}},
                                 'usage_coverage': 'known_incomplete' if path.resolve() in incomplete else 'instrumented_background_calls_only',
                                 'context': public_context(context)})
        limits = report.get('configured_limits') if isinstance(report, dict) else None
        limits = limits if isinstance(limits, dict) else {}
        evidence.append({'source_label': path.name if re.fullmatch(r'(?:load|run)[-0-9]+\.json', path.name) else 'report-' + digest[:12],
                         'source_sha256_raw_bytes': digest, 'observations': observations})
        evidence[-1]['configured_limits'] = {key: number(limits.get(key), integer=key == 'planning_max_running')
                                             for key in ('route_qps','poi_qps','metadata_qps','planning_max_running')}
    return {'schema_version': 1, 'generated_at': utc_stamp(), 'scope': 'public demo observations; not a production benchmark',
            'public_case_file_sha256': file_digest(public_cases),
            'limitations': ['Different generated plans and remote caches prevent causal speedup claims.',
                            'Reported tokens cover instrumented background calls, not browser work, SDK retries or a provider bill.',
                            'Missing historical context remains null; current model or revision is never backfilled.',
                            'Source digests support local verification; raw plans, prompts, endpoints, credentials and custom model names are excluded.',
                            'Reference checks do not verify official opening, ticket availability or bookings.'],
            'sources': evidence}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, action='append', required=True)
    parser.add_argument('--incomplete-usage-source', type=Path, action='append', default=[])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--suite', choices=tuple(PUBLIC_SUITES), default='demo')
    args = parser.parse_args()
    result = summarize(args.source, incomplete_usage_sources=args.incomplete_usage_source, public_cases=PUBLIC_SUITES[args.suite])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Never overwrite previously reviewed evidence by accident.
    with args.output.open('x', encoding='utf-8', newline='\n') as output:
        json.dump(result, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write('\n')
    print(f'Exported {sum(len(source["observations"]) for source in result["sources"])} public observations; no provider queries.')


if __name__ == '__main__':
    main()
