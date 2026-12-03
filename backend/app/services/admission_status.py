"""Separate the cost of entry from the need to reserve it.

Only reviewed evidence for the exact POI and visit date produces a label.
No inference from provider search results, category, missing prices or recorded bookings.
"""
from datetime import date, datetime, timedelta

from .admission_guides import admission_guide
from .visitor_access import CHINA, REFERENCE_DAYS, matching_policy

TAIZIWAN = dict(
    key="taiziwan",
    city="杭州",
    poi_id="B023B02074",
    names=("杭州西湖风景名胜区-太子湾公园", "太子湾公园"),
    bounds=(120.134, 30.217, 120.151, 30.234),
)
TAIZIWAN_SOURCE = "https://www.ehangzhou.gov.cn/2021-04/22/c_276895.htm"
TAIZIWAN_REVIEWED = date(2026, 12, 3)


def admission_status(city, place, visit_date, *, now=None):
    now = now or datetime.now(CHINA)
    if now.tzinfo is None:
        raise ValueError("Reference time must have a timezone")
    today = now.astimezone(CHINA).date()
    visiting = date.fromisoformat(visit_date) if isinstance(visit_date, str) else visit_date
    result = dict(visit_date=visiting.isoformat(), ticket="unverified",
                  reservation="unverified", source_name=None, source_url=None,
                  reviewed_on=None, valid_until=None, note=None)
    if matching_policy(city, place, policies=(TAIZIWAN,)):
        valid_until = TAIZIWAN_REVIEWED + timedelta(days=REFERENCE_DAYS)
        if TAIZIWAN_REVIEWED <= today <= valid_until and today <= visiting <= valid_until:
            result.update(ticket="free", source_name="杭州政府英文门户",
                          source_url=TAIZIWAN_SOURCE, reviewed_on=TAIZIWAN_REVIEWED.isoformat(),
                          valid_until=valid_until.isoformat(),
                          note="公园常规入园免费，不含园内项目或活动；花展、限流等临时预约要求以参观日公告为准。")
        return result

    policy = matching_policy(city, place)
    if not policy or today > visiting:
        return result
    guide = admission_guide(city, place, visiting, now=now)
    if not guide or guide["status"] != "reviewed" or visiting.isoformat() > guide["valid_until"]:
        return result
    if policy["key"] in ("national", "palace"):
        result.update(ticket="free" if policy["key"] == "national" else "paid",
                      reservation="required", source_name=guide["source_name"],
                      source_url=guide["sources"][0]["url"], reviewed_on=guide["reviewed_on"],
                      valid_until=guide["valid_until"],
                      note="常规入馆规则，具体票种、减免与临时调整以馆方公告为准。不代表有余票或已预约。")
    return result


def trip_admissions(plan, *, now=None):
    now = now or datetime.now(CHINA)
    return {day.date: {place.item_id: admission_status(plan.city, place, day.date, now=now)
                       for place in day.attractions} for day in plan.days}
