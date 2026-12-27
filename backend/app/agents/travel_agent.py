"""Goal-driven travel agent: choose tools, observe results, and repair its plan.

LangGraph is used for state and the bounded reason -> tool -> verify loop. The
model chooses supplemental tools; simple new day trips may prefetch their theme.
"""

from ..services.schedule_validator import validate_schedule
import re
import os
import json
import asyncio
import time
from datetime import date, timedelta
from typing import Annotated, Optional, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from ..models.schemas import TripPlan, TripRequest, PlanPatch
from ..services.plan_patch import apply_patch
from ..services.attraction_candidates import validate_initial_candidates, candidate_scope_advice, refine_overlaps
from ..services.amap_rest import get_forecast, search_pois
from .langgraph_planner import _parse_plan_json, get_langgraph_planner
from .plan_evidence import (
    _check_places, _evidence, check_reference_constraints, expand_compact_plan, restore_visit_details,
)
from .planning_context import (
    AGENT_SYSTEM, REVISION_SYSTEM, candidate_scope_context, model_visible_messages, planning_context,
    revision_scope as revision_scope,
)
from .travel_tools import build_travel_tools, execute_tool_round, check_attraction_connection
from ..services.observability import call_model, tracing_callbacks
from ..services.meal_windows import protected_meal_ids, repair_meal_windows, repair_final_meals
from ..services.evening_planning import repair_evening, evening_issues, prepare_evening
from ..services.meal_timing import prepare_meal_times, repair_meal_timing, meal_timing_issues
from ..services.return_dinner import repair_return_dinner
from ..services.initial_planning import (prepare_regions, fit_suggested_durations, fit_optional_visits,
                                        enforce_initial_windows, check_initial_repair, normalize_initial_repair)
from ..services.initial_planning import initial_repair_days, restore_initial_timing, has_day_instructions
from ..services.lodging_policy import needs_lodging_search
from ..services.initial_retrieval import initial_retrieval_calls


MAX_TOOL_ROUNDS = 5
MAX_REPAIRS = 2


class AgentState(TypedDict, total=False):
    messages: Annotated[list[BaseMessage], add_messages]
    tool_rounds: int
    repairs: int
    status: str
    reply: str
    plan: Optional[TripPlan]
    draft: Optional[TripPlan]
    meal_repair_attempts: list[str]
    density_reviewed: bool
    prefetch_pending: bool


REPAIR_PATCH_FORMAT = """只返回 patch，不要重写完整行程：
{"changed":true,"reply":"修改摘要","patch":{"operations":[...]}}
每个操作含 action、date、kind="attraction"，仅限本次列出的时间冲突或夜游需求未落实日期。remove 用 item_id 删除可选景点；update_visit 用 item_id 和 visit_duration 调整非固定建议停留，不得改写用户明确时长或必去地点时长；reorder 用 order=[当天全部剩余景点的 item_id]，不能写名称或 poi_id，也不能重复；add/replace 只能用搜索结果的 poi_id。不能删除必去地点和固定预约，不能调整 start_time/end_time/buffer_minutes、餐饮、酒店或跨日移动。"""


def _draft_outline(plan: TripPlan, days: set[int]) -> str:
    rows = []
    for index in sorted(days):
        day = plan.days[index]
        rows.append({"date": day.date, "planned_start_times": day.planned_start_times, "attractions": [
            {"item_id": a.item_id, "name": a.name, "visit_duration": a.visit_duration, "locked": a.locked, "fixed_start_time": a.fixed_start_time, "entry_window": a.entry_window.model_dump() if a.entry_window else None}
            for a in day.attractions]})
    return json.dumps(rows, ensure_ascii=False)


def _read_json(text: str) -> dict:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("智能体没有返回 JSON")
    value, _ = json.JSONDecoder().raw_decode(text[start:])
    if not isinstance(value, dict):
        raise ValueError("智能体返回的数据格式不正确")
    return value


def checkpoint_file():
    from pathlib import Path
    return Path(__file__).resolve().parents[2] / "var" / "agent-checkpoints.sqlite3"


async def _execute_graph(workflow, initial: AgentState, run_id: str):
    """Resume an existing checkpoint only for the same persisted planning run."""
    if not run_id:
        return await workflow.compile().ainvoke(initial, config={"recursion_limit": 26, "callbacks": tracing_callbacks()})

    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    checkpoint_path = checkpoint_file()
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(checkpoint_path)) as saver:
        saver.serde = JsonPlusSerializer(allowed_msgpack_modules=[TripPlan])
        graph = workflow.compile(checkpointer=saver)
        config = {"recursion_limit": 26, "configurable": {"thread_id": run_id}, "callbacks": tracing_callbacks()}
        snapshot = await graph.aget_state(config)
        return await graph.ainvoke(None if snapshot.values else initial, config=config)


def _validation_failure(state: AgentState, request: TripRequest, exc: Exception,
                        is_revision: bool, density_reviewed: bool) -> dict:
    from ..services.observability import record_event
    record_event('agent_validation_failures')
    repairs = state.get("repairs", 0) + 1
    if repairs > MAX_REPAIRS:
        if not is_revision and state.get('draft') is not None:
            return {'status': 'done', 'repairs': repairs, 'plan': state['draft'],
                    'reply': '初稿已保留，但自动修复未通过；仍有时间冲突，请查看每日时间校验并调整。'}
        return {"status": "failed", "reply": str(exc), "repairs": repairs}
    ask = ("按下列格式只返回修复 patch。" + REPAIR_PATCH_FORMAT) if state.get("draft") is not None and not is_revision else "然后重新给出最终结果。"
    if state.get('draft') is not None and not is_revision:
        ask += ('\n使用下面的当前 item_id，不要用 poi_id 代替；先删除再排序时，order 只包含剩余景点。'
                + '\n待修复日期的当前景点：' + _draft_outline(state['draft'], initial_repair_days(state['draft'], request)))
    return {
        "status": "retry", "repairs": repairs, "density_reviewed":density_reviewed,
        "messages": [HumanMessage(content=f"校验未通过：{exc}。请根据错误补查地点或修复 JSON，{ask}")],
    }


def _day_trip_options(request, current_plan, allow_hotels):
    # Opt in only for endpoints supporting DeepSeek's thinking switch.
    single = (request.travel_days == 1 and not allow_hotels
              and os.getenv('LLM_FAST_DAY_TRIPS', '').lower() == 'true')
    text = request.free_text_input or ''
    multi = (2 <= request.travel_days <= 5 and request.budget_mode == 'deferred'
             and os.getenv('LLM_FAST_MULTIDAY_TRIPS', '').lower() == 'true'
             and '轻松' in text and not has_day_instructions(request)
             and not re.search(r'(?:不|别|无需|拒绝)[^，。；！？]{0,6}轻松|必去|必须|一定|指定|至少|紧凑|预约|[0-9]+[:：点]', text))
    if ((single or multi) and current_plan is None
            and request.reference_mode == 'flexible' and request.reference_type in (None, 'none')
            and not (request.reference_content or request.reference_sources or request.reference_candidates)):
        return {'extra_body': {'thinking': {'type': 'disabled'}}}
    return {}


class TravelAgent:
    async def _check_schedule(self, plan, request, progress=None):
        return await validate_schedule(plan, request, progress=progress)

    async def _review_split_area(self, plan, request, candidates, progress):
        from ..services.area_review import area_options, adopt_area_choices, local_area_choice
        from ..services.observability import record_event
        try:
            review = area_options(plan, request, candidates)
            if not review:
                return plan
            index, targets, options = review
            if progress:
                await progress('检查同一景区是否分散到不同天')
            local = local_area_choice(plan, request, review)
            if local:
                record_event('area_review_local_adopted')
                return local
            record_event('area_review_attempts')
            prompt = ('仅从候选中为当天重复景区的自动选点挑选替代，按原顺序返回等量不同ID。'
                      '保留用户点名和必去地点，不违反偏好和避开要求。优先附近同片区、适合原停留时长的游览主体，'
                      '不要门口、设施、同一地点别名或其他天已去的景区。无合适组合返回空列表。仅输出JSON {"ids":[]}。')
            data = {'需求': request.free_text_input, '偏好': request.preferences, '日期': plan.days[index].date,
                    '各天': [[p.name for p in d.attractions] for d in plan.days],
                    '待替换': [[p.name, p.visit_duration] for p in targets],
                    '候选': [[key, p.name, p.address, p.location.longitude, p.location.latitude] for key, p in options.items()]}
            settings = _day_trip_options(request, None, True)
            reviewer = self.llm.bind(**settings) if settings and hasattr(self.llm, 'bind') else self.llm
            response = await asyncio.wait_for(call_model(reviewer, [SystemMessage(content=prompt),
                HumanMessage(content=json.dumps(data, ensure_ascii=False))]), timeout=5)
            result = adopt_area_choices(plan, review, _read_json(str(response.content)).get('ids'))
            if result:
                record_event('area_review_adopted')
                return result
        except asyncio.TimeoutError:
            record_event('area_review_timeouts')
        except (ValueError, TypeError, KeyError):
            record_event('area_review_invalid')
        except Exception:
            record_event('area_review_unavailable')
        return plan

    async def _review_draft_density(self,plan,request,progress=None):
        from ..services.draft_density import density_rows,review_context,apply_density_review,order_before_review
        from ..services.observability import record_event
        rows=density_rows(plan,request)
        if not rows:return plan
        if progress:await progress('先复核初稿密度，保留全部地点')
        deadline=time.monotonic()+5
        prompt=('仅复核以下自动初稿的预算密度。保留所有poi_id、完整日期和每天景点数量；'
                '只能在给定minimum_allowed与原visit_duration之间调整建议停留，或在各日期间重排原有地点。'
                '优先将最乐观排程也赶不上登记闭馆或停止入馆的地点分开安排，避免连排两处大馆。'
                '登记时段不代表当日开放保证。不增加删除地点，不改变酒店餐饮或出行窗口，不编造交通；预算预留不是真实耗时。'
                '只输出JSON：{"days":[{"date":"YYYY-MM-DD","attractions":[{"poi_id":"原ID","visit_duration":90}]}]}。')
        try:
            local=await asyncio.wait_for(asyncio.to_thread(order_before_review,plan,request),timeout=5)
            if local!=plan:
                record_event('draft_order_screen_adopted')
                plan=local;rows=density_rows(plan,request)
                if not rows:return plan
            record_event('draft_density_review_attempts')
            response=await asyncio.wait_for(call_model(self.llm,[SystemMessage(content=prompt),
                HumanMessage(content=json.dumps(review_context(plan,request,rows),ensure_ascii=False))]),timeout=max(.001,deadline-time.monotonic()))
            candidate=await asyncio.wait_for(asyncio.to_thread(apply_density_review,plan,request,
                _read_json(str(response.content))),timeout=max(.001,deadline-time.monotonic()))
            check_reference_constraints(candidate,request)
            await asyncio.wait_for(self.planner._align_meals_to_route(candidate,repair=True,
                protected_ids=protected_meal_ids(candidate,request),request=request),timeout=max(.001,deadline-time.monotonic()))
            for day in candidate.days:
                live={p.item_id for p in [*day.attractions,*day.meals,*([day.hotel] if day.hotel else [])]}
                day.planned_start_times={k:v for k,v in day.planned_start_times.items() if k in live}
            candidate=prepare_meal_times(candidate,request)
            record_event('draft_density_review_adopted')
            return candidate
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            record_event('draft_density_review_timeouts')
        except Exception:
            # Optional advice must not turn a valid raw draft into a failed job.
            record_event('draft_density_review_rejected')
        return plan

    @staticmethod
    def _settle_conflicts(state, plan, working, reply, request, patchable=True):
        """Ask for a small patch while repairs remain; otherwise return a flagged draft."""
        checked_days = plan.days if patchable else working.days
        conflicts = [f"第{day.day_index+1}天：{text}" for day in checked_days if day.schedule for text in day.schedule.conflicts]
        has_schedule_conflicts = bool(conflicts)
        preference_issues = []
        if patchable:
            conflicts.extend(i['message'] for i in evening_issues(plan, request))
            from ..services.daily_limits import daily_limit_issues
            preference_issues = daily_limit_issues(plan,request)
            conflicts.extend(i['message'] for i in preference_issues)
        if conflicts and state.get("repairs", 0) < MAX_REPAIRS:
            if patchable:
                from ..services.schedule_diagnostics import repair_diagnostics
                days = initial_repair_days(plan, request)
                content = ("时间或明确要求校验发现冲突：" + "；".join(conflicts) + "。保留必去地点和已设固定预约，优先删除可选景点、缩短停留或调整顺序。"
                           + "用户明确每天景点数量上限时，缩短时长和重排不能代替减少可选景点；不要删除必去、锁定或预约项目来凑数量。"
                           + "不要通过编造交通耗时、去掉餐饮或擅自延长当天窗口消除冲突。"
                           + "每次修复后程序仍会保留三餐和夜游时段要求；夜景描述不能代替真实时刻。夜游过长时，按实际时间预算调整非固定建议停留或替换已查询候选。"
                           + "\n程序计算的时间预算（分钟，缺失交通不能当作0）："
                           + json.dumps(repair_diagnostics(plan, request), ensure_ascii=False)
                           + REPAIR_PATCH_FORMAT + "\n冲突日期的当前景点：" + _draft_outline(plan, days))
                return {"status": "retry", "repairs": state.get("repairs", 0) + 1, "draft": plan,
                        "messages": [HumanMessage(content=content)]}
            return {"status": "retry", "repairs": state.get("repairs", 0) + 1,
                    "messages": [HumanMessage(content="时间校验发现冲突：" + "；".join(conflicts) + "。保留必去地点和已设固定预约，优先减少可选地点或调整顺序，重新给出完整行程。")]}
        if conflicts:
            reply = ('已生成待调整的行程，仍有时间冲突，请查看每日时间校验。' if has_schedule_conflicts
                     else '景点数量要求尚未满足：' + '；'.join(i['message'] for i in preference_issues) if preference_issues
                     else '已生成待调整的行程，夜游时段需求尚未落实。')
        return {"status": "done", "reply": reply or "已按你的要求更新行程。", "plan": plan}

    def __init__(self):
        self.planner = get_langgraph_planner()
        self.llm = self.planner.llm

    def _tools(self, request: TripRequest, *, allow_hotels=True):
        return build_travel_tools(request, allow_hotels=allow_hotels,
                                  search_pois=search_pois, get_forecast=get_forecast)

    def _ground_full_plan(self, raw_plan: dict, evidence: dict, request: TripRequest,
                          current_plan: TripPlan | None, scope: set[int] | None) -> tuple[TripPlan, TripPlan]:
        """Only ground dates within the requested scope against known places."""
        plan = _parse_plan_json(json.dumps(expand_compact_plan(raw_plan, evidence, request), ensure_ascii=False), request)
        plan.adjustment_notes = list(current_plan.adjustment_notes) if current_plan else []
        from ..services.hotel_quotes import retain_hotel_quotes
        retain_hotel_quotes(plan, current_plan)
        from ..services.ticket_bookings import preserve_bookings
        preserve_bookings(plan, current_plan, protect=False)
        if (plan.city != request.city or plan.start_date != request.start_date
                or plan.end_date != request.end_date):
            raise ValueError("不能擅自改变目的地或出行日期")
        expected_dates = [(date.fromisoformat(request.start_date) + timedelta(days=index)).isoformat() for index in range(request.travel_days)]
        if [day.date for day in plan.days] != expected_dates:
            raise ValueError("请保留完整日期范围，每个日期必须有且只有一天行程")
        if current_plan and scope is not None:
            for index in range(len(plan.days)):
                if index not in scope:
                    plan.days[index] = current_plan.days[index].model_copy(deep=True)
            selected = [day for index, day in enumerate(plan.days) if index in scope]
            working = plan.model_copy(update={"days": selected})
        else:
            working = plan
        if not current_plan:
            # New plans get meals matched to the route anyway; unverified model picks are dropped.
            for day in working.days:
                day.meals = [m for m in day.meals if (m.restaurant or m.name) in evidence["names"]["restaurants"]]
        _check_places(working, evidence)
        self.planner._ground_selected_places(working, evidence)
        return plan, working

    async def _repair_draft(self, state: AgentState, request: TripRequest, raw_patch, evidence, reply, progress):
        draft = state["draft"]
        patch = normalize_initial_repair(PlanPatch.model_validate(raw_patch))
        check_initial_repair(patch, draft, request)
        plan, affected = apply_patch(draft, patch, evidence)
        validate_initial_candidates(plan, request)
        check_reference_constraints(plan, request)
        working = plan.model_copy(update={"days": [plan.days[i] for i in sorted(affected)]})
        working = restore_initial_timing(working, draft, request, with_meals=False)
        # Optional visits can be removed during initial repair; do not
        # leave auto-selected meals anchored to the discarded region.
        protected = protected_meal_ids(working, request)
        await self.planner._align_meals_to_route(working, repair=True, protected_ids=protected, request=request)
        working = restore_initial_timing(working, draft, request)
        for day in working.days:
            index = next(i for i,d in enumerate(plan.days) if d.date == day.date)
            plan.days[index] = day
        check_reference_constraints(plan, request)
        for day in working.days:
            day.identify_visits()
        await self._check_schedule(working, request, progress)
        plan, meal_attempts = await repair_meal_windows(plan, request, self._check_schedule, state.get('meal_repair_attempts'), progress)
        check_reference_constraints(plan, request)
        plan.budget = None
        return {**self._settle_conflicts(state, plan, plan, reply, request), 'meal_repair_attempts': meal_attempts}

    async def _revise_visits(self, current_plan: TripPlan, request: TripRequest, raw_patch, evidence,
                             reply: str, scope: set[int] | None, pace_day: int | None, progress):
        from ..services.current_itinerary import check_pace_change

        plan, affected = apply_patch(current_plan, PlanPatch.model_validate(raw_patch), evidence, scope)
        from ..services.ticket_bookings import preserve_bookings
        preserve_bookings(plan, current_plan)
        if pace_day is not None:
            check_pace_change(current_plan.days[pace_day-1], plan.days[pace_day-1], request)
        check_reference_constraints(plan, request)
        working = plan.model_copy(update={"days": [plan.days[i] for i in sorted(affected)]})
        for day in working.days:
            day.identify_visits()
        await self._check_schedule(working, request, progress)
        conflicts = [text for d in working.days if d.schedule for text in d.schedule.conflicts]
        if conflicts:
            reply = (reply or "已调整建议方案。") + " 仍有时间冲突，请查看每日时间校验。"
        return {"status": "done", "reply": reply or "已更新指定地点。", "plan": plan}

    async def _finalize_initial_plan(self, result: AgentState, request: TripRequest, progress):
        """Apply bounded schedule repairs only to newly generated trips."""
        timed, timing_notes = await repair_meal_timing(result['plan'], request, self._check_schedule, progress, allow_duration_fit=True, local_first=True)
        timed, return_notes = await repair_return_dinner(timed, request, self._check_schedule, progress)
        timing_notes.extend(return_notes)
        final, notes = await repair_final_meals(timed, request, self._check_schedule, result.get('meal_repair_attempts', []), progress)
        notes = [*timing_notes, *notes]
        fitted, visit_notes = await fit_optional_visits(final, request, self._check_schedule, progress)
        notes.extend(visit_notes)
        from ..services.remote_day import repair_remote_day
        fitted,remote_notes=await repair_remote_day(fitted,request,self._check_schedule,self.planner._align_meals_to_route,progress)
        notes.extend(remote_notes)
        fitted, evening_notes = await repair_evening(fitted, request, self._check_schedule, progress)
        notes.extend(evening_notes)
        from ..services.meal_timing import fit_meal_durations
        fitted, meal_duration_notes = await asyncio.to_thread(fit_meal_durations, fitted, request)
        notes.extend(meal_duration_notes)
        if notes:
            check_reference_constraints(fitted, request)
            fitted.adjustment_notes=list(dict.fromkeys([*fitted.adjustment_notes,*notes]))[-100:]
            fitted.overall_suggestions = (fitted.overall_suggestions + '\n' + '\n'.join(notes)).strip()
            result['plan'] = fitted
            # Replace stale model claims using the final checked state.
            passed = all(d.schedule and d.schedule.status == 'feasible' and not d.schedule.conflicts for d in fitted.days)
            result['reply'] = ' '.join(notes) + (' 调整后的每日时间校验已通过，开放与预约仍需确认。' if passed else ' 部分日期仍有冲突或待核实信息，请查看每日时间校验。')
        if evening_issues(result['plan'], request) and '夜游时段需求尚未落实' not in (result.get('reply') or ''):
            result['reply'] = (result.get('reply') or '') + ' 夜景或夜游的时段需求尚未落实，请查看行程状态中的调整提示。'
        timing_issues = meal_timing_issues(result['plan'], request)
        if timing_issues:
            message = (' 自定义用餐时间尚未自动核实，请对照当天时间线确认。' if any(i['code'] == 'meal_time_custom_unverified' for i in timing_issues)
                       else ' 部分三餐时间偏离常规用餐时段，请查看提示，或告知你的用餐习惯。')
            result['reply'] = (result.get('reply') or '') + message

    async def _dialogue_revision(self, current, request, swap, selection, progress):
        from ..services.trip_dialogue import swap_visits
        from ..services.ticket_bookings import preserve_bookings
        from ..services.opening_hours import hours_issues
        from ..services.plan_overview import plan_overview, day_outline
        if swap:
            plan, days = swap_visits(current, swap)
            reply = f'拟互换第 {days[0].day_index+1} 天和第 {days[1].day_index+1} 天的景点和餐饮，住宿、出发窗口和交通方式不变。'
        else:
            index, meal, poi = selection
            day = current.days[index]
            op = dict(action='replace', kind='meal', date=day.date, item_id=meal.item_id, poi_id=poi['poi_id'])
            plan, _ = apply_patch(current, PlanPatch.model_validate({'operations': [op]}),
                                  {'restaurants_info': json.dumps([poi])}, {index})
            changed = plan.days[index]
            changed.visit_order = list(day.visit_order)
            changed.planned_start_times = dict(day.planned_start_times)
            days = [changed]
            reply = f'第 {index+1} 天拟把「{meal.restaurant or meal.name}」换成「{poi["name"]}」，其余地点不变。'
        preserve_bookings(plan, current)
        check_reference_constraints(plan, request)
        await self._check_schedule(plan.model_copy(update={'days': days}), request, progress)
        for day in days:
            day.description = day_outline(day)
            issues = hours_issues(day)
            conflict = next((item for item in issues if item['code'] in {'opening_hours_conflict', 'closed_day', 'opening_weekday_uncovered'}), None)
            if conflict:
                raise ValueError(conflict['message'] + '，已保留原安排。')
            if not day.schedule or day.schedule.status != 'feasible' or day.schedule.conflicts:
                reply += f' 第 {day.day_index+1} 天仍有时间冲突或交通待核实。'
        plan.overall_suggestions = plan_overview(plan)
        return plan, reply + ' 请核对开放与预约后再确认。', True, []

    async def run(
        self, request: TripRequest, current_plan: Optional[TripPlan] = None,
        user_message: str = "", history: Optional[list[dict[str, str]]] = None,
        run_id: str = "", progress=None, *, prefetch: bool = False,
    ) -> tuple[TripPlan, str, bool, list[str]]:
        from ..services.current_itinerary import requested_pace_day, check_pace_change
        pace_day = requested_pace_day(user_message) if current_plan else None
        if current_plan is not None:
            if pace_day is not None and not 1 <= pace_day <= len(current_plan.days):
                return current_plan, f'这趟行程共 {len(current_plan.days)} 天。你想把哪一天安排得轻松一些？', False, []
            from ..services.trip_dialogue import SWAP, compact, resolve
            swap = SWAP.fullmatch(compact(user_message))
            response = None if swap else await resolve(current_plan, request, user_message, history)
            if response and not response[1]:
                return current_plan, response[0], False, []
            if swap or response:
                if any(c.priority == 'required' and (c.status != 'matched' or not c.place) for c in request.reference_candidates):
                    return current_plan, '请先确认必去地点的地图匹配。', False, []
                try:
                    return await self._dialogue_revision(current_plan, request, swap,
                                                         response[1] if response else None, progress)
                except ValueError as exc:
                    return current_plan, str(exc), False, []
            from ..services.current_itinerary import saved_places_answer, saved_route_answer, saved_directions_answer
            from ..services.current_itinerary import focused_request, focused_followup
            focused = (focused_request(current_plan, user_message, request)
                       or focused_followup(current_plan, user_message, request, history))
            if focused:
                from ..services.observability import record_event
                reply, operation, index = focused
                if not operation:
                    record_event('saved_itinerary_fast_answers')
                    return current_plan, reply, False, []
            answer = None if focused else (saved_directions_answer(current_plan, user_message, request, history)
                      or saved_route_answer(current_plan, user_message, request)
                      or saved_places_answer(current_plan, user_message))
            if answer is not None:
                from ..services.observability import record_event
                record_event('saved_itinerary_fast_answers')
                if progress:await progress('读取已保存的行程')
                return current_plan,answer,False,[]
        unresolved = [c.name for c in request.reference_candidates if c.priority == "required" and (c.status != "matched" or not c.place)]
        if unresolved:
            raise ValueError("请先确认必去地点的地图匹配：" + "、".join(unresolved))
        if current_plan is not None and focused:
            from ..services.visit_advice import normalize_generated_advice
            if progress:
                await progress(f'重新校验第 {index + 1} 天的安排')
            try:
                revision = await self._revise_visits(
                    current_plan, request, {'operations': [operation]}, {}, reply, {index}, None, progress)
            except ValueError as error:
                return current_plan, str(error), False, []
            normalize_generated_advice(revision['plan'], current_plan, user_text=user_message)
            record_event('saved_itinerary_fast_edits')
            return revision['plan'], revision['reply'], True, []
        allow_hotels = current_plan is not None or needs_lodging_search(request)
        tools = self._tools(request, allow_hotels=allow_hotels)
        tool_node = ToolNode(tools)
        options = _day_trip_options(request, current_plan, allow_hotels)
        llm_with_tools = self.llm.bind_tools(tools, **options)
        # Same tool schema on the forced-final round keeps the provider prompt prefix cacheable.
        llm_final = self.llm.bind_tools(tools, tool_choice="none", **options)
        is_revision = current_plan is not None
        context_messages, scope = planning_context(
            request, current_plan, user_message, history, allow_hotels=allow_hotels, pace_day=pace_day
        )
        revision_system = REVISION_SYSTEM if is_revision else ""

        async def agent_node(state: AgentState) -> dict:
            model = llm_with_tools if state.get("tool_rounds", 0) < MAX_TOOL_ROUNDS else llm_final
            repairing = bool(state.get("repairs"))
            if progress:
                await progress("根据校验结果修正行程" if repairing else "根据查询结果安排行程" if state.get("tool_rounds") else "理解需求并选择下一步")
            messages = [SystemMessage(content=AGENT_SYSTEM + revision_system), *model_visible_messages(state["messages"])]
            context_updates = []
            candidates = {}
            if not is_revision:
                candidates = _evidence(state['messages'], None)['by_id']['attractions']
                advice = candidate_scope_advice(candidates.values(), request)
                hint = candidate_scope_context(state['messages'], advice)
                if hint is not None:
                    messages.append(hint)
                    context_updates.append(hint)
                if advice:
                    from ..services.observability import record_event
                    record_event('candidate_scope_pairs_shown', len(advice['observed_parent_pairs']))
            # Day-by-day progress only makes sense while a full new itinerary is being written.
            report = None if is_revision or repairing else progress
            publish_outline = getattr(report, 'publish_outline', None)
            if publish_outline:
                async def report_day(day):
                    items = day.get('attractions')
                    if not isinstance(day.get('date'), str) or not isinstance(items, list) or not items:
                        return
                    ids = [item.get('poi_id') for item in items if isinstance(item, dict)]
                    if len(ids) == len(items) and all(isinstance(id_, str) and id_ in candidates for id_ in ids):
                        await publish_outline(day['date'], [candidates[id_]['name'] for id_ in ids])
                response = await call_model(model, messages, report, day_ready=report_day)
            else:
                response = await call_model(model, messages, report)
            return {"messages": [*context_updates, response]}

        async def tools_node(state: AgentState) -> dict:
            batch = await execute_tool_round(tool_node, state, progress)
            if not is_revision and not _evidence(state["messages"], None)["names"]["attractions"]:
                check_attraction_connection(batch["messages"])
            return batch

        async def validate_node(state: AgentState) -> dict:
            if progress: await progress("检查地点与时间安排")
            last = state["messages"][-1]
            density_reviewed=state.get('density_reviewed',False)
            try:
                envelope = _read_json(str(last.content))
                changed = envelope.get("changed")
                reply = str(envelope.get("reply") or "").strip()
                if changed is False and is_revision:
                    if not reply:
                        raise ValueError("请回答用户的问题")
                    return {"status": "done", "reply": reply, "plan": current_plan}
                evidence = _evidence(state["messages"], current_plan)
                draft = state.get("draft")
                if not is_revision and draft is not None and changed is True and "patch" in envelope:
                    return await self._repair_draft(state, request, envelope["patch"], evidence, reply, progress)
                if is_revision and changed is True and "patch" in envelope:
                    return await self._revise_visits(current_plan, request, envelope["patch"], evidence,
                                                     reply, scope, pace_day, progress)
                if changed is not True or not isinstance(envelope.get("plan"), dict):
                    raise ValueError("需要返回完整行程 JSON；仅回答问题时 changed=false")
                if not evidence["names"]["attractions"]:
                    raise ValueError("尚未查询真实景点，请先调用景点搜索工具")
                if progress: await progress("核对地点并补齐餐饮")
                plan, working = self._ground_full_plan(envelope["plan"], evidence, request, current_plan, scope)
                preparation_notes = []
                if not current_plan:
                    if not allow_hotels and any(day.hotel for day in plan.days):
                        raise ValueError('本次一日游没有明确住宿需求，请移除新推荐的酒店，保留景点与三餐；默认酒店档次不是住宿安排')
                    if draft is None:
                        scope_notes = refine_overlaps(plan, request, evidence['by_id']['attractions'].values())
                        if scope_notes:
                            preparation_notes.extend(scope_notes)
                            plan.adjustment_notes.extend(scope_notes)
                    validate_initial_candidates(plan, request)
                    enforce_initial_windows(plan, request)
                    if draft is None:
                        if progress: await progress("按区域整理每天的景点")
                        plan, region_days = prepare_regions(plan, request)
                        if region_days:
                            preparation_notes.append('初稿已按地理邻近整理景点，实际交通仍以查询结果为准。')
                        plan = await self._review_split_area(plan, request, evidence['by_id']['attractions'].values(), progress)
                        plan = prepare_evening(plan, request)
                        working = plan
                    await self.planner._align_meals_to_route(working, protected_ids=protected_meal_ids(working, request), request=request)
                    if draft is None:
                        plan = prepare_evening(plan, request, with_meals=True)
                        plan = prepare_meal_times(plan, request)
                        working = plan
                        if not density_reviewed:
                            density_reviewed=True
                            plan=await self._review_draft_density(plan,request,progress)
                            working=plan
                if current_plan:
                    restore_visit_details(working, current_plan)
                for day in working.days:
                    day.identify_visits()
                from ..services.ticket_bookings import preserve_bookings
                preserve_bookings(plan, current_plan)
                if pace_day is not None:
                    check_pace_change(current_plan.days[pace_day-1], plan.days[pace_day-1], request)
                check_reference_constraints(plan, request)
                await self._check_schedule(working, request, progress)
                if not current_plan and draft is None:
                    if progress: await progress("检查初稿能否在当天时间内完成")
                    plan, duration_changes = await fit_suggested_durations(plan, request, self._check_schedule, progress, allow_opening_fit=True)
                    working = plan
                    preparation_notes.extend(duration_changes)
                    if preparation_notes:
                        plan.overall_suggestions = (plan.overall_suggestions + '\n' + '\n'.join(preparation_notes)).strip()
                        reply = (reply + ' ' + ' '.join(preparation_notes)).strip()
                    check_reference_constraints(plan, request)
                plan.budget = None
                meal_attempts = state.get('meal_repair_attempts', [])
                if not current_plan:
                    plan, meal_attempts = await repair_meal_windows(plan, request, self._check_schedule, meal_attempts, progress)
                    check_reference_constraints(plan, request)
                    working = plan
                return {**self._settle_conflicts(state, plan, working, reply, request, patchable=not current_plan), 'meal_repair_attempts': meal_attempts,
                        'density_reviewed':density_reviewed}
            except (ValueError, TypeError, KeyError) as exc:
                return _validation_failure(state, request, exc, is_revision, density_reviewed)

        workflow = StateGraph(AgentState)
        workflow.add_node("agent", agent_node)
        workflow.add_node("tools", tools_node)
        workflow.add_node("validate", validate_node)
        workflow.add_conditional_edges(START, lambda state: "tools" if state.get("prefetch_pending") else "agent")
        workflow.add_conditional_edges(
            "agent", lambda state: "tools" if getattr(state["messages"][-1], "tool_calls", None) else "validate"
        )
        workflow.add_edge("tools", "agent")
        workflow.add_conditional_edges("validate", lambda state: "agent" if state["status"] == "retry" else END)
        initial = {"messages": context_messages, "tool_rounds": 0, "repairs": 0}
        calls = initial_retrieval_calls(request) if prefetch and not is_revision else []
        if calls:
            context_messages.append(AIMessage(
                content="应用根据表单主题提前查询候选及天气。这是应用预取，不是模型的工具选择。"
                        "候选并不完整或必选，用户完整需求优先，必须保留指定地点。"
                        "候选足够时可直接规划，否则继续补查；查询失败或为空时按原流程查询。",
                tool_calls=calls, response_metadata={"source": "application_prefetch"},
            ))
            initial['prefetch_pending'] = True
        result = await _execute_graph(workflow, initial, run_id)
        if result.get("status") != "done" or not result.get("plan"):
            raise RuntimeError(f"智能体未能生成可靠行程：{result.get('reply', '请稍后重试')}")
        if not is_revision:
            await self._finalize_initial_plan(result, request, progress)
        from ..services.visit_advice import normalize_generated_advice
        normalize_generated_advice(result['plan'],current_plan,user_text=user_message or '')
        if not is_revision:
            from ..services.plan_overview import plan_overview,day_outline
            for day in result['plan'].days:
                day.description=day_outline(day)
            result['plan'].overall_suggestions=plan_overview(result['plan'])
        actions = [message.name for message in result["messages"] if isinstance(message, ToolMessage) and message.name]
        if pace_day is not None and result['plan'] != current_plan:
            from ..services.current_itinerary import pace_change_note
            result['reply'] = pace_change_note(current_plan, result['plan'], request) or result['reply']
        return result["plan"], result["reply"], is_revision and result["plan"] != current_plan, actions


_agent: Optional[TravelAgent] = None


def get_travel_agent() -> TravelAgent:
    global _agent
    if _agent is None:
        _agent = TravelAgent()
    return _agent
