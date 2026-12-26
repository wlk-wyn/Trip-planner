"""Resolve model-selected places and preserve facts when a trip is revised."""
import json
from datetime import date, timedelta
from typing import Optional

from langchain_core.messages import BaseMessage, ToolMessage

from ..models.schemas import TripPlan, TripRequest
from ..services.fact_evidence import fact_state
from ..services.reference_service import normalized


def _poi_key(poi):
    return poi.get("poi_id") or (poi["name"], tuple(poi["coordinates"]))


def _poi_from_place(name: str, address: str, location, poi_id: str = "") -> Optional[dict]:
    if not location:
        return None
    return {
        "name": name, "address": address or "", "poi_id": poi_id,
        "coordinates": [location.longitude, location.latitude],
    }


def _evidence(messages: list[BaseMessage], current: Optional[TripPlan]) -> dict:
    buckets: dict[str, dict[str | tuple, dict]] = {
        "attractions": {}, "hotels": {}, "restaurants": {},
    }
    if current:
        for day in current.days:
            for kind, places in (("attractions", day.attractions), ("hotels", [day.hotel] if day.hotel else []),
                                 ("restaurants", day.meals)):
                for place in places:
                    name = getattr(place, "restaurant", None) or place.name
                    poi = _poi_from_place(name, place.address, place.location, place.poi_id)
                    if not poi:
                        continue
                    if kind != "hotels":
                        parent = fact_state(place, "parent")
                        if parent["source"] == "amap" and parent["status"] == "recent_reference":
                            poi["parent_poi_id"] = place.parent_poi_id
                            poi["observed_at"] = parent["recorded_at"]
                    buckets[kind][_poi_key(poi)] = poi
    weather = json.dumps([{'date':w.date,'dayweather':w.day_weather,'nightweather':w.night_weather,
                           'daytemp':w.day_temp,'nighttemp':w.night_temp,'daywind':w.wind_direction,'daypower':w.wind_power,
                           'source':w.source,'observed_at':w.observed_at,'report_time':w.report_time,'adcode':w.adcode}
                          for w in current.weather_info if w.source=='amap'],ensure_ascii=False) if current else ''
    for message in messages:
        if not isinstance(message, ToolMessage):
            continue
        try:
            result = json.loads(message.content)
        except (TypeError, ValueError):
            continue
        kind = result.get("kind")
        if kind in buckets:
            for poi in result.get("pois", []):
                if poi.get("name") and poi.get("address") and poi.get("coordinates"):
                    buckets[kind][_poi_key(poi)] = poi
        elif kind == "weather":
            weather = json.dumps(result.get("forecasts", []), ensure_ascii=False)
    return {
        "by_id": {kind: {p["poi_id"]: p for p in pois.values() if p.get("poi_id")} for kind, pois in buckets.items()},
        "attractions_info": json.dumps(list(buckets["attractions"].values()), ensure_ascii=False),
        "hotels_info": json.dumps(list(buckets["hotels"].values()), ensure_ascii=False),
        "restaurants_info": json.dumps(list(buckets["restaurants"].values()), ensure_ascii=False),
        "weather_info": weather,
        "names": {kind: {p["name"] for p in pois.values()} for kind, pois in buckets.items()},
    }


def _place_fields(poi: dict) -> dict:
    fields = {"poi_id": poi.get("poi_id", ""), "name": poi["name"], "address": poi.get("address", ""),
              "location": {"longitude": poi["coordinates"][0], "latitude": poi["coordinates"][1]}}
    if poi.get("category"):
        fields["category"] = poi["category"]
    return fields


def expand_compact_plan(raw: dict, evidence: dict, request: TripRequest) -> dict:
    """Fill names/addresses/coordinates from searched POIs so the model only writes IDs.

    Entries that already carry a name (older full-plan output) pass through unchanged.
    """
    by_id = evidence.get("by_id", {})
    start = date.fromisoformat(request.start_date)
    plan = {**raw, "city": raw.get("city") or request.city, "start_date": raw.get("start_date") or request.start_date,
            "end_date": raw.get("end_date") or request.end_date, "travel_days": request.travel_days}
    days = []
    for index, raw_day in enumerate(raw.get("days") or []):
        if not isinstance(raw_day, dict):
            continue
        day = {**raw_day}
        day.setdefault("date", (start + timedelta(days=index)).isoformat())
        day.setdefault("transportation", request.transportation)
        day.setdefault("accommodation", request.accommodation)
        attractions = []
        for item in day.get("attractions") or []:
            if isinstance(item, dict) and item.get("poi_id") and not item.get("name"):
                poi = by_id.get("attractions", {}).get(item["poi_id"])
                if not poi:
                    raise ValueError(f"景点 poi_id「{item['poi_id']}」不在本次搜索结果中，请先搜索或改用结果中的 ID")
                item = {**item, **_place_fields(poi)}
            attractions.append(item)
        day["attractions"] = attractions
        hotel_id = day.pop("hotel_poi_id", None)
        if hotel_id:
            poi = by_id.get("hotels", {}).get(hotel_id)
            if not poi:
                raise ValueError(f"酒店 poi_id「{hotel_id}」不在本次搜索结果中，请先搜索酒店")
            day["hotel"] = _place_fields(poi)
            day["accommodation"] = poi["name"]
        meals = []
        for item in day.get("meals") or []:
            if isinstance(item, dict) and item.get("poi_id") and not (item.get("restaurant") or item.get("name")):
                poi = by_id.get("restaurants", {}).get(item["poi_id"])
                if not poi:
                    continue
                fields = _place_fields(poi)
                item = {**item, **fields, "restaurant": fields["name"], "name": ""}
            meals.append(item)
        day["meals"] = meals
        days.append(day)
    plan["days"] = days
    return plan


def _check_places(plan: TripPlan, evidence: dict) -> None:
    for day in plan.days:
        for attraction in day.attractions:
            if attraction.name not in evidence["names"]["attractions"]:
                raise ValueError(f"景点「{attraction.name}」未经地图查询核实，请先调用工具搜索")
        if day.hotel and day.hotel.name not in evidence["names"]["hotels"]:
            raise ValueError(f"酒店「{day.hotel.name}」未经地图查询核实，请先调用工具搜索")
        for meal in day.meals:
            name = meal.restaurant or meal.name
            if name and name not in evidence["names"]["restaurants"]:
                raise ValueError(f"餐厅「{name}」未经地图查询核实，请先调用工具搜索")


def check_reference_constraints(plan: TripPlan, request: TripRequest) -> None:
    places = [p for day in plan.days for p in [*day.attractions, *day.meals, *([day.hotel] if day.hotel else [])]]
    names = {normalized(getattr(p, "restaurant", None) or p.name) for p in places}
    for candidate in request.reference_candidates:
        name = candidate.place.name if candidate.place else candidate.name
        included = normalized(name) in names
        if included and candidate.place:
            included = any(
                normalized(getattr(p, "restaurant", None) or p.name) == normalized(name)
                and (not candidate.place.poi_id or not p.poi_id or candidate.place.poi_id == p.poi_id)
                and p.location is not None
                and abs(p.location.longitude - candidate.place.longitude) < 0.0001
                and abs(p.location.latitude - candidate.place.latitude) < 0.0001
                for p in places
            )
        if candidate.priority == "required" and not included:
            raise ValueError(f"必去地点「{name}」未安排，请补查并加入；不能静默丢弃")
        if candidate.priority == "ignored" and included:
            raise ValueError(f"用户已忽略「{name}」，请移除")


def restore_visit_details(working: TripPlan, current_plan: TripPlan) -> None:
    for day in working.days:
        previous = next((d for d in current_plan.days if d.date == day.date), None)
        if not previous:
            continue
        for fixed_place in previous.attractions:
            if fixed_place.has_time_constraint and not any(p.name == fixed_place.name and p.location == fixed_place.location for p in day.attractions):
                raise ValueError(f"请保留已有预约时间约束：{fixed_place.name}")
        day.start_time, day.end_time, day.buffer_minutes = previous.start_time, previous.end_time, previous.buffer_minutes
        old_places = [*previous.attractions, *previous.meals, *([previous.hotel] if previous.hotel else [])]
        for place in [*day.attractions, *day.meals, *([day.hotel] if day.hotel else [])]:
            old = next((p for p in old_places if type(p) is type(place) and p.name == place.name and p.location == place.location), None)
            if old:
                place.item_id = old.item_id
                place.locked = old.locked
                if hasattr(place, "fixed_start_time"):
                    place.fixed_start_time = old.fixed_start_time
                    place.entry_window = old.entry_window.model_copy(deep=True) if old.entry_window else None
                key = "ticket_price" if hasattr(place, "ticket_price") else "estimated_cost"
                setattr(place, key, getattr(old, key))
                place.cost_status, place.cost_source = old.cost_status, old.cost_source
                place.price_evidence = old.price_evidence.model_copy(deep=True) if old.price_evidence else None
                if fact_state(old, 'hours')['status'] == 'user_provided':
                    place.open_hours = old.open_hours
                    place.hours_evidence = old.hours_evidence.model_copy(deep=True)
