"""Validate only fresh public planning requests, never saved historical trips."""
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo


def planning_today():
    return datetime.now(ZoneInfo('Asia/Shanghai')).date()


def validate_new_trip_dates(request):
    try:
        if not all(re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) for value in (request.start_date, request.end_date)):
            raise ValueError()
        start, end = date.fromisoformat(request.start_date), date.fromisoformat(request.end_date)
    except (TypeError, ValueError):
        raise ValueError('请填写有效的出发和返程日期（YYYY-MM-DD）') from None
    if start < planning_today():
        raise ValueError('出发日期已经过去，请重新选择日期；已保存的历史行程仍可查看和编辑')
    days = (end - start).days + 1
    if not 1 <= days <= 30:
        raise ValueError('返程不能早于出发，旅行天数须为1至30天')
    if request.travel_days != days:
        raise ValueError('旅行天数与起止日期不一致，请重新确认日期')
