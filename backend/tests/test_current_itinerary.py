import unittest
import json
from unittest.mock import AsyncMock
from langchain_core.messages import AIMessage
from app.agents.travel_agent import TravelAgent
from app.services.current_itinerary import saved_places_answer
from app.services.schedule_validator import validate_schedule
from app.services.observability import usage_scope
from test_schedule import sample
from test_travel_agent import REQUEST,FakeModel,make_agent


class SavedPlacesTests(unittest.IsolatedAsyncioTestCase):
    async def test_followup_another_day_reuses_verified_clock_question(self):
        plan = sample(2)
        plan.days.append(sample(2).days[0].model_copy(update={'date':'2026-10-04','day_index':1}))
        await validate_schedule(plan, REQUEST, AsyncMock(return_value={'duration_minutes': 8}))
        agent = TravelAgent.__new__(TravelAgent)
        question = '第一天几点出发？'
        _, answer, _, _ = await agent.run(REQUEST, plan, question)
        history = [{'role':'user','content':question}, {'role':'assistant','content':answer}]
        with usage_scope() as usage:
            _, reply, changed, _ = await agent.run(REQUEST, plan, '那第二天呢？', history)
            self.assertIn('第 2 天', reply)
            self.assertFalse(changed)
            self.assertEqual(usage['calls'], 0)

    async def test_followup_duration_rechecks_saved_snapshot_and_revises_only_named_visit(self):
        agent = make_agent(FakeModel([]))
        plan = sample(2)
        await validate_schedule(plan, REQUEST, AsyncMock(return_value={'duration_minutes': 8}))
        question = '第一天西湖博物馆安排了多久？'
        _, answer, _, _ = await agent.run(REQUEST, plan, question)
        history = [{'role':'user','content':question}, {'role':'assistant','content':answer}]
        before = plan.model_dump()
        with usage_scope() as usage:
            revised, reply, changed, _ = await agent.run(REQUEST, plan, '那就改成45分钟吧', history)
            self.assertTrue(changed, reply)
            self.assertEqual(revised.days[0].attractions[0].visit_duration, 45)
            self.assertEqual(plan.model_dump(), before)
            self.assertEqual(usage['calls'], 0)
        history[-1]['content'] = '旧的回答'
        _, reply, changed, _ = await agent.run(REQUEST, plan, '改为30分钟', history)
        self.assertFalse(changed)
        self.assertIn('重新指定', reply)
        agent._check_schedule.assert_awaited_once()

    async def test_no_fast_edit_for_a_question_or_unrelated_turn(self):
        from app.services.current_itinerary import focused_followup
        history = [{'role':'user','content':'第一天西湖博物馆停留多久'}, {'role':'assistant','content':'旧的回答'}]
        for text in ('改成45分钟？', '改成45分钟并换家店', '不要改为45分钟'):
            self.assertIsNone(focused_followup(sample(2), text, REQUEST, history))
        self.assertIsNone(focused_followup(sample(2), '改为45分钟', REQUEST, []))

    async def test_focused_duration_and_clocks_use_saved_timeline(self):
        plan = sample(2)
        await validate_schedule(plan, REQUEST, AsyncMock(return_value={'duration_minutes': 8}))
        agent = TravelAgent.__new__(TravelAgent)
        for prompt in ('第一天几点出发？', '第1天几点结束？', '第1天，西湖博物馆安排了多久？'):
            result, reply, changed, _ = await agent.run(REQUEST, plan, prompt)
            self.assertIs(result, plan)
            self.assertFalse(changed)
            self.assertIn('第 1 天', reply)
        from app.services.current_itinerary import focused_request
        for prompt in ('第一天几点出发，帮我换家店', '第一天删除西湖博物馆？', '第二天移除西湖博物馆'):
            self.assertIsNone(focused_request(plan, prompt, REQUEST))

    async def test_exact_local_edits_only_validate_the_target_day(self):
        plan = sample(2)
        plan.days.append(sample(1).days[0].model_copy(update={'date':'2026-10-04','day_index':1}))
        before = plan.model_dump()
        agent = make_agent(FakeModel([]))
        for prompt in ('第1天，把西湖博物馆的停留时间改为45分钟', '把第一天的西湖博物馆改为45分钟', '第一天删除西湖博物馆'):
            with usage_scope() as usage:
                result, reply, changed, _ = await agent.run(REQUEST, plan, prompt)
                self.assertTrue(changed, reply)
                self.assertEqual(usage['calls'], 0)
            self.assertEqual(plan.model_dump(), before)
            self.assertEqual(result.days[1], plan.days[1])
            self.assertEqual(len(agent._check_schedule.await_args.args[0].days), 1)
            if '45' in prompt:
                self.assertEqual(result.days[0].attractions[0].visit_duration, 45)
            else:
                self.assertEqual(len(result.days[0].attractions), 1)

    async def test_locked_or_ambiguous_exact_edits_do_not_mutate(self):
        agent = make_agent(FakeModel([]))
        for kind in ('locked', 'duplicate', 'fixed'):
            plan = sample(2)
            a, b = plan.days[0].attractions
            if kind == 'locked':
                a.locked = True
            elif kind == 'duplicate':
                b.name = a.name
            else:
                a.fixed_start_time = '13:00'
            result, _, changed, _ = await agent.run(REQUEST, plan, '第一天移除西湖博物馆')
            self.assertIs(result, plan)
            self.assertFalse(changed)
        agent._check_schedule.assert_not_awaited()

    async def test_named_directions_follow_outbound_and_return_itinerary(self):
        from app.models.schemas import Hotel, Location
        plan = sample(2)
        day = plan.days[0]
        day.hotel = Hotel(name='湖边客栈', location=Location(longitude=120.1, latitude=30.2))
        day.attractions[-1].name = '雷峰塔景区'
        await validate_schedule(plan, REQUEST, AsyncMock(return_value={'duration_minutes': 8}))
        agent = TravelAgent.__new__(TravelAgent)
        before = plan.model_dump()
        with usage_scope() as usage:
            result, answer, changed, actions = await agent.run(REQUEST, plan, '请问第一天，从酒店到雷峰塔怎么走？')
            self.assertIn('依次途经西湖博物馆', answer)
            self.assertIn('交通合计约 16 分钟，不含中途停留', answer)
            self.assertIn('西湖博物馆 → 雷峰塔景区', answer)
            _, back, _, _ = await agent.run(REQUEST, plan, '从雷峰塔到住处怎么走')
            self.assertIn('雷峰塔景区 → 湖边客栈', back)
            self.assertNotIn('西湖博物馆', back)
            self.assertEqual((changed, actions, usage['calls']), (False, [], 0))
        self.assertEqual(result.model_dump(), before)

    async def test_named_directions_clarify_ambiguous_places_and_days(self):
        from app.services.current_itinerary import saved_directions_answer
        plan = sample(3)
        day = plan.days[0]
        day.attractions[1].name = '湖畔餐厅（东店）'
        day.attractions[2].name = '湖畔餐厅（西店）'
        def ask(text):
            return saved_directions_answer(plan, text, REQUEST, [])
        self.assertIn('湖畔餐厅（东店）、湖畔餐厅（西店）', ask('从西湖博物馆到湖畔餐厅怎么走'))
        plan.days.append(day.model_copy(deep=True, update={'day_index': 1}))
        self.assertIn('第 1 天、第 2 天', ask('从西湖博物馆到湖畔餐厅（西店）怎么走'))
        self.assertIn('重新校验', ask('第二天从西湖博物馆到湖畔餐厅（西店）怎么走'))
        self.assertIn('没有按这个方向', ask('第一天从湖畔餐厅（东店）到西湖博物馆怎么走'))
        for text in ('从西湖博物馆到机场怎么走', '从西湖博物馆到湖畔餐厅怎么走，帮我改成打车',
                     '从西湖博物馆到湖畔餐厅现在怎么走最快'):
            self.assertIsNone(ask(text), text)

    async def test_named_route_never_totals_unknown_or_obsolete_legs(self):
        from app.services.current_itinerary import saved_directions_answer
        plan = sample(3)
        await validate_schedule(plan, REQUEST, AsyncMock(side_effect=[{'duration_minutes': 8}, RuntimeError('offline')]))
        question = '从西湖博物馆到景点2怎么走'
        answer = saved_directions_answer(plan, question, REQUEST, [])
        self.assertIn('1 段交通耗时待核实', answer)
        self.assertIn('预计 8 分钟', answer)
        self.assertNotIn('交通合计', answer)
        plan.days[0].attractions[1].name = '新地点'
        self.assertIn('重新校验', saved_directions_answer(plan, question, REQUEST, []))

    async def test_followup_describes_saved_longest_segment_without_new_tools(self):
        plan = sample(3)
        await validate_schedule(plan, REQUEST, AsyncMock(side_effect=[
            {'duration_minutes': 5, 'distance_meters': 300},
            {'duration_minutes': 18, 'legs': [
                {'kind': 'walk', 'duration_minutes': 3, 'distance_meters': 200},
                {'kind': 'subway', 'line': '2号线', 'from_stop': '甲站', 'to_stop': '乙站', 'stops': 4}]}]))
        agent = TravelAgent.__new__(TravelAgent)
        question = '第1天路上要多久？'
        with usage_scope() as usage:
            _, summary, _, _ = await agent.run(REQUEST, plan, question)
            history = [{'role': 'user', 'content': question}, {'role': 'assistant', 'content': summary}]
            _, answer, changed, actions = await agent.run(REQUEST, plan, '这段怎么走？', history)
            self.assertIn('1. 步行，200 米，约 3 分钟', answer)
            self.assertIn('2. 2号线，甲站上车，4 站，乙站下车', answer)
            self.assertEqual((changed, actions, usage['calls']), (False, [], 0))
            _, explicit, _, _ = await agent.run(REQUEST, plan, '第一天第二段怎么换乘')
            self.assertEqual(explicit, answer)
            _, no_legs, _, _ = await agent.run(REQUEST, plan, '第一天第一段怎么走')
            self.assertIn('暂无分段指引', no_legs)
        plan.days[0].attractions.reverse()
        _, reply, _, _ = await agent.run(REQUEST, plan, '这段怎么走？', history)
        self.assertIn('你想看哪一段', reply)

    def test_directions_do_not_capture_changes_or_live_navigation(self):
        from app.services.current_itinerary import saved_directions_answer
        plan = sample(2)
        for query in ('这段怎么走更快，帮我换条路', '第1天第1段怎么走，现在堵吗', '推荐一家沿途餐厅'):
            self.assertIsNone(saved_directions_answer(plan, query, REQUEST, []))
        self.assertIn('你想看哪一段', saved_directions_answer(plan, '这段怎么走', REQUEST, []))
        self.assertIn('共 1 天', saved_directions_answer(plan, '第2天第1段怎么走', REQUEST, []))

    async def test_route_question_uses_selected_day_and_no_model_or_tools(self):
        plan = sample(3)
        await validate_schedule(plan, REQUEST, AsyncMock(side_effect=[
            {'duration_minutes': 8, 'distance_meters': 500}, {'duration_minutes': 23, 'distance_meters': 1500}]))
        day = plan.days[0]
        plan.days.insert(0, day.model_copy(deep=True, update={'schedule': None}))
        day.day_index = 1
        before = plan.model_dump()
        agent = TravelAgent.__new__(TravelAgent)
        with usage_scope() as usage:
            result, reply, changed, actions = await agent.run(REQUEST, plan, '第二天路上要花多久，哪一段最久？')
        self.assertEqual(result.model_dump(), before)
        self.assertEqual((changed, actions, usage['calls']), (False, [], 0))
        self.assertIn('共 31 分钟', reply)
        self.assertIn(f'{day.schedule.items[1].name} → {day.schedule.items[2].name}，约 23 分钟', reply)

    async def test_incomplete_route_totals_stale_order_and_questions_outside_lookup(self):
        from app.services.current_itinerary import saved_route_answer
        plan = sample(3)
        await validate_schedule(plan, REQUEST, AsyncMock(side_effect=[
            {'duration_minutes': 9, 'distance_meters': 500}, RuntimeError('offline')]))
        reply = saved_route_answer(plan, 'Day 1 路上要多久？', REQUEST)
        self.assertIn('合计 9 分钟，另有 1 段待核实', reply)
        self.assertIn('已查询路段中最久', reply)
        plan.days[0].attractions.reverse()
        self.assertIn('重新校验', saved_route_answer(plan, '第1天路上要多久', REQUEST))
        self.assertIn('共 1 天', saved_route_answer(plan, '第3天路上要多久', REQUEST))
        for text in ('第1天路上要多久，帮我换家酒店', '第一天实时交通要多久', '第一天哪段路最长', '第1天去机场要多久'):
            self.assertIsNone(saved_route_answer(plan, text, REQUEST), text)

    async def test_easier_day_uses_real_route_evidence_and_preserves_order(self):
        plan = sample(2)
        day = plan.days[0]
        first, second = day.attractions
        day.visit_order = [second.item_id, first.item_id]
        day.planned_start_times = {second.item_id: '09:30'}
        day.transportation = '步行'
        route = AsyncMock(return_value={'mode': 'walking', 'duration_minutes': 18, 'distance_meters': 900})
        await validate_schedule(plan, REQUEST, provider=route)
        operation = {'action': 'update_visit', 'date': day.date, 'item_id': first.item_id, 'visit_duration': 60}
        response = AIMessage(content=json.dumps({'changed': True, 'reply': '能少走100分钟', 'patch': {'operations': [operation]}}))
        class InspectModel(FakeModel):
            async def ainvoke(self, messages):
                goal = next(m.content for m in messages if '当前行程及访问标识：' in m.content)
                self.context = json.loads(goal.split('当前行程及访问标识：')[1].split('\n用户最新要求：')[0])
                return await super().ainvoke(messages)
        model = InspectModel([response])
        agent = make_agent(model)
        async def check(working, request, progress):
            return await validate_schedule(working, request, provider=route)
        agent._check_schedule = check
        revised, reply, changed, _ = await agent.run(REQUEST, plan, '第1天轻松一点')
        evidence = model.context['days'][0]['pace_reference']
        self.assertEqual(evidence['walking_minutes'], 18)
        self.assertEqual(evidence['longest_legs'][0]['from'], second.name)
        self.assertTrue(changed)
        self.assertEqual(revised.days[0].visit_order, day.visit_order)
        self.assertEqual(revised.days[0].planned_start_times, day.planned_start_times)
        self.assertIn('路段步行时间相同', reply)
        self.assertNotIn('100分钟', reply)

    async def test_easier_day_rejects_cutting_meals_and_preserves_unknown_walking(self):
        from app.models.schemas import Meal
        from app.services.current_itinerary import pace_change_note, check_pace_change
        plan = sample()
        plan.days[0].meals.append(Meal(type='lunch', name='午餐地点'))
        proposed = plan.model_copy(deep=True)
        proposed.days[0].meals.clear()
        with self.assertRaisesRegex(ValueError, '正餐'):
            check_pace_change(plan.days[0], proposed.days[0], REQUEST)
        proposed.days[0].buffer_minutes = 0
        with self.assertRaisesRegex(ValueError, '缓冲'):
            check_pace_change(plan.days[0], proposed.days[0], REQUEST)
        self.assertIn('步行变化待核实', pace_change_note(plan, proposed, REQUEST))
        result, reply, changed, _ = await TravelAgent.__new__(TravelAgent).run(REQUEST, plan, '第九天轻松一点')
        self.assertIs(result, plan)
        self.assertFalse(changed)
        self.assertIn('共 1 天', reply)

    async def test_saved_attraction_clocks_are_not_the_hotel_departure_window(self):
        from app.models.schemas import Hotel
        plan=sample(1);day=plan.days[0]
        day.hotel=Hotel(name='合成酒店',location=day.attractions[0].location)
        await validate_schedule(plan,REQUEST,AsyncMock(return_value={'duration_minutes':30,'distance_meters':1000}))
        item=next(i for i in day.schedule.items if i.kind=='attraction')
        text=saved_places_answer(plan,'当前每天实际安排了哪些景点？')
        self.assertIn(item.start_time,text);self.assertNotEqual(item.start_time,'09:00')
        self.assertNotIn('09:00入园',text);self.assertIn('已保存计划',text)

    def test_unknown_and_stale_schedules_do_not_get_invented_clock_times(self):
        plan=sample(1);text=saved_places_answer(plan,'当前行程有哪些景点？')
        self.assertIn('时间待校验',text);self.assertNotIn('09:00',text)

    async def test_modified_place_invalidates_old_saved_clock_in_the_answer(self):
        plan=sample(1)
        await validate_schedule(plan,REQUEST,AsyncMock(return_value={'duration_minutes':10,'distance_meters':400}))
        plan.days[0].attractions[0].name='用户新地点'
        text=saved_places_answer(plan,'现在行程有哪些景点？')
        self.assertIn('用户新地点',text);self.assertIn('时间待校验',text)

    async def test_malformed_conflict_clocks_are_not_echoed_as_arrival_times(self):
        plan=sample(1)
        await validate_schedule(plan,REQUEST,AsyncMock(return_value={'duration_minutes':10,'distance_meters':400}))
        plan.days[0].schedule.status='conflict'
        for start,end in (('99:99','10:30'),('10:00','09:00')):
            plan.days[0].schedule.items[0].start_time=start;plan.days[0].schedule.items[0].end_time=end
            text=saved_places_answer(plan,'当前行程有哪些景点？')
            self.assertIn('时间待校验',text);self.assertNotIn(f'{start}—{end}',text)

    def test_qualifiers_recommendations_changes_and_booking_questions_stay_with_agent(self):
        plan=sample(1)
        for text in ('推荐第二天有哪些景点','帮我增加一个景点，当前有哪些景点？','明天的行程有哪些景点',
                     '第二天下午有哪些景点','当前有哪些免费景点','哪些景点需要预约','北京有哪些景点',
                     '行程哪些景点不在市区','当前有哪些室内景点','我行程有哪些景点，门票多少钱'):
            self.assertIsNone(saved_places_answer(plan,text),text)

    def test_day_selection_is_explicit_and_out_of_range_is_not_fabricated(self):
        plan=sample(1);second=plan.days[0].model_copy(deep=True)
        second.day_index=1;second.date='2026-10-04';second.attractions[0].name='第二天的地点';plan.days.append(second)
        for text in ('第二天有哪些景点','Day 2 有哪些景点','D2 有哪些景点'):
            answer=saved_places_answer(plan,text)
            self.assertIn('第二天的地点',answer);self.assertNotIn('西湖博物馆',answer)
        self.assertIn('共2天',saved_places_answer(plan,'第3天有哪些景点'))

    async def test_saved_lookup_does_not_initialize_tools_call_model_or_mutate_the_plan(self):
        plan=sample(1);plan.overall_suggestions='旧文提到已移除的国博'
        before=plan.model_dump();agent=TravelAgent.__new__(TravelAgent)
        agent._tools=AsyncMock(side_effect=AssertionError('no tools for saved lookup'))
        with usage_scope() as usage:
            result,answer,changed,actions=await agent.run(REQUEST,current_plan=plan,
                user_message='现在行程里还有国博吗？每天实际安排了哪些景点？')
        self.assertEqual(result.model_dump(),before);self.assertFalse(changed);self.assertEqual(actions,[])
        self.assertNotIn('国博',answer);self.assertEqual(usage['calls'],0)
        self.assertEqual(usage['events']['saved_itinerary_fast_answers'],1);agent._tools.assert_not_called()

    async def test_other_questions_give_the_model_real_timeline_and_conflicts(self):
        plan=sample(2);plan.days[0].end_time='10:00'
        await validate_schedule(plan,REQUEST,AsyncMock(return_value={'duration_minutes':10,'distance_meters':400}))
        outer=self
        class InspectModel(FakeModel):
            async def ainvoke(self,messages):
                content=next(m.content for m in messages if '当前行程及访问标识：' in str(m.content))
                context=json.loads(content.split('当前行程及访问标识：',1)[1].split('\n用户最新要求：',1)[0])
                day=context['days'][0]
                outer.assertEqual(day['time_status'],'conflict')
                outer.assertEqual(day['time_conflicts'],plan.days[0].schedule.conflicts)
                outer.assertEqual(day['timeline_reference'][0]['start_time'],plan.days[0].schedule.items[0].start_time)
                return await super().ainvoke(messages)
        agent=make_agent(InspectModel([AIMessage(content='{"changed":false,"reply":"当前有时间冲突","plan":null}')]))
        result,_,changed,*_=await agent.run(REQUEST,current_plan=plan,user_message='当前行程是否太赶？')
        self.assertFalse(changed);self.assertEqual(result,plan)
