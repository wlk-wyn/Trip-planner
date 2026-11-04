import unittest
import asyncio
import copy
import json
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from langchain_core.messages import AIMessage
from app.services.place_recommendations import recommend_places
from app.models.schemas import Location

POIS = [{"poi_id": "map-1", "name": "测试博物馆", "address": "测试路1号", "coordinates": [116.4,39.9], "category": "博物馆"}, {"poi_id": "map-2", "name": "已安排地点", "address": "测试路2号", "coordinates": [116.41,39.9], "category": "博物馆"}]

class PlaceRecommendationTests(unittest.IsolatedAsyncioTestCase):
    async def test_generated_reason_cannot_promote_prices_hours_or_reservations_to_facts(self):
        from app.services.observability import usage_scope
        row={**POIS[0],'open_hours':'09:00-17:00','avg_cost':60}
        before=copy.deepcopy(row)
        model=SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=json.dumps({'recommendations':[{'poi_id':'map-1','reason':'9:00开放，免费，无需预约；建议看展。'}]},ensure_ascii=False))))
        with patch('app.services.place_recommendations.search_pois',new=AsyncMock(return_value=[row])),usage_scope() as usage:
            result=await recommend_places('北京','attraction','想找免费场馆','第一天',None,[],model)
        reason=result[0]['reason']
        self.assertIn('建议看展',reason);self.assertIn('推断',reason)
        for claim in ['9:00','免费','无需预约']:self.assertNotIn(claim,reason)
        self.assertEqual(result[0]['open_hours'],'09:00-17:00')
        self.assertEqual(result[0]['estimated_cost'],60)
        self.assertEqual(row,before)
        self.assertIn('想找免费场馆',model.ainvoke.call_args.args[0][1].content)
        self.assertEqual(model.ainvoke.await_count,1)
        self.assertEqual(usage['events']['recommendation_reason_fields_rewritten'],1)

    async def test_pure_claims_get_neutral_candidate_guidance_without_an_extra_model_call(self):
        for reason in ['Free tickets, no reservations needed; open 24 hours.','票价¥60，已经预约成功','']:
            with self.subTest(reason=reason):
                model=SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=json.dumps({'recommendations':[{'poi_id':'map-1','reason':reason}]}))))
                with patch('app.services.place_recommendations.search_pois',new=AsyncMock(return_value=POIS)):
                    result=await recommend_places('北京','attraction','博物馆','',None,[],model)
                self.assertIn('请另行核实',result[0]['reason'])
                self.assertNotIn('时间线',result[0]['reason'])
                self.assertEqual(model.ainvoke.await_count,1)

    async def test_ordinary_interest_reason_is_preserved(self):
        model=SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content='{"recommendations":[{"poi_id":"map-1","reason":"按博物馆类别推断，适合人文主题备选。"}]}')))
        with patch('app.services.place_recommendations.search_pois',new=AsyncMock(return_value=POIS)):
            result=await recommend_places('北京','attraction','博物馆','',None,[],model)
        self.assertTrue(result[0]['reason'].endswith('按博物馆类别推断，适合人文主题备选。'))

    async def test_ranking_omits_images_without_losing_candidate_facts_or_mutating_sources(self):
        row={**POIS[0],'photos':['https://example.com/'+'x'*1000],'image_url':'https://example.com/large.jpg','avg_cost':0,'open_hours':'09:00-17:00','observed_at':'2026-11-04T00:00:00Z'}
        before=copy.deepcopy(row)
        model=SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content='{"recommendations":[{"poi_id":"map-1"}]}')))
        with patch('app.services.place_recommendations.search_pois',new=AsyncMock(return_value=[row])):
            result=await recommend_places('北京','attraction','博物馆','第一天',None,[],model)
        sent=json.loads(model.ainvoke.call_args.args[0][1].content)['candidates'][0]
        self.assertEqual(sent,{key:value for key,value in row.items() if key not in {'photos','image_url'}})
        self.assertEqual(result[0]['poi_id'],row['poi_id'])
        self.assertEqual(row,before)

    async def test_independent_searches_overlap_but_budget_and_merge_order_remain_deterministic(self):
        from test_travel_agent import FakeModel
        entered=set();both=asyncio.Event();second_done=asyncio.Event()
        async def search(city,keyword,*args,**kwargs):
            if keyword=='景点':return POIS
            entered.add(keyword)
            if len(entered)==2:both.set()
            await asyncio.wait_for(both.wait(),2)
            if keyword=='第一项':await second_done.wait()
            else:second_done.set()
            return [{'poi_id':'shared','name':keyword,'address':'合成地址','coordinates':[116.4,39.9],'photos':['https://example.com/image.jpg']}]
        class RecordingModel(FakeModel):
            async def ainvoke(self,messages):
                self.seen=list(messages)
                return await super().ainvoke(messages)
        calls=[{'name':'search_more','args':{'keyword':word,'nearby':False},'id':str(i)} for i,word in enumerate(['第一项','第二项','第三项'])]
        calls.insert(0,{'name':'search_more','args':{'keyword':[]},'id':'invalid'})
        model=RecordingModel([AIMessage(content='',tool_calls=calls),AIMessage(content='{"recommendations":[{"poi_id":"shared"}]}')])
        with patch('app.services.place_recommendations.search_pois',side_effect=search) as query:
            result=await recommend_places('北京','attraction','散步','第一天',None,[],model)
        self.assertEqual(entered,{'第一项','第二项'})
        self.assertEqual(query.await_count,3) # Initial retrieval plus two supplemental requests.
        self.assertEqual(result[0]['name'],'第二项')
        outputs=model.seen[-4:]
        self.assertEqual([m.tool_call_id for m in outputs],['invalid','0','1','2'])
        self.assertIn('参数无效',outputs[0].content)
        self.assertIn('预算已用尽',outputs[-1].content)
        self.assertTrue(all('photos' not in message.content for message in outputs))

    async def test_cancellation_drains_both_owned_searches(self):
        from test_travel_agent import FakeModel
        entered=set();finished=set();both=asyncio.Event()
        async def search(city,keyword,*args,**kwargs):
            if keyword=='景点':return POIS
            entered.add(keyword)
            if len(entered)==2:both.set()
            try:await asyncio.Event().wait()
            finally:finished.add(keyword)
        model=FakeModel([AIMessage(content='',tool_calls=[{'name':'search_more','args':{'keyword':word,'nearby':False},'id':word} for word in ['一','二']])])
        with patch('app.services.place_recommendations.search_pois',side_effect=search):
            task=asyncio.create_task(recommend_places('北京','attraction','散步','',None,[],model))
            try:
                await asyncio.wait_for(both.wait(),2)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):await task
                self.assertEqual(finished,entered)
            finally:
                task.cancel();await asyncio.gather(task,return_exceptions=True)

    async def test_ignores_invented_ids_and_preserves_map_identity(self):
        model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content='{"recommendations":[{"poi_id":"invented","reason":"假地点"},{"poi_id":"map-1","name":"假名","reason":"人文游览备选"},{"poi_id":"map-1"},{"poi_id":"map-2"}]}')))
        with patch("app.services.place_recommendations.search_pois", new=AsyncMock(return_value=POIS)) as query:
            result = await recommend_places("北京", "attraction", "喜欢博物馆", "第一天", None, ["已安排地点"], model)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["name"], "测试博物馆")
        self.assertEqual(result[0]["location"], {"longitude":116.4, "latitude":39.9})
        self.assertIsNone(result[0]["estimated_cost"])
        self.assertEqual(query.call_args.args[1], "博物馆")

    async def test_agent_can_refine_search_when_initial_candidates_do_not_match(self):
        from test_travel_agent import FakeModel
        park={"poi_id":"park","name":"附近公园","address":"公园路","coordinates":[116.42,39.9],"category":"公园"}
        model=FakeModel([AIMessage(content="",tool_calls=[dict(name="search_more",args={"keyword":"公园","nearby":False},id="search-1")]),AIMessage(content='{"recommendations":[{"poi_id":"park","reason":"按名称推断适合散步"}]}')])
        with patch("app.services.place_recommendations.search_pois",new=AsyncMock(side_effect=[POIS,[park]])) as query:
            result=await recommend_places("北京","attraction","不想逛博物馆，想散步","第一天",None,[],model)
        self.assertEqual(result[0]["poi_id"],"park")
        self.assertEqual(query.await_count,2)
        self.assertEqual(query.call_args.args[1],"公园")

    async def test_hotels_are_queried_near_anchor(self):
        model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content='{"recommendations":[{"poi_id":"map-1","reason":"位置可作为备选"}]}')))
        with patch("app.services.place_recommendations.search_nearby_restaurants", new=AsyncMock(return_value=POIS)) as query:
            result = await recommend_places("北京", "hotel", "近地铁", "第一天", Location(longitude=116.4,latitude=39.9), [], model)
        self.assertEqual(query.call_args.kwargs["category"], "100100")
        self.assertEqual(len(result), 1)

    async def test_no_map_results_do_not_call_model(self):
        model = SimpleNamespace(ainvoke=AsyncMock())
        with patch("app.services.place_recommendations.search_pois", new=AsyncMock(return_value=[])):
            self.assertEqual(await recommend_places("北京", "meal", "", "", None, [], model), [])
        model.ainvoke.assert_not_awaited()

    async def test_invalid_model_format_is_not_applied(self):
        model = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content="无法给出JSON")))
        with patch("app.services.place_recommendations.search_pois", new=AsyncMock(return_value=POIS)):
            with self.assertRaises(ValueError):
                await recommend_places("北京", "attraction", "", "", None, [], model)

    def test_hotel_ancillary_pois_are_not_offered_as_lodging(self):
        from app.services.amap_rest import hotel_candidates
        rows = [{"name": "王府井酒店"}, {"name": "王府井酒店-大堂"}, {"name": "北京饭店金色大厅"}, {"name": "王府井酒店停车场"}]
        self.assertEqual(hotel_candidates(rows), [{"name": "王府井酒店"}])
