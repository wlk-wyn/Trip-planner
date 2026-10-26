import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from app.services import planning_runs as jobs
from test_official_tickets import plan_for


class GenerationPricingTests(unittest.IsolatedAsyncioTestCase):
    async def test_generation_does_not_make_a_ticket_guessing_model_call(self):
        plan=plan_for()
        with patch('app.services.official_tickets.refresh_official_tickets',new=AsyncMock()) as official,patch('app.agents.langgraph_planner.get_langgraph_planner') as model:
            await jobs._estimate_tickets(plan,AsyncMock())
            official.assert_awaited_once_with(plan);model.assert_not_called()
        self.assertIsNone(plan.days[0].attractions[0].ticket_price)

    async def test_cancelled_generation_still_propagates_cancellation(self):
        with patch('app.services.official_tickets.refresh_official_tickets',new=AsyncMock(side_effect=asyncio.CancelledError)):
            with self.assertRaises(asyncio.CancelledError):await jobs._estimate_tickets(plan_for(),AsyncMock())

    async def test_slow_official_reference_does_not_hold_the_completed_route(self):
        cancelled=asyncio.Event()
        async def slow(_):
            try: await asyncio.Event().wait()
            finally: cancelled.set()
        with patch('app.services.official_tickets.refresh_official_tickets',side_effect=slow):
            await asyncio.wait_for(jobs._estimate_tickets(plan_for(),AsyncMock()),3)
        self.assertTrue(cancelled.is_set())
