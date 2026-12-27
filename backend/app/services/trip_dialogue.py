"""Scoped dialogue over a saved plan. Only exact requests enter these paths."""
import re
from datetime import datetime, timedelta, timezone

from .amap_rest import AMapServiceError, search_nearby_restaurants
from .cost_breakdown import build_cost_report
from .daily_limits import _number
from .meal_service import meal_service
from .meal_timing import WINDOWS
from .opening_hours import parse_place_hours
from .restaurant_candidates import automatic_restaurant
from .schedule_validator import display_name, stops_for_day

DAY = r'第([0-9一二两三四五六七八九十]{1,3})天'
SLOTS = {'早餐': 'breakfast', '午餐': 'lunch', '午饭': 'lunch', '晚餐': 'dinner', '晚饭': 'dinner'}
SWAP = re.compile(r'(?:请|帮我)?(?:把|将)?' + DAY + r'(?:和|与|跟)' + DAY + r'(?:的)?(?:行程|安排)?(?:互换|交换|对调|调换)(?:一下|吧)?')
DINING = re.compile(DAY + r'[，,]?(?:的)?(早餐|午餐|午饭|晚餐|晚饭)(?:不想吃这家(?:店)?|换一家|换家店|有什么替代餐厅|还有什么推荐|换个餐厅)')
RAIN = re.compile(r'(?:如果)?(?:' + DAY + r'|(明天))(?:如果)?下雨(?:了)?(?:呢|怎么办|有什么室内备选)')
WHY = re.compile(r'(?:' + DAY + r'[，,]?)?为什么(?:会)?(?:推荐|安排)(.+?)(?:呢)?')
SAVING = re.compile(r'(?:这趟旅行|这次旅行|这趟行程|这次行程)?(?:能否|能不能|可以|能|如何|怎么)(?:再)?(?:便宜|节省|省下|省)(\d{1,7})[元块](?:钱)?(?:吗)?')
ASK_MEAL = '想换哪一天的哪一餐？例如“第二天午餐”。'


def compact(text):
    return re.sub(r'\s+', '', text).rstrip('。？?!！')


def saving_answer(plan, request, target):
    report = build_cost_report(plan, request)
    kinds = {'hotels': ('住宿', '比较相同日期、房型和税费口径的酒店'),
             'meals': ('餐饮', '优先换掉高价餐厅，保留三餐'),
             'transport': ('市内交通', '把相邻景点放在同一天，减少往返'),
             'attractions': ('门票', '比较未预订景点的官方票种，先核实优惠资格')}
    parts = [f'{title}约 ¥{report["totals"][kind]:g}' for kind, (title, _) in kinds.items()
             if report['totals'][kind] > 0]
    adjustable = {key: sum(row['amount'] or 0 for row in report['lines']
                           if row['kind'] == key and not row.get('booking_id')) for key in kinds}
    best = max(adjustable, key=adjustable.get)
    tip = kinds[best][1] if adjustable[best] else '先补充住宿和餐费报价'
    details = '、'.join(parts) or '没有可汇总的已知价格'
    unknown = f"另有 {report['unknown_count']} 项价格未知。" if report['unknown_count'] else ''
    assumptions = '。'.join(report['assumptions'])
    return (f'目的地内已列费用参考小计 ¥{report["known_total"]:g}（{details}）。{unknown}'
            + (assumptions + '。' if assumptions else '')
            + f'要省 ¥{target}，建议{tip}。没有同条件替代报价，暂不能确认能省到目标金额。')


def reason(plan, request, match):
    number = _number(match[1]) if match[1] else None
    found = [(day, p) for i, day in enumerate(plan.days, 1) if number is None or i == number
             for p in day.attractions if compact(p.name) == match[2]]
    if len(found) != 1:
        return '请指定日期和完整景点名，例如“第二天为什么推荐西湖博物馆？”'
    day, place = found[0]
    stops = stops_for_day(day.model_copy(deep=True))
    index = next(i for i, stop in enumerate(stops) if stop['id'] == place.item_id)
    nearby = ' → '.join(display_name(s) for s in stops[max(0, index-1):index+2])
    from .visit_advice import OPERATIONAL_CLAIM
    note = place.description.strip()
    focus = f'行程备注里提到「{note[:120]}」。' if note and not OPERATIONAL_CLAIM.search(note) else ''
    themes = {'历史文化': ('博物馆', '古迹', '古镇', '纪念馆', '遗址', '寺', '故宫'),
              '自然风光': ('湿地', '公园', '山', '湖', '森林', '海滩'),
              '艺术展览': ('美术馆', '艺术馆', '展览馆')}
    label = (place.category or '') + place.name
    theme = next((pref for pref in request.preferences if any(tag in label for tag in themes.get(pref, ()))), None)
    fit = f'从地点名称和类别看，它符合你喜欢的「{theme}」。' if theme else ''
    return f'{fit}{focus}第 {day.day_index+1} 天的安排是 {nearby}。{place.name}预留了 {place.visit_duration} 分钟。'


async def rain_answer(plan, match):
    from .weather_advice import classify, INDOOR_TYPES
    if match[2]:
        tomorrow = (datetime.now(timezone(timedelta(hours=8))).date() + timedelta(days=1)).isoformat()
        day = next((d for d in plan.days if d.date == tomorrow), None)
    else:
        n = _number(match[1])
        day = plan.days[n-1] if n and n <= len(plan.days) else None
    if not day:
        return '这个日期不在行程内，请指定第几天需要雨天备选。'
    anchor = next((p for p in day.attractions if not p.locked and not p.has_time_constraint
                   and classify(p) == 'outdoor' and not any(b.status == 'recorded' and b.day_date == day.date
                   and b.item_id == p.item_id for b in plan.ticket_bookings)), None)
    if not anchor:
        return '当天没有识别到可灵活替换的户外景点，已锁定或预约的安排保持不变。'
    pois = await search_nearby_restaurants(anchor.location.longitude, anchor.location.latitude, '', 5000, INDOOR_TYPES)
    used = {p.name for d in plan.days for p in d.attractions}
    options = []
    for p in pois:
        rule = parse_place_hours(p, day.date)
        if p.get('poi_id') and p.get('name') and p['name'] not in used and not (rule.closed or rule.outside_weekday):
            options.append(p['name'])
            used.add(p['name'])
        if len(options) == 3:
            break
    if not options:
        return f'{anchor.name}附近暂未查到合适的室内备选。'
    return f'如果 {day.date} 下雨，{anchor.name}附近可考虑{"、".join(options)}。这是雨天预案，开放和预约需另行确认，行程未修改。'


def named_meal(plan, query):
    # resolveStop in the timeline sends the selected name instead of “这家店”.
    match = re.fullmatch(DAY + r'[，,]?不想吃(.+)', query)
    if match:
        n = _number(match[1])
        if n and n <= len(plan.days):
            meals = [m for m in plan.days[n-1].meals if compact(m.restaurant or m.name) == match[2]]
            if len(meals) == 1:
                slot = next((key for key, value in SLOTS.items() if meals[0].type == value), None)
                if slot:
                    return f'第{n}天{slot}换一家'
            if meals:
                return ''
    return query


async def meal_choices(plan, request, match):
    from ..agents.langgraph_planner import _restaurant_score, _poi_location, _distance_km
    number, slot = _number(match[1]), match[2]
    if not number or number > len(plan.days):
        return '请指定已有行程的日期。', []
    day = plan.days[number-1]
    meals = [m for m in day.meals if m.type == SLOTS[slot]]
    if len(meals) != 1 or not meals[0].location:
        return '这餐没有唯一可定位的餐厅，请在编辑行程中指定。', []
    meal = meals[0]
    if meal.locked:
        return '这家餐厅已锁定，请先解锁。', []
    loc = meal.location
    results = await search_nearby_restaurants(loc.longitude, loc.latitude)
    used = {m.restaurant or m.name for d in plan.days for m in d.meals}
    ids = {m.poi_id for d in plan.days for m in d.meals if m.poi_id}
    eligible = []
    for p in results:
        if (not p.get('poi_id') or p['poi_id'] in ids or not p.get('name') or p['name'] in used
                or not p.get('coordinates') or not automatic_restaurant(p, meal.type,
                    visit_parent_ids={a.poi_id for a in day.attractions if a.poi_id})):
            continue
        hours = meal_service(p, day, meal.type, request)
        distance = _distance_km(loc, _poi_location(p))
        if hours != 'excluded' and distance <= 1.8:
            score = _restaurant_score(p, loc, meal.type, request) + (.25 if hours == 'unknown' else 0)
            eligible.append((score, p, distance, hours))
            ids.add(p['poi_id'])
    if not eligible:
        return '附近暂未找到适合这餐的替代餐厅，原安排保留。', []
    lines = [f'第{number}天{slot}，按距原店「{meal.restaurant or meal.name}」的直线距离标注：']
    choices = []
    for _, p, distance, hours in sorted(eligible, key=lambda row: row[0])[:3]:
        choices.append((number-1, meal, p))
        label = '营业时间待确认' if hours == 'unknown' else '登记时段可容纳用餐'
        address = f'（{p["address"]}）' if p.get('address') else ''
        lines.append(f'{len(choices)}. {p["name"]}{address} · 约{round(distance*1000)}米 · {label}')
    return '\n'.join(lines + ['回复“换第一家”可预览调整后的路线。']), choices


async def resolve(plan, request, text, history):
    """Return a read-only answer or a verified meal selection, otherwise defer."""
    query = compact(text)
    if match := SAVING.fullmatch(query):
        return saving_answer(plan, request, int(match[1])), None
    if match := WHY.fullmatch(query):
        if any(word in match[2] for word in ('，', ',', '顺便', '改成', '换成')):
            return None
        if match[2] in ('这个景点', '这里', '它') and history and len(history) >= 2:
            from .current_itinerary import focused_request
            question, answer = history[-2:]
            prior = compact(question.get('content', ''))
            last = re.fullmatch(DAY + r'[，,]?(.+?)(?:安排了多久|停留多久|游览多久)', prior)
            if last and not match[1] and question.get('role') == 'user' and answer.get('role') == 'assistant':
                verified = focused_request(plan, prior, request)
                if verified and not answer.get('changed') and verified[0] == answer.get('content'):
                    match = WHY.fullmatch(f'第{last[1]}天为什么推荐{last[2]}')
        if match[2] not in ('这个景点', '这里', '它') and not any(
                compact(p.name) == match[2] for d in plan.days for p in d.attractions):
            return None
        return reason(plan, request, match), None
    if query in ('不想吃这家店', '不想吃这家', '换一家餐厅'):
        return ASK_MEAL, None
    try:
        if match := RAIN.fullmatch(query):
            return await rain_answer(plan, match), None
        previous = history[-2:] if history and len(history) >= 2 else None
        selection = re.fullmatch(r'(?:那就|就)?(?:换成?|选)第([123一二三])家(?:吧)?', query)
        if previous:
            question, answer = previous
            if question.get('role') != 'user' or answer.get('role') != 'assistant' or answer.get('changed'):
                previous = None
        if previous and answer.get('content') == ASK_MEAL and re.fullmatch(DAY + r'(早餐|午餐|午饭|晚餐|晚饭)', query):
            query += '换一家'
        if selection and previous:
            query = compact(question.get('content', ''))
            if re.fullmatch(DAY + r'(早餐|午餐|午饭|晚餐|晚饭)', query):
                query += '换一家'
        query = named_meal(plan, query)
        if not query:
            return ASK_MEAL, None
        if match := DINING.fullmatch(query):
            if selection and not answer.get('content', '').endswith('回复“换第一家”可预览调整后的路线。'):
                return None
            reply, choices = await meal_choices(plan, request, match)
            if selection:
                n = _number(selection[1])
                if reply != answer.get('content') or n > len(choices):
                    return '候选餐厅或行程已有变化，请重新查询后再选择。', None
                return reply, choices[n-1]
            return reply, None
    except AMapServiceError:
        return '暂时无法核对附近地点，请稍后重试。原行程已保留。', None
    return None


def swap_visits(plan, match):
    """Keep dates, lodging and daily windows fixed. Move visits as a group."""
    numbers = [_number(value) for value in match.groups()]
    if numbers[0] == numbers[1] or not all(n and n <= len(plan.days) for n in numbers):
        raise ValueError(f'请选择两个不同的日期，当前行程共 {len(plan.days)} 天。')
    result = plan.model_copy(deep=True)
    a, b = [result.days[n-1] for n in numbers]
    for day in (a, b):
        # Generated meals carry earliest-start hints; retain them by visit ID.
        # Other clock constraints may be user edits and must not move silently.
        defaults = {m.item_id: WINDOWS[m.type][0] for m in day.meals if m.type in WINDOWS}
        custom_times = any(defaults.get(key) != value for key, value in day.planned_start_times.items())
        if (any(p.locked or p.has_time_constraint for p in day.attractions)
                or any(m.locked for m in day.meals) or custom_times
                or any(t.day_date == day.date and t.status == 'recorded' for t in plan.ticket_bookings)):
            raise ValueError('日期涉及锁定地点、指定时刻或预约，暂不能整天互换。')
    for day, source in ((a, plan.days[numbers[1]-1]), (b, plan.days[numbers[0]-1])):
        day.attractions = [p.model_copy(deep=True) for p in source.attractions]
        day.meals = [m.model_copy(deep=True) for m in source.meals]
        for p in [*day.attractions, *day.meals]:
            rule = parse_place_hours(p, day.date)
            if rule.closed or rule.outside_weekday:
                raise ValueError(f'{getattr(p, "restaurant", None) or p.name}在 {day.date} 的登记营业日不匹配，已保留原行程。')
        day.planned_start_times = dict(source.planned_start_times)
        day.visit_order = []
        if source.visit_order:
            visits = [s['id'] for s in stops_for_day(source.model_copy(deep=True)) if s['kind'] != 'hotel']
            if day.hotel and day.hotel.location:
                visits = [day.hotel.item_id + '-start', *visits, day.hotel.item_id + '-end']
            day.visit_order = visits
        day.schedule = None
        day.identify_visits()
    result.budget = None
    return result, [a, b]
