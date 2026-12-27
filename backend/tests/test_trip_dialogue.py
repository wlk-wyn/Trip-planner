"""Offline dialogue regression with deterministic map fixtures."""
import unittest
from unittest.mock import AsyncMock, patch

from app.models.schemas import Meal, Hotel
from app.services.current_itinerary import requested_pace_day
from app.services.schedule_validator import validate_schedule
from app.services.trip_dialogue import resolve
from test_initial_planning import regional_plan
from test_meal_service import candidate
from test_schedule import sample
from test_travel_agent import REQUEST, FakeModel, make_agent


def history(question, reply):
    return [dict(role='user', content=question), dict(role='assistant', content=reply, changed=False)]


class DialogueTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.agent = make_agent(FakeModel([]))
        self.route = AsyncMock(return_value={'duration_minutes': 9, 'distance_meters': 630})

        async def verify(plan, request, progress):
            await validate_schedule(plan, request, provider=self.route)
        self.agent._check_schedule.side_effect = verify

    async def test_swap_preserves_hotel_dates_order_and_original(self):
        plan = regional_plan()
        for i, day in enumerate(plan.days):
            day.hotel = Hotel(name=f'住宿{i}')
            day.meals = [Meal(name=f'餐厅{i}', type='lunch', location=day.attractions[0].location)]
            day.identify_visits()
        a, b = plan.days
        a.planned_start_times = {a.meals[0].item_id: '11:30'}
        a.visit_order = [a.attractions[1].item_id, a.meals[0].item_id, a.attractions[0].item_id]
        original = plan.model_dump()
        changed_plan, reply, changed, _ = await self.agent.run(REQUEST, plan, '把第二天和第一天互换')
        self.assertTrue(changed, reply)
        self.assertEqual(plan.model_dump(), original)
        first, second = changed_plan.days
        self.assertEqual(first.hotel, a.hotel)
        self.assertEqual(second.visit_order, a.visit_order)
        self.assertEqual(second.planned_start_times, a.planned_start_times)
        self.assertEqual(first.planned_start_times, {})
        self.assertEqual(first.meals, b.meals)
        self.assertEqual(first.date, a.date)
        self.assertEqual(self.route.await_count, 4)
        self.assertTrue(all(d.schedule for d in changed_plan.days))

    async def test_reject_protected_closed_and_out_of_range_before_traffic(self):
        for field, value in [('locked', True), ('fixed_start_time', '11:00'),
                             ('open_hours', '周一至周六 09:00-17:00')]:
            plan = regional_plan()
            setattr(plan.days[0].attractions[0], field, value)
            result = await self.agent.run(REQUEST, plan, '第一天和第二天交换')
            self.assertFalse(result[2], result[1])
        self.assertFalse((await self.agent.run(REQUEST, regional_plan(), '第二天和第三天交换'))[2])
        custom = regional_plan()
        custom.days[0].planned_start_times = {custom.days[0].attractions[0].item_id: '09:30'}
        self.assertFalse((await self.agent.run(REQUEST, custom, '第一天和第二天交换'))[2])
        self.agent._check_schedule.assert_not_awaited()

    async def test_clarify_meal_search_then_confirm_only_current_selection(self):
        plan = sample(1)
        day = plan.days[0]
        day.meals = [Meal(type='lunch', name='原餐厅', location={'longitude': 116.4, 'latitude': 39.9})]
        day.identify_visits()
        old = plan.model_dump()
        query = '不想吃这家店'
        reply = (await self.agent.run(REQUEST, plan, query))[1]
        choices = [candidate('甲餐厅', '09:00-10:00'), candidate('乙餐厅', '08:00-21:00')]
        with patch('app.services.trip_dialogue.search_nearby_restaurants', return_value=choices) as search:
            named = await self.agent.run(REQUEST, plan, '第1天，不想吃原餐厅')
            self.assertIn('乙餐厅', named[1])
            self.assertFalse(named[2])
            answer = await self.agent.run(REQUEST, plan, '第一天午餐', history(query, reply))
            self.assertFalse(answer[2])
            self.assertIn('乙餐厅', answer[1])
            self.assertNotIn('甲餐厅', answer[1])
            prior = history('第一天午餐', answer[1])
            new, text, changed, _ = await self.agent.run(REQUEST, plan, '那就换第一家', prior)
            self.assertTrue(changed, text)
            self.assertEqual(new.days[0].meals[0].poi_id, '乙餐厅')
            self.assertEqual(plan.model_dump(), old)
            search.return_value = [candidate('新店餐厅', '08:00-21:00')]
            self.assertFalse((await self.agent.run(REQUEST, plan, '换第一家', prior))[2])

    async def test_ambiguous_restaurant_and_booking_guard(self):
        plan = regional_plan()
        day = plan.days[0]
        day.meals = [Meal(name='同店', type=slot) for slot in ('lunch', 'dinner')]
        day.identify_visits()
        with patch('app.services.trip_dialogue.search_nearby_restaurants') as search:
            response = await self.agent.run(REQUEST, plan, '第1天，不想吃同店')
            self.assertIn('哪一餐', response[1])
            search.assert_not_awaited()
        from types import SimpleNamespace
        plan.ticket_bookings = [SimpleNamespace(day_date=day.date, status='recorded')]
        result = await self.agent.run(REQUEST, plan, '把第一天和第二天互换')
        self.assertFalse(result[2])
        self.assertIn('预约', result[1])
        self.agent._check_schedule.assert_not_awaited()

    async def test_rain_fallback_and_cost_answers_are_read_only(self):
        plan = sample(1)
        plan.days[0].attractions[0].name = '湖滨公园'
        plan.days[0].attractions[0].category = '公园'
        before = plan.model_dump()
        with patch('app.services.trip_dialogue.search_nearby_restaurants',
                   return_value=[candidate('博物馆', None), candidate('湖滨公园', None)]):
            rain = await self.agent.run(REQUEST, plan, '如果第一天下雨呢？')
            self.assertIn('博物馆', rain[1])
            self.assertFalse(rain[2])
        cost = await self.agent.run(REQUEST, plan, '这趟旅行能便宜500元吗？')
        self.assertIn('暂不能确认', cost[1])
        self.assertIn('500', cost[1])
        self.assertFalse(cost[2])
        self.assertEqual(plan.model_dump(), before)

    async def test_followup_rechecks_previous_answer_and_pace_scope(self):
        plan = sample(1)
        await validate_schedule(plan, REQUEST, provider=self.route)
        question = '第一天西湖博物馆停留多久'
        answer = (await self.agent.run(REQUEST, plan, question))[1]
        why = await self.agent.run(REQUEST, plan, '为什么推荐这个景点？', history(question, answer))
        self.assertIn('西湖博物馆', why[1])
        self.assertIn('历史文化', why[1])
        self.assertFalse(why[2])
        stale = await self.agent.run(REQUEST, plan, '为什么推荐这个景点？', history(question, '旧版本'))
        self.assertIn('请指定', stale[1])
        self.assertEqual(requested_pace_day('第二天感觉太累了'), 2)
        self.assertIsNone(requested_pace_day('第二天太累了吗'))
        self.assertIsNone(await resolve(plan, REQUEST, '为什么推荐自驾', None))
