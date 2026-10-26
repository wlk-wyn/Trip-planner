"""Skip an unrequested day-trip hotel search without removing user choices."""
import json
import unittest
from unittest.mock import AsyncMock, patch
from langchain_core.messages import AIMessage
from app.services.lodging_policy import needs_lodging_search
from app.services.observability import usage_scope
from app.models.schemas import TripPlan, Hotel, Location
from test_travel_agent import REQUEST, PLAN, POI, FakeModel, make_agent


class LodgingPolicyTests(unittest.TestCase):
    def test_grade_does_not_imply_day_trip_stay_but_multi_day_keeps_search(self):
        for grade in ('经济型酒店','舒适型酒店','豪华酒店','民宿'):
            self.assertFalse(needs_lodging_search(REQUEST.model_copy(update={'accommodation':grade})))
        self.assertTrue(needs_lodging_search(REQUEST.model_copy(update={'travel_days':2})))

    def test_explicit_stay_existing_hotel_and_day_room_are_kept(self):
        for text in ('帮我推荐一家便宜酒店','从已经订好的酒店出发','晚上回酒店','需要钟点房休息','想在民宿住一晚','不住太贵的酒店','无需过夜，但需要日间房','Please find a hotel','Need accommodation after the tour','no hotel but need a day room'):
            with self.subTest(text=text):
                self.assertTrue(needs_lodging_search(REQUEST.model_copy(update={'free_text_input':text})))

    def test_explicit_no_stay_does_not_trigger_a_hotel_search(self):
        for text in ('一日游，不需要酒店','不用帮我找酒店','无需住宿','不要再推荐民宿','不用过夜',"I don't need a hotel",'no hotel','No accommodation needed'):
            with self.subTest(text=text):
                self.assertFalse(needs_lodging_search(REQUEST.model_copy(update={'free_text_input':text})))

    def test_strict_reference_and_untyped_required_choices_keep_lookup_available(self):
        from app.models.schemas import ReferenceCandidate
        self.assertTrue(needs_lodging_search(REQUEST.model_copy(update={'reference_mode':'strict','reference_content':'从酒店出发'})))
        self.assertFalse(needs_lodging_search(REQUEST.model_copy(update={'reference_content':'推荐酒店清单'})))
        self.assertTrue(needs_lodging_search(REQUEST.model_copy(update={'reference_candidates':[ReferenceCandidate(id='hotel',name='四季',priority='required')]})))


class LodgingToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_day_trip_keeps_hotel_lookup_and_does_not_replace_user_hotel(self):
        current=TripPlan.model_validate(PLAN)
        current.days[0].hotel=Hotel(name='已选住宿',address='合成地址',location=Location(longitude=120.15,latitude=30.24))
        model=FakeModel([
            AIMessage(content='',tool_calls=[{'name':'search_hotels','args':{'keyword':'附近酒店'},'id':'explicit'}]),
            AIMessage(content=json.dumps({'changed':False,'reply':'推荐供参考，保留当前住宿','plan':None},ensure_ascii=False)),
        ])
        agent=make_agent(model)
        with patch('app.agents.travel_agent.search_pois',new=AsyncMock(return_value=[])) as search:
            plan,_,changed,_=await agent.run(REQUEST,current_plan=current,user_message='附近酒店有什么推荐？')
        search.assert_awaited_once()
        self.assertFalse(changed)
        self.assertEqual(plan.days[0].hotel.name,'已选住宿')

    async def test_unneeded_hotel_tool_returns_a_clear_note_without_any_provider_request(self):
        agent=make_agent(FakeModel([]))
        with patch('app.agents.travel_agent.search_pois',new=AsyncMock()) as search, usage_scope() as usage:
            hotel=next(tool for tool in agent._tools(REQUEST,allow_hotels=False) if tool.name=='search_hotels')
            result=json.loads(await hotel.ainvoke({'keyword':'湖滨 酒店'}))
        search.assert_not_awaited()
        self.assertEqual(result['pois'],[])
        self.assertIn('未要求住宿',result['note'])
        self.assertEqual(usage['events']['unneeded_day_trip_hotel_queries_skipped'],1)

    async def test_model_can_recover_from_unneeded_hotel_tool_and_finish_day_trip(self):
        model=FakeModel([
            AIMessage(content='',tool_calls=[{'name':'search_hotels','args':{'keyword':'酒店'},'id':'unneeded'}]),
            AIMessage(content='',tool_calls=[{'name':'search_attractions','args':{'keyword':'博物馆'},'id':'places'}]),
            AIMessage(content=json.dumps({'changed':True,'reply':'一日游','plan':PLAN},ensure_ascii=False)),
        ])
        agent=make_agent(model)
        with patch('app.agents.travel_agent.search_pois',new=AsyncMock(return_value=[POI])) as search:
            plan,reply,changed,_=await agent.run(REQUEST)
        self.assertFalse(changed)  # A new plan is created, not an existing plan revised.
        self.assertIsNone(plan.days[0].hotel)
        self.assertEqual(search.await_count,1)
        self.assertEqual(search.await_args.args[1],'博物馆')
