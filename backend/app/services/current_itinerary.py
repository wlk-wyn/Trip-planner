"""Read-only answers and revision context grounded in the saved itinerary."""
import re
from .schedule_validator import stops_for_day,display_name,minutes
from .schedule_integrity import check_integrity
from .daily_limits import _number


def timeline_reference(day,request=None):
    if day.schedule is None or check_integrity(day,request):return []
    rows=[]
    for item in day.schedule.items:
        start,end=item.start_time,item.end_time
        if (not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',start or '')
                or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',end or '')
                or minutes(end)<minutes(start) or (start==end and item.kind!='hotel')):
            start,end=None,None
        rows.append(dict(id=item.id,name=item.name,kind=item.kind,start_time=start,end_time=end,
                         suggested_duration_minutes=item.duration_minutes))
    return rows


def requested_pace_day(text):
    """The numbered day in the focused 'make this day easier' action."""
    match = re.fullmatch(r'(?:请)?(?:帮我)?(?:把|让)?第\s*([\d一二两三四五六七八九十]+)\s*天(?:的)?(?:行程)?(?:安排得?)?轻松(?:一点|一些|点)[。！! ]*', text.strip())
    if not match:
        match = re.fullmatch(r'第\s*([\d一二两三四五六七八九十]+)\s*天(?:的行程)?(?:感觉|有点|实在)?太(?:累|赶)了?[。！! ]*', text.strip())
    return _number(match[1]) if match else None


def pace_reference(day, timeline):
    """Summarize saved inter-stop routes; never infer walking inside a venue."""
    result = {'attractions': len(day.attractions), 'visit_minutes': sum(p.visit_duration for p in day.attractions),
              'route_minutes': None, 'walking_minutes': None, 'longest_legs': []}
    if not timeline or not day.schedule:
        return result
    segments = day.schedule.segments
    verified = [s for s in segments if s.status == 'verified' and s.duration_minutes is not None]
    result['longest_legs'] = [{'from': s.from_name, 'to': s.to_name, 'mode': s.mode, 'minutes': s.duration_minutes}
                              for s in sorted(verified, key=lambda s: s.duration_minutes, reverse=True)[:2]]
    if len(verified) != len(segments):
        return result
    result['route_minutes'] = sum(s.duration_minutes for s in segments)
    walking = 0
    for segment in segments:
        if segment.mode == 'walking':
            walking += segment.duration_minutes
        elif segment.mode == 'transit' and segment.legs:
            walks = [leg for leg in segment.legs if leg.kind == 'walk']
            if not walks or any(leg.duration_minutes is None for leg in walks):
                return result
            walking += sum(leg.duration_minutes for leg in walks)
        elif segment.mode != 'driving':
            return result
    result['walking_minutes'] = walking
    return result


def check_pace_change(old, new, request):
    old_buffer = old.buffer_minutes if old.buffer_minutes is not None else request.buffer_minutes
    new_buffer = new.buffer_minutes if new.buffer_minutes is not None else request.buffer_minutes
    if new_buffer < old_buffer:
        raise ValueError('请保留原交通缓冲，通过减少绕行或调整可选游览来放松节奏')
    main_meals = {m.type for m in old.meals if m.type in {'breakfast', 'lunch', 'dinner'}}
    if main_meals - {m.type for m in new.meals}:
        raise ValueError('请保留当天已安排的正餐，可以选择更顺路的餐厅')


def pace_change_note(before, after, request):
    notes = []
    for index, (old, day) in enumerate(zip(before.days, after.days)):
        if old == day:
            continue
        prior = pace_reference(old, timeline_reference(old, request))
        current = pace_reference(day, timeline_reference(day, request))
        lines = []
        for key, label, unit in [('attractions', '景点', '处'), ('visit_minutes', '建议游览', '分钟'),
                                 ('route_minutes', '路上交通', '分钟'), ('walking_minutes', '其中路段步行', '分钟')]:
            a, b = prior[key], current[key]
            if a is not None and b is not None and a != b:
                lines.append(f'{label}从 {a} {unit}变为 {b} {unit}')
        if current['walking_minutes'] is None or prior['walking_minutes'] is None:
            lines.append('步行变化待核实')
        elif current['walking_minutes'] == prior['walking_minutes']:
            lines.append('路段步行时间相同')
        if day.schedule and day.schedule.conflicts:
            lines.append('调整后仍有时间冲突')
        notes.append(f'第 {index + 1} 天：' + '，'.join(lines) + '。')
    return '\n'.join(notes)


_ROUTE_QUESTION = re.compile(
    r'(?:请问)?(?:第(?P<day>[零一二两三四五六七八九十\d]+)天|(?:day|d)(?P<number>\d+))(?:的)?'
    r'(?P<question>.+)', re.I)
_TOTAL_TIME = re.compile(r'(?:路上|交通|路程|坐车和步行)(?:时间|耗时)?(?:一共|总共|大概|大约|预计)?(?:要花|需要|要|花)?(?:多久|多长时间|多少分钟)')
_LONGEST_LEG = re.compile(r'哪(?:一)?段(?:路程|路线|路|交通)?(?:(?:时间|耗时)最长|(?:时间|耗时)?最久|最耗时)')
_HOW_TO_GO = r'(?:具体)?(?:怎么走|怎么坐车|怎么换乘|如何换乘|如何走)'
_LEG_NUM = r'[零一二两三四五六七八九十\d]+'
_NAMED_ROUTE = re.compile(
    rf'(?:请问)?(?:第(?P<day>{_LEG_NUM})天[，,]?)?从(?P<origin>[^，,。！？?]+?)'
    rf'到(?P<destination>[^，,。！？?]+?){_HOW_TO_GO}')


def _route_steps(day, index):
    schedule = day.schedule
    segment = schedule.segments[index]
    heading = f'{schedule.items[index].name} → {schedule.items[index + 1].name}'
    if segment.status != 'verified' or segment.duration_minutes is None:
        return f'{heading}：这段交通待核实，请重新校验路线。'
    modes = {'walk': '步行', 'drive': '驾车', 'rail': '铁路', 'bus': '公交', 'subway': '地铁'}
    lines = [f'{heading}，按保存的路线预计 {segment.duration_minutes} 分钟。']
    for leg in segment.legs:
        parts = [leg.line or modes[leg.kind]]
        if leg.direction:
            parts.append(f'往{leg.direction}方向')
        if leg.from_stop:
            parts.append(f'{leg.from_stop}上车')
        if leg.entrance:
            parts.append(f'{leg.entrance}进站')
        if leg.stops is not None:
            parts.append(f'{leg.stops} 站')
        if leg.to_stop:
            parts.append(f'{leg.to_stop}下车')
        if leg.exit:
            parts.append(f'{leg.exit}出站')
        if leg.distance_meters is not None and leg.kind == 'walk':
            parts.append(f'{leg.distance_meters} 米')
        if leg.duration_minutes is not None:
            parts.append(f'约 {leg.duration_minutes} 分钟')
        lines.append(f'{len(lines)}. ' + '，'.join(parts))
    if not segment.legs:
        mode = {'walking': '步行', 'transit': '公共交通', 'driving': '驾车'}.get(segment.mode, '交通')
        lines.append(f'已保存{mode}总耗时，暂无分段指引。')
    return '\n'.join(lines)


def _matching_stops(stops, query):
    if query in {'酒店', '住宿', '住处'}:
        return [i for i, stop in enumerate(stops) if stop['kind'] == 'hotel']
    names = [re.sub(r'\s+', '', display_name(stop)).casefold() for stop in stops]
    query = query.casefold()
    exact = [i for i, name in enumerate(names) if name == query]
    if exact or len(query) < 2:
        return exact
    return [i for i, name in enumerate(names) if query in name]


def _named_directions(plan, match, request):
    days = list(enumerate(plan.days, 1))
    if match['day']:
        number = _number(match['day'])
        if not number or number > len(days):
            return f'当前行程共 {len(days)} 天，请选择已有日期。'
        days = [days[number - 1]]
    matches = []
    for number, day in days:
        stops = stops_for_day(day.model_copy(deep=True))
        starts = _matching_stops(stops, match['origin'])
        ends = _matching_stops(stops, match['destination'])
        if starts and ends:
            matches.append((number, day, stops, starts, ends))
    if not matches:
        return None
    if len(matches) > 1:
        choices = '、'.join(f'第 {item[0]} 天' for item in matches)
        return f'{choices}都有这两个地点。你想查哪天？可以在问题前加上「第几天」。'

    number, day, stops, starts, ends = matches[0]
    for query, indices in [(match['origin'], starts), (match['destination'], ends)]:
        names = list(dict.fromkeys(display_name(stops[i]) for i in indices))
        if len(names) > 1:
            return f'第 {number} 天有多个地点符合「{query}」：' + '、'.join(names) + '。请用地点全名再问一次。'
    pairs = [(a, b) for a in starts for b in ends if a < b]
    if not pairs:
        return f'第 {number} 天没有按这个方向连接两地的已排行程。'
    if len(pairs) > 1 or match['origin'] == match['destination']:
        return f'第 {number} 天有重复的停靠地点。可以指定路段，例如「第 {number} 天第 1 段怎么走」。'
    if not day.schedule or check_integrity(day, request):
        return f'第 {number} 天的交通记录与当前路线尚未核对，请先重新校验。'

    start, end = pairs[0]
    steps = [_route_steps(day, i) for i in range(start, end)]
    if len(steps) == 1:
        return f'第 {number} 天：{steps[0]}'
    via = '、'.join(item.name for item in day.schedule.items[start + 1:end])
    segments = day.schedule.segments[start:end]
    known = [s.duration_minutes for s in segments if s.status == 'verified' and s.duration_minutes is not None]
    if len(known) == len(segments):
        timing = f'各段交通合计约 {sum(known)} 分钟，不含中途停留。'
    else:
        timing = f'有 {len(segments) - len(known)} 段交通耗时待核实，全程交通时间待确认。'
    return '\n\n'.join([f'第 {number} 天按行程依次途经{via}。{timing}', *steps])


def saved_directions_answer(plan, text, request, history):
    compact = re.sub(r'\s+', '', text).rstrip('。？?!！')
    named = _NAMED_ROUTE.fullmatch(compact)
    if named:
        return _named_directions(plan, named, request)
    explicit = re.fullmatch(rf'第({_LEG_NUM})天(?:的)?第({_LEG_NUM})段(?:路)?{_HOW_TO_GO}', compact)
    if explicit:
        day_number, leg_number = map(_number, explicit.groups())
        if not day_number or not 1 <= day_number <= len(plan.days):
            return f'当前行程共 {len(plan.days)} 天，请选择已有日期。'
        day = plan.days[day_number - 1]
        if not day.schedule or check_integrity(day, request):
            return '当天的交通记录与路线尚未核对，请先重新校验。'
        if not leg_number or not 1 <= leg_number <= len(day.schedule.segments):
            return f'第 {day_number} 天有 {len(day.schedule.segments)} 段地点间交通。'
        return _route_steps(day, leg_number - 1)
    if not re.fullmatch(rf'(?:那|请问)?(?:这|那)(?:一)?段(?:路)?{_HOW_TO_GO}', compact):
        return None
    if history and len(history) >= 2:
        question, reply = history[-2:]
        if question.get('role') == 'user' and reply.get('role') == 'assistant':
            previous = question.get('content', '')
            # Resolve only the immediately preceding saved-route answer. A manual
            # edit may have changed the longest leg without adding a chat turn.
            summary, leg = _saved_route_summary(plan, previous, request)
            if leg is not None and summary == reply.get('content'):
                return _route_steps(*leg)
    return '你想看哪一段？可以说「第 2 天第 1 段怎么走」。'


def saved_route_answer(plan, text, request):
    answer, _ = _saved_route_summary(plan, text, request)
    return answer


def _saved_route_summary(plan, text, request):
    compact = re.sub(r'\s+', '', text).rstrip('。？?!！')
    match = _ROUTE_QUESTION.fullmatch(compact)
    if not match:
        return None, None
    # Match the whole question so live traffic requests, recommendations and
    # compound edit requests still reach the agent.
    clauses = re.split(r'[，,、？?]|以及', match['question'])
    if not all(_TOTAL_TIME.fullmatch(c) or _LONGEST_LEG.fullmatch(c) for c in clauses):
        return None, None
    number = _number(match['day'] or match['number'])
    if number is None or not 1 <= number <= len(plan.days):
        return f'当前行程共 {len(plan.days)} 天，请选择已有日期。', None
    day = plan.days[number - 1]
    if not day.schedule or check_integrity(day, request):
        return f'第 {number} 天还没有与当前路线匹配的交通记录，请先重新校验当天路线。', None
    segments = day.schedule.segments
    if not segments:
        return f'第 {number} 天没有地点之间的交通路段。', None
    known = [(i, s.duration_minutes) for i, s in enumerate(segments)
             if s.status == 'verified' and s.duration_minutes is not None]
    missing = len(segments) - len(known)
    if not known:
        return f'第 {number} 天的 {missing} 段交通耗时均待核实。', None
    total = sum(duration for _, duration in known)
    i, duration = max(known, key=lambda row: row[1])
    items = day.schedule.items
    if missing:
        summary = f'已查询的 {len(known)} 段合计 {total} 分钟，另有 {missing} 段待核实。'
    else:
        summary = f'{len(segments)} 段交通预计共 {total} 分钟。'
    longest = '已查询路段中最久的是' if missing else '最久的是'
    return f'按第 {number} 天保存的路线，{summary}{longest}{items[i].name} → {items[i + 1].name}，约 {duration} 分钟。', (day, i)


def saved_places_answer(plan,text):
    text=(text or '').strip()
    if re.search(r'推荐|建议|增加|添加|换|修改|调整|改成|改为|重新|优化|能否|可以|合适|怎么样|怎么|为何|为什么|删|移到|移动',text):return None
    if re.search(r'预约|开放|门票|免费|收费|费用|价格|多少钱|花费|多久|交通|耗时|附近|值得|亲子|室内|室外|美食|好吃|除了|除去|只列|只看|不在|没在|还没|未|今天|明天|后天|昨天|上午|下午|晚上|周[一二三四五六日天]|星期|\d+月|\d{4}-\d',text):return None
    if not re.search(r'哪些.{0,5}(?:景点|地方|地点)|(?:景点|地方|地点).{0,5}有哪些',text):return None
    if not re.search(r'当前|目前|现在|行程|安排|每天|每日|各天|第[\d一二两三四五六七八九十]+天|Day\s*\d|D\d',text,re.I):return None
    days=re.findall(r'第([\d一二两三四五六七八九十]+)天|Day\s*(\d+)|\bD(\d+)\b',text,re.I)
    requested={_number(next(v for v in group if v)) for group in days}
    if requested:
        selected=[d for d in plan.days if d.day_index+1 in requested]
        if len(selected)!=len(requested):return f'当前保存的行程共{len(plan.days)}天，请选择已有日期查看。'
    else:selected=plan.days
    lines=['按当前保存的地点列表，实际安排如下：']
    for day in selected:
        reference=timeline_reference(day)
        items={item['id']:item for item in reference}
        visits=[]
        for stop in stops_for_day(day.model_copy(deep=True)):
            if stop['kind']!='attraction':continue
            item=items.get(stop['id'])
            clock=f'（已保存计划 {item["start_time"]}—{item["end_time"]}）' if item and item['start_time'] and item['end_time'] else '（时间待校验）'
            visits.append(display_name(stop)+clock)
        lines.append(f'第{day.day_index+1}天（{day.date}）：'+('；'.join(visits) if visits else '暂无景点安排')+'。')
        if reference and day.schedule.conflicts:lines.append('这一天仍有时间冲突，请查看时间线提示。')
    lines.append('以上为已保存的计划参考，不代表实际到达或预约成功；每日出发窗口不是入园时刻。')
    return '\n'.join(lines)


_NUMBERED_DAY = re.compile(r'(?:请问|请|帮我)?第([0-9一二两三四五六七八九十]{1,3})天[，,]?(.+)')


def focused_request(plan, text, request):
    """Return (answer, operation, day index) only for exact, single-day requests."""
    compact = re.sub(r'\s+', '', text).rstrip('。？?!！')
    compact = re.sub(r'^(?:请|帮我)?把(第[0-9一二两三四五六七八九十]{1,3}天)的?', r'\1把', compact)
    match = _NUMBERED_DAY.fullmatch(compact)
    if not match:
        return None
    number = _number(match[1])
    if not number or number > len(plan.days):
        return None
    index = number - 1
    day, query = plan.days[index], match[2]
    if query in ('几点出发', '什么时候出发', '几点结束', '几点回酒店'):
        rows = timeline_reference(day, request)
        if not rows or day.schedule.status != 'feasible':
            return '当天的时间安排尚未确认，请先重新校验路线。', None, index
        first = query.endswith('出发')
        item = rows[0 if first else -1]
        if query == '几点回酒店' and item['kind'] != 'hotel':
            return '当天没有保存返回酒店的时间。', None, index
        time = item['start_time' if first else 'end_time']
        if not time:
            return '当天没有可靠的时间记录，请重新校验路线。', None, index
        action = ('从住宿出发' if item['kind'] == 'hotel' else '开始第一站') if first else '结束行程'
        return f"第 {number} 天按计划 {time} {action}（{item['name']}）。", None, index

    duration = re.fullmatch(r'(.+?)(?:安排了多久|停留多久|游览多久)', query)
    if duration:
        rows = timeline_reference(day, request)
        matches = [row for row in rows if row['kind'] != 'hotel'
                   and re.sub(r'\s+', '', row['name']) == duration[1]]
        if len(matches) == 1:
            row = matches[0]
            return f"第 {number} 天，{row['name']}计划停留 {row['suggested_duration_minutes']} 分钟。", None, index
        if len(matches) > 1:
            return '当天有多个同名地点，请说明具体时段。', None, index
        return None

    if '?' in text or '？' in text:
        return None
    change = re.fullmatch(r'(?:请|帮我)?把(.+?)(?:的)?(?:游览时长|停留时间|游览时间)?(?:改为|改成|调整为)([0-9]{1,4})分钟', query)
    remove = re.fullmatch(r'(?:请|帮我)?(?:删除|移除|删掉)(.+)', query)
    if not change and not remove:
        return None
    name = (change or remove)[1]
    places = [p for p in day.attractions if re.sub(r'\s+', '', p.name) == name]
    if not places:
        return None
    if len(places) != 1:
        return '当天有多个同名景点，请在编辑行程中选择具体地点。', None, index
    place = places[0]
    if place.locked or place.has_time_constraint:
        return '该景点已锁定或有固定预约，请先核对时间限制。', None, index
    if remove and len(day.attractions) == 1:
        return '当天需要至少保留一个景点，可以换成其他地点。', None, index
    op = dict(date=day.date, item_id=place.item_id, kind='attraction')
    if change:
        minutes_requested = int(change[2])
        if not 1 <= minutes_requested <= 1440:
            return '请指定 1 到 1440 分钟的游览时长。', None, index
        if minutes_requested == place.visit_duration:
            return f'{place.name}已经安排了 {minutes_requested} 分钟。', None, index
        op.update(action='update_visit', visit_duration=minutes_requested)
        reply = f'第 {number} 天，{place.name}的游览时长调整为 {minutes_requested} 分钟。'
    else:
        op.update(action='remove')
        reply = f'第 {number} 天，移除{place.name}。'
    return reply, op, index


def focused_followup(plan, text, request, history):
    """Resolve only the last exchange, rechecking its answer against today's saved plan."""
    compact = re.sub(r'\s+', '', text)
    next_day = re.fullmatch(r'(?:那|那么)?第([0-9一二两三四五六七八九十]{1,3})天呢[？?。]?', compact)
    duration = re.fullmatch(r'(?:那|那么)?(?:就)?(?:把它|把这一站)?(?:改成|改为|调整为)([0-9]{1,4})分钟(?:吧)?[。！!]?', compact)
    if not (next_day or duration) or not history or len(history) < 2:
        return None
    question, reply = history[-2:]
    if question.get('role') != 'user' or reply.get('role') != 'assistant' or reply.get('changed'):
        return None
    previous = question.get('content') or ''
    prior = _NUMBERED_DAY.fullmatch(re.sub(r'\s+', '', previous).rstrip('。？！?!'))
    if not prior:
        return None
    if next_day:
        if prior[2] not in ('几点出发', '什么时候出发', '几点结束', '几点回酒店'):
            return None
        target = _number(next_day[1])
        if not target or target > len(plan.days):
            return f'当前行程共 {len(plan.days)} 天，请选择已有日期。', None, 0
        resolved = f'第{target}天{prior[2]}'
    else:
        place = re.fullmatch(r'(.+?)(?:安排了多久|停留多久|游览多久)', prior[2])
        if not place:
            return None
        resolved = f'第{prior[1]}天，把{place[1]}改为{duration[1]}分钟'

    verified = focused_request(plan, previous, request)
    if not verified or verified[0] != reply.get('content'):
        return '上次回答与当前行程无法核对，请重新指定日期和地点。', None, 0
    if duration:
        day = plan.days[verified[2]]
        rows = [item for item in timeline_reference(day, request)
                if re.sub(r'\s+', '', item['name']) == place[1]]
        if len(rows) != 1 or rows[0]['kind'] != 'attraction':
            return '请明确指定要调整的景点和日期。', None, verified[2]
        if not any(p.item_id == rows[0]['id'] and p.visit_duration == rows[0]['suggested_duration_minutes']
                   for p in day.attractions):
            return '景点或停留时长已变化，请重新选择。', None, verified[2]
    return focused_request(plan, resolved, request)
