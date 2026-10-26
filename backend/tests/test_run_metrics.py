"""Recorded usage is evidence, never an inferred zero or a billing receipt."""
import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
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
