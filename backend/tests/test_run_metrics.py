"""Recorded usage is evidence, never an inferred zero or a billing receipt."""
import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.models.schemas import TripPlan
from app.services import planning_runs as jobs
from app.services.observability import call_model, usage_scope, usage_snapshot, phase_scope, record_event
from app.services.trip_repository import TripRepository
from app.services.run_leases import claim, owned_update, RunLeaseLost
from test_travel_agent import REQUEST, PLAN


def model(tokens=None, error=None):
    reply = SimpleNamespace(response_metadata={'token_usage': tokens} if tokens is not None else {}, usage_metadata={})
    return SimpleNamespace(ainvoke=AsyncMock(side_effect=error, return_value=reply))


class UsageTests(IsolatedAsyncioTestCase):
    async def test_complete_first_day_is_reported_before_later_days_arrive(self):
        from langchain_core.messages import AIMessageChunk
        report = AsyncMock()
        day = {'date': '2026-12-10', 'attractions': [{'poi_id': 'verified-a'}]}
        async def stream(_):
            yield AIMessageChunk(content='{"plan":{"days":[{"date":"2026-12-10","attractions":[')
            yield AIMessageChunk(content='{"poi_id":"verified-a"}')
            report.assert_not_awaited()
            yield AIMessageChunk(content=']}')
            report.assert_awaited_once_with(day)
            yield AIMessageChunk(content=',{"date":"2026-12-11"}]}}')
        reply = await call_model(SimpleNamespace(astream=stream), [], AsyncMock(), first_day=report)
        self.assertEqual(len(json.loads(reply.content)['plan']['days']), 2)
        report.assert_awaited_once()

    async def test_stream_reports_complete_days_once_across_split_keys(self):
        from langchain_core.messages import AIMessageChunk
        days = [{'date': str(i), 'attractions': [{'name': 'a} b'}]} for i in range(3)]
        text = json.dumps({'days': days})
        async def stream(_):
            for chunk in [text[:12], text[12:18], text[18:39], text[39:]]:
                yield AIMessageChunk(content=chunk)
        report = AsyncMock()
        stage = AsyncMock()
        reply = await call_model(SimpleNamespace(astream=stream), [], stage, day_ready=report)
        self.assertEqual(reply.content, text)
        self.assertEqual([c.args[0] for c in report.await_args_list], days)
        self.assertIn('第 3 天', stage.await_args.args[0])

    async def test_ticket_price_supplement_is_included_in_model_usage(self):
        from app.services.place_facts import estimate_ticket_prices
        plan=TripPlan.model_validate(PLAN)
        for day in plan.days:
            for place in day.attractions:
                place.cost_status='unknown'
                place.ticket_price=None
        reply=SimpleNamespace(content='{}', response_metadata={'token_usage':{'prompt_tokens':5,'completion_tokens':2}},usage_metadata={})
        llm=SimpleNamespace(ainvoke=AsyncMock(return_value=reply))
        with usage_scope():
            await estimate_ticket_prices(plan,llm)
            summary=usage_snapshot()['model']
        self.assertEqual(summary['calls'],1)
        self.assertEqual(summary['input_tokens'],5)

    async def test_missing_usage_is_unknown_but_explicit_zero_is_zero(self):
        with usage_scope():
            await call_model(model(), [])
            missing = usage_snapshot()['model']
        with usage_scope():
            await call_model(model({'prompt_tokens': 0, 'completion_tokens': 0}), [])
            zero = usage_snapshot()['model']
        self.assertIsNone(missing['input_tokens'])
        self.assertEqual(missing['input_tokens_reported_calls'], 0)
        self.assertEqual(zero['input_tokens'], 0)
        self.assertEqual(zero['output_tokens'], 0)
        self.assertIsNone(zero['cached_tokens'])

    async def test_partial_usage_preserves_known_subtotal_without_claiming_total(self):
        with usage_scope():
            await call_model(model({'prompt_tokens': 12, 'completion_tokens': 3}), [])
            await call_model(model(), [])
            summary = usage_snapshot()['model']
        self.assertEqual(summary['calls'], 2)
        self.assertIsNone(summary['input_tokens'])
        self.assertEqual(summary['reported_input_tokens'], 12)
        self.assertEqual(summary['input_tokens_reported_calls'], 1)

    async def test_failure_and_cancellation_are_counted_without_exposing_exception(self):
        for error in (RuntimeError('private-provider-url'), asyncio.CancelledError()):
            with usage_scope():
                with self.assertRaises(type(error)):
                    await call_model(model(error=error), [])
                summary = usage_snapshot()
            self.assertEqual(summary['model']['calls'], 1)
            self.assertEqual(summary['model']['failed_calls'], 1)
            self.assertEqual(summary['model']['in_flight'], 0)
            self.assertIsNone(summary['model']['input_tokens'])
            self.assertNotIn('private-provider-url', json.dumps(summary))

    async def test_scopes_isolate_jobs_and_merge_into_eval_parent_once(self):
        async def work(tokens):
            with usage_scope(merge_parent=True):
                await asyncio.sleep(0)
                await call_model(model({'prompt_tokens': tokens, 'completion_tokens': 0}), [])
                return usage_snapshot()
        with usage_scope() as parent:
            first, second = await asyncio.gather(work(3), work(7))
        self.assertEqual(first['model']['input_tokens'], 3)
        self.assertEqual(second['model']['input_tokens'], 7)
        self.assertEqual(parent['prompt'], 10)
        self.assertEqual(parent['calls'], 2)

    async def test_live_phase_and_inflight_calls_do_not_report_complete_tokens(self):
        entered, finish = asyncio.Event(), asyncio.Event()
        async def pending(*args):
            entered.set()
            await finish.wait()
            return SimpleNamespace(response_metadata={}, usage_metadata={})
        with usage_scope():
            with phase_scope('planning'):
                task = asyncio.create_task(call_model(SimpleNamespace(ainvoke=pending), []))
                await entered.wait()
                live = usage_snapshot()
                self.assertEqual(live['model']['in_flight'], 1)
                self.assertIsNone(live['model']['input_tokens'])
                self.assertIn('planning', live['phases'])
                finish.set()
                await task
            self.assertGreaterEqual(usage_snapshot()['phases']['planning'], live['phases']['planning'])

    async def test_invalid_counts_and_unsafe_events_do_not_become_usage(self):
        with usage_scope():
            await call_model(model({'prompt_tokens': True, 'completion_tokens': -1}), [])
            record_event('https://private.invalid/key', 1)
            record_event('route_memory_hits', float('nan'))
            record_event('route_memory_hits', 2)
            summary = usage_snapshot()
        self.assertIsNone(summary['model']['input_tokens'])
        self.assertIsNone(summary['model']['output_tokens'])
        self.assertEqual(summary['events'], {'route_memory_hits': 2})


class DurableUsageTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = TripRepository(Path(self.temp.name) / 'trips.sqlite3')
        self.owner = str(uuid4())

    async def asyncTearDown(self):
        await jobs.shutdown_runs()
        self.temp.cleanup()

    def queue(self):
        with patch.object(jobs, 'launch'):
            return jobs.start_create_run(self.repo, self.owner, REQUEST.model_dump(), str(uuid4()))['id']

    async def test_completed_metrics_persist_without_changing_trip_data(self):
        async def generate(*args):
            await call_model(model({'prompt_tokens': 10, 'completion_tokens': 2}), [])
            record_event('route_memory_hits', 4)
            return TripPlan.model_validate(PLAN)
        id = self.queue()
        with patch.object(jobs, '_generate', side_effect=generate), patch.object(jobs, '_estimate_tickets', new=AsyncMock()):
            await jobs.execute(self.repo, self.owner, id)
        run = jobs.read_run(TripRepository(self.repo.path), self.owner, id)
        self.assertEqual(run['status'], 'succeeded')
        self.assertEqual(run['metrics']['model']['input_tokens'], 10)
        self.assertEqual(run['metrics']['events']['route_memory_hits'], 4)
        self.assertEqual(run['metrics']['attempt'], 1)
        self.assertIn('saving', run['metrics']['phases'])
        self.assertEqual(run['result']['version'], 1)
        self.assertNotIn('metrics', run['result']['plan'])
        with self.assertRaises(KeyError):
            jobs.read_run(self.repo, 'another-owner', id)

    async def test_failed_call_keeps_usage_and_does_not_create_trip(self):
        async def generate(*args):
            await call_model(model(error=RuntimeError('synthetic failure')), [])
        id = self.queue()
        with patch.object(jobs, '_generate', side_effect=generate):
            await jobs.execute(self.repo, self.owner, id)
        run = jobs.read_run(self.repo, self.owner, id)
        self.assertEqual(run['status'], 'failed')
        self.assertEqual(run['metrics']['model']['failed_calls'], 1)
        self.assertIsNone(run['metrics']['model']['input_tokens'])
        self.assertEqual(self.repo.list(self.owner), [])

    async def test_eval_report_keeps_unreported_usage_unknown(self):
        from eval.run_eval import run_one
        async def generate(*args):
            await call_model(model(), [])
            return TripPlan.model_validate(PLAN)
        with patch.object(jobs, '_generate', side_effect=generate), patch.object(jobs, '_estimate_tickets', new=AsyncMock()):
            report = await run_one({'id':'offline-usage', 'city':REQUEST.city, 'days':1}, 1, 5, self.repo, self.owner)
        self.assertEqual(report['model_calls'], 1)
        self.assertIsNone(report['prompt_tokens'])
        self.assertIsNone(report['completion_tokens'])
        self.assertIsNone(report['cache_hit_rate'])
        self.assertEqual(report['usage_reported_calls'], 0)
        self.assertIsNone(report['run_metrics']['model']['input_tokens'])

    async def test_legacy_runs_remain_unknown_and_stale_worker_cannot_write_metrics(self):
        id = self.queue()
        self.assertIsNone(jobs.read_run(self.repo, self.owner, id)['metrics'])
        token = claim(self.repo, self.owner, id, ttl=60, capacity=2, max_attempts=3)
        with self.assertRaises(RunLeaseLost):
            owned_update(self.repo, self.owner, id, 'wrong-token', {'metrics': '{}'})
        owned_update(self.repo, self.owner, id, token, {'metrics': '{"attempt":0,"model":{"calls":999}}'})
        self.assertIsNone(jobs.read_run(self.repo, self.owner, id)['metrics'])


class LiveUsageTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = TripRepository(Path(self.temp.name) / 'trips.sqlite3')
        self.owner = str(uuid4())
        self.entered, self.finish = asyncio.Event(), asyncio.Event()
        self.work = None
        self.patches = ExitStack()
        self.patches.enter_context(patch.object(jobs, 'METRICS_INTERVAL_SECONDS', .01))
        self.patches.enter_context(patch.object(jobs, '_estimate_tickets', new=AsyncMock()))

        async def pending(*args):
            self.entered.set()
            await self.finish.wait()
            return SimpleNamespace(response_metadata={'token_usage': {'prompt_tokens': 10, 'completion_tokens': 2}}, usage_metadata={})

        async def generate(request, run_id, progress):
            await progress('等待模型响应', 7, 10)
            await call_model(SimpleNamespace(ainvoke=pending), [])
            return TripPlan.model_validate(PLAN)

        self.patches.enter_context(patch.object(jobs, '_generate', side_effect=generate))
        with patch.object(jobs, 'launch'):
            self.id = jobs.start_create_run(self.repo, self.owner, REQUEST.model_dump(), str(uuid4()))['id']

    async def asyncTearDown(self):
        if self.work and not self.work.done():
            self.work.cancel()
        if self.work:
            await asyncio.gather(self.work, return_exceptions=True)
        self.patches.close()
        self.temp.cleanup()

    async def until(self, predicate):
        async with asyncio.timeout(3):
            while not predicate():
                await asyncio.sleep(.005)

    def read(self):
        return jobs.read_run(self.repo, self.owner, self.id)

    async def start(self):
        self.work = asyncio.create_task(jobs.execute(self.repo, self.owner, self.id))
        await asyncio.wait_for(self.entered.wait(), 3)

    async def test_long_call_publishes_live_counters_without_changing_stage_then_preserves_final_usage(self):
        await self.start()
        await self.until(lambda: (self.read().get('metrics') or {}).get('model', {}).get('in_flight') == 1)
        live = self.read()
        self.assertEqual(live['status'], 'running')
        self.assertEqual(live['stage'], '等待模型响应')
        self.assertEqual(live['queries'], 7)
        self.assertEqual(live['metrics']['model']['calls'], 1)
        self.assertIsNone(live['metrics']['model']['input_tokens'])
        self.assertGreater(live['metrics']['phases']['planning'], 0)
        first_seconds = live['metrics']['processing_seconds']
        await self.until(lambda: self.read()['metrics']['processing_seconds'] > first_seconds)
        self.finish.set()
        await asyncio.wait_for(self.work, 3)
        final = self.read()
        self.assertEqual(final['status'], 'succeeded')
        self.assertEqual(final['metrics']['model']['input_tokens'], 10)
        self.assertEqual(final['metrics']['model']['in_flight'], 0)
        self.assertFalse(any(t.get_name() == 'planning-metrics-publisher' for t in asyncio.all_tasks()))

    async def test_cancelled_row_cannot_be_overwritten_by_late_metrics_or_model(self):
        await self.start()
        await self.until(lambda: (self.read().get('metrics') or {}).get('model', {}).get('in_flight') == 1)
        jobs.cancel_run(self.repo, self.owner, self.id)
        cancelled = self.read()
        await self.until(lambda: not any(t.get_name() == 'planning-metrics-publisher' for t in asyncio.all_tasks()))
        self.assertEqual(self.read()['metrics'], cancelled['metrics'])
        self.finish.set()
        await asyncio.wait_for(self.work, 3)
        self.assertEqual(self.read()['status'], 'cancelled')
        self.assertEqual(self.repo.list(self.owner), [])

    async def test_metrics_write_failure_is_best_effort_and_does_not_fail_plan(self):
        original = jobs.owned_update
        failures = []

        def unavailable(repo, owner, run_id, token, values):
            if set(values) == {'metrics', 'updated_at'}:
                failures.append(True)
                raise OSError('private observation failure')
            return original(repo, owner, run_id, token, values)

        with patch.object(jobs, 'owned_update', side_effect=unavailable), self.assertLogs(jobs.logger, level='WARNING') as logs:
            await self.start()
            await self.until(lambda: bool(failures))
            self.finish.set()
            await asyncio.wait_for(self.work, 3)
        self.assertNotIn('private observation failure', str(logs.output))
        self.assertEqual(self.read()['status'], 'succeeded')
        self.assertEqual(self.read()['metrics']['model']['input_tokens'], 10)
