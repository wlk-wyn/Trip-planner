"""Offline proof of the optional retrieval head start and its escape paths."""
import asyncio
import json
import unittest
from datetime import date
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.models.schemas import TripPlan
from app.services.initial_retrieval import initial_retrieval_calls
from tests.test_travel_agent import REQUEST, POI, PLAN, FakeModel, make_agent


class InitialRetrievalTests(unittest.IsolatedAsyncioTestCase):
    def test_only_supported_simple_day_trips(self):
        self.assertEqual(initial_retrieval_calls(REQUEST)[0]['args'], {'keyword': '博物馆'})
        for updates in (
            {'travel_days': 2}, {'preferences': []}, {'preferences': ['美食']},
            {'preferences': ['历史文化', '自然风光']}, {'reference_mode': 'strict'},
            {'reference_content': '收藏攻略'}, {'reference_type': 'url'},
            {'reference_sources': [object()]}, {'reference_candidates': [object()]},
            {'free_text_input': '需要酒店住宿'},
            {'free_text_input': '想去西湖，最多两个景点'},
        ):
            with self.subTest(updates=updates):
                self.assertEqual(initial_retrieval_calls(REQUEST.model_copy(update=updates)), [])

    async def test_prefetch_tools_run_concurrently_before_one_model_call(self):
        entered = set()
        both = asyncio.Event()

        async def rendezvous(name, result):
            entered.add(name)
            if len(entered) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 2)
            return result

        poi = {**POI, 'poi_id': 'verified-museum'}

        async def search(*args):
            return await rendezvous('poi', [poi])

        async def weather(*args):
            return await rendezvous('weather', [])

        class RecordingModel(FakeModel):
            async def ainvoke(self, messages):
                self.seen = messages
                return await super().ainvoke(messages)

        request = REQUEST.model_copy(update={'start_date': date.today().isoformat(), 'end_date': date.today().isoformat()})
        plan = {'overall_suggestions': '参观展览', 'days': [{'date': request.start_date,
                'description': '博物馆', 'attractions': [{'poi_id': poi['poi_id'], 'visit_duration': 90}], 'meals': []}]}
        model = RecordingModel([AIMessage(content=json.dumps({'changed': True, 'plan': plan, 'reply': '已规划'}))])
        with patch('app.agents.travel_agent.search_pois', side_effect=search), \
             patch('app.agents.travel_agent.get_forecast', side_effect=weather):
            result, _, _, _ = await make_agent(model).run(request, prefetch=True)
        self.assertEqual(model.calls, 1)
        self.assertEqual(entered, {'poi', 'weather'})
        self.assertEqual(result.days[0].attractions[0].name, POI['name'])
        self.assertEqual(result.days[0].attractions[0].address, POI['address'])
        context = [m for m in model.seen if isinstance(m, HumanMessage) and m.content.startswith('应用预取结果')]
        self.assertEqual(len(context), 2)
        self.assertFalse(any(isinstance(m, ToolMessage) or isinstance(m, AIMessage) and m.tool_calls for m in model.seen))
        self.assertTrue(any(POI['name'] in m.content for m in context))

    async def test_failed_prefetch_allows_model_to_query_another_keyword(self):
        model = FakeModel([
            AIMessage(content='', tool_calls=[{'name': 'search_attractions', 'args': {'keyword': '西湖博物馆'}, 'id': 'supplement'}]),
            AIMessage(content=json.dumps({'changed': True, 'plan': PLAN, 'reply': '已规划'})),
        ])
        with patch('app.agents.travel_agent.search_pois', new=AsyncMock(side_effect=[RuntimeError('暂时不可用'), [POI]])) as search, \
             patch('app.agents.travel_agent.get_forecast', new=AsyncMock(return_value=[])):
            result, _, _, _ = await make_agent(model).run(REQUEST, prefetch=True)
        self.assertEqual(search.await_count, 2)
        self.assertEqual(result.days[0].attractions[0].name, POI['name'])

    async def test_revision_does_not_prefetch(self):
        model = FakeModel([AIMessage(content=json.dumps({'changed': False, 'reply': '保留原行程'}))])
        with patch('app.agents.travel_agent.search_pois', new=AsyncMock()) as search:
            await make_agent(model).run(REQUEST, TripPlan(**PLAN), '有哪些建议？', prefetch=True)
        search.assert_not_awaited()

    async def test_cancellation_propagates(self):
        with patch('app.agents.travel_agent.search_pois', new=AsyncMock(side_effect=asyncio.CancelledError)), \
             patch('app.agents.travel_agent.get_forecast', new=AsyncMock(return_value=[])):
            with self.assertRaises(asyncio.CancelledError):
                await make_agent(FakeModel([])).run(REQUEST, prefetch=True)

    async def test_far_future_weather_does_not_query_provider(self):
        request = REQUEST.model_copy(update={'start_date': '2099-01-01', 'end_date': '2099-01-01'})
        plan = json.loads(json.dumps(PLAN))
        plan['start_date'] = plan['end_date'] = plan['days'][0]['date'] = request.start_date
        model = FakeModel([AIMessage(content=json.dumps({'changed': True, 'plan': plan, 'reply': '已规划'}))])
        with patch('app.agents.travel_agent.search_pois', new=AsyncMock(return_value=[POI])), \
             patch('app.agents.travel_agent.get_forecast', new=AsyncMock()) as forecast:
            await make_agent(model).run(request, prefetch=True)
        forecast.assert_not_awaited()
