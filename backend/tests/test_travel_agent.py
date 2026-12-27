"""Offline regression tests for the Agent's decision and grounding loop."""

import json
import unittest
from unittest.mock import AsyncMock, patch

from langchain_core.messages import AIMessage

from app.agents.langgraph_planner import LangGraphTripPlanner
from app.agents.travel_agent import TravelAgent, _check_places
from app.models.schemas import TripPlan, TripRequest


REQUEST = TripRequest(
    city="杭州", start_date="2026-10-03", end_date="2026-10-03", travel_days=1,
    transportation="公共交通", accommodation="酒店", preferences=["历史文化"],
)
POI = {"name": "西湖博物馆", "address": "南山路89号", "coordinates": [120.15, 30.24]}
PLAN = {
    "city": "杭州", "start_date": "2026-10-03", "end_date": "2026-10-03",
    "overall_suggestions": "参观已核实的博物馆。",
    "days": [{
        "date": "2026-10-03", "day_index": 0, "description": "西湖博物馆",
        "transportation": "公共交通", "accommodation": "酒店", "meals": [],
        "attractions": [{
            "name": POI["name"], "address": POI["address"],
            "location": {"longitude": 120.15, "latitude": 30.24},
            "visit_duration": 90, "description": "参观展览",
        }],
    }],
}


class DayTripOptionsTests(unittest.TestCase):
    def test_multiday_is_separate_and_preserves_constraints(self):
        from app.agents.travel_agent import _day_trip_options
        trip = REQUEST.model_copy(update=dict(travel_days=5, free_text_input='轻松逛杭州', budget_mode='deferred'))
        with patch.dict('os.environ', LLM_FAST_DAY_TRIPS='true', LLM_FAST_MULTIDAY_TRIPS='false'):
            self.assertFalse(_day_trip_options(trip, None, True))
        with patch.dict('os.environ', LLM_FAST_MULTIDAY_TRIPS='true'):
            self.assertTrue(_day_trip_options(trip, None, True))
            self.assertFalse(_day_trip_options(trip, PLAN, True))
            for change in [dict(travel_days=6), dict(budget_mode='active'), dict(reference_content='攻略'),
                           *[dict(free_text_input=t) for t in ('不想轻松', '轻松，第二天去西湖', '轻松，必去西湖', '普通行程', '轻松，9点集合')]]:
                self.assertFalse(_day_trip_options(trip.model_copy(update=change), None, True), change)

    def test_requires_opt_in_and_excludes_complex_requests(self):
        from app.agents.travel_agent import _day_trip_options
        with patch.dict('os.environ', LLM_FAST_DAY_TRIPS='false'):
            self.assertEqual(_day_trip_options(REQUEST, None, False), {})
        with patch.dict('os.environ', LLM_FAST_DAY_TRIPS='true'):
            self.assertEqual(_day_trip_options(REQUEST, None, False),
                             {'extra_body': {'thinking': {'type': 'disabled'}}})
            self.assertEqual(_day_trip_options(REQUEST, PLAN, False), {})
            self.assertEqual(_day_trip_options(REQUEST, None, True), {})
            for change in ({'travel_days': 2}, {'reference_content': '必去'}, {'reference_mode': 'strict'}):
                self.assertEqual(_day_trip_options(REQUEST.model_copy(update=change), None, False), {})


class FakeModel:
    def __init__(self, responses):
        self.responses = responses
        self.calls = 0

    def bind_tools(self, tools, **kwargs):
        return self

    async def ainvoke(self, messages):
        response = self.responses[self.calls]
        self.calls += 1
        return response


def make_agent(model):
    agent = TravelAgent.__new__(TravelAgent)
    agent.llm = model
    agent.planner = LangGraphTripPlanner.__new__(LangGraphTripPlanner)
    agent.planner._align_meals_to_route = AsyncMock()
    agent._check_schedule = AsyncMock()
    return agent


class TravelAgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_agent_can_choose_a_tool_and_ground_its_plan(self):
        model = FakeModel([
            AIMessage(content="", tool_calls=[{
                "name": "search_attractions", "args": {"keyword": "博物馆"}, "id": "call-1"
            }]),
            AIMessage(content=json.dumps({"changed": True, "reply": "行程已规划", "plan": PLAN}, ensure_ascii=False)),
        ])
        agent = make_agent(model)
        with patch("app.agents.travel_agent.search_pois", new=AsyncMock(return_value=[POI])) as search:
            result, reply, changed, actions = await agent.run(REQUEST)
        self.assertEqual(search.await_args.args[:2], ("杭州", "博物馆"))
        self.assertEqual(result.days[0].attractions[0].name, "西湖博物馆")
        self.assertEqual(reply, "行程已规划")
        self.assertIn("search_attractions", actions)
        self.assertFalse(changed)  # No existing plan was revised.

    async def test_question_does_not_change_current_plan(self):
        current = TripPlan(**PLAN)
        model = FakeModel([AIMessage(content=json.dumps({
            "changed": False, "reply": "第一天参观西湖博物馆。", "plan": None,
        }, ensure_ascii=False))])
        agent = make_agent(model)
        result, reply, changed, actions = await agent.run(REQUEST, current, "第一天做什么？")
        self.assertEqual(result, current)
        self.assertEqual(reply, "第一天参观西湖博物馆。")
        self.assertFalse(changed)
        self.assertEqual(actions, [])

    def test_new_places_without_evidence_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "未经地图查询核实"):
            _check_places(TripPlan(**PLAN), {
                "names": {"attractions": set(), "hotels": set(), "restaurants": set()}
            })


if __name__ == "__main__":
    unittest.main()
