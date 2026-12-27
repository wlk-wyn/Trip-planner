"""Request-scoped tools exposed to the travel model."""
import json
from datetime import date, timedelta

from langchain_core.tools import tool

from ..models.schemas import TripRequest
from ..services.amap_rest import AMapServiceError
from ..services.attraction_candidates import select_candidates


def build_travel_tools(request: TripRequest, *, allow_hotels: bool, search_pois, get_forecast):
    city = request.city

    @tool
    async def search_attractions(keyword: str) -> str:
        """按关键词搜索当前城市的真实景点。可换关键词反复搜索，例如博物馆、山水、亲子。"""
        try:
            pois = await search_pois(city, keyword, 10)
            pois, candidate_notes = select_candidates(pois, request, keyword)
            from ..services.visitor_access import candidate_reference
            pois = [{**poi, 'admission_reference': candidate_reference(city, poi)} for poi in pois]
            return json.dumps({"kind": "attractions", "keyword": keyword, "pois": pois, "candidate_notes": candidate_notes}, ensure_ascii=False)
        except AMapServiceError as exc:
            return json.dumps({'kind': 'attractions', 'keyword': keyword, 'error': str(exc),
                               'connection_failed': exc.code in {'network', 'timeout'}}, ensure_ascii=False)
        except RuntimeError as exc:
            return json.dumps({"kind": "attractions", "keyword": keyword, "error": str(exc)}, ensure_ascii=False)

    @tool
    async def search_hotels(keyword: str) -> str:
        """按位置或档次搜索当前城市的真实酒店；只有需要住宿推荐时才调用。"""
        if not allow_hotels:
            from ..services.observability import record_event
            record_event('unneeded_day_trip_hotel_queries_skipped')
            return json.dumps({'kind':'hotels','pois':[], 'note':'本次一日游未要求住宿，无需查找或新增酒店；默认酒店档次不是住宿需求。'},ensure_ascii=False)
        try:
            pois = await search_pois(city, keyword, 8)
            return json.dumps({"kind": "hotels", "keyword": keyword, "pois": pois}, ensure_ascii=False)
        except RuntimeError as exc:
            return json.dumps({"kind": "hotels", "keyword": keyword, "error": str(exc)}, ensure_ascii=False)

    @tool
    async def search_restaurants(keyword: str) -> str:
        """按菜系、区域或早餐等关键词搜索当前城市的真实餐厅。"""
        try:
            pois = await search_pois(city, keyword, 10)
            return json.dumps({"kind": "restaurants", "keyword": keyword, "pois": pois}, ensure_ascii=False)
        except RuntimeError as exc:
            return json.dumps({"kind": "restaurants", "keyword": keyword, "error": str(exc)}, ensure_ascii=False)

    @tool
    async def check_weather() -> str:
        """查询当前城市短期天气；远期日期无可靠预报，不要猜测。"""
        if date.fromisoformat(request.start_date) > date.today() + timedelta(days=3):
            return json.dumps({"kind": "weather", "forecasts": [], "note": "远期日期暂无可靠预报"}, ensure_ascii=False)
        try:
            forecasts = await get_forecast(city)
            matching = [item for item in forecasts if request.start_date <= item.get("date", "") <= request.end_date]
            return json.dumps({"kind": "weather", "forecasts": matching}, ensure_ascii=False)
        except RuntimeError as exc:
            return json.dumps({"kind": "weather", "forecasts": [], "error": str(exc)}, ensure_ascii=False)

    @tool
    async def read_reference(source_id: str, offset: int = 0) -> str:
        """读取原攻略正文，每次最多4000字。source_id来自参考来源列表，legacy读取旧攻略；offset用于继续阅读。"""
        text = request.reference_content or "" if source_id == "legacy" else next((s.text for s in request.reference_sources if s.id == source_id), "")
        offset = max(0, offset)
        return json.dumps({"source_id": source_id, "text": text[offset:offset+4000], "has_more":len(text)>offset+4000}, ensure_ascii=False)

    return [search_attractions, search_hotels, search_restaurants, check_weather, read_reference]


def check_attraction_connection(messages):
    """A transport outage cannot be fixed by changing the search terms."""
    failures = 0
    for message in messages:
        try:
            result = json.loads(message.content)
        except (TypeError, ValueError):
            continue
        if isinstance(result, dict) and result.get('kind') == 'attractions':
            if not result.get('connection_failed'):
                return
            failures += 1
    if failures:
        raise AMapServiceError('network', '高德景点查询连接失败，请检查网络或代理后重试。', True)


async def execute_tool_round(tool_node, state: dict, progress) -> dict:
    """Report actual calls and count an entire batch as one graph round."""
    from ..services.observability import record_event
    record_event('agent_tool_rounds')
    if state.get('prefetch_pending'):
        record_event('agent_prefetch_batches')
    if progress:
        calls = getattr(state["messages"][-1], "tool_calls", None) or []
        keywords = [str(c.get("args", {}).get("keyword", "")) for c in calls if c.get("args", {}).get("keyword")]
        await progress("查找真实地点" + (f"：{'、'.join(keywords[:4])}" if keywords else ""))
    result = await tool_node.ainvoke(state)
    return {"messages": result["messages"], "tool_rounds": state.get("tool_rounds", 0) + 1, "prefetch_pending": False}
