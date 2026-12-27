"""Select travel candidates using provider identity, not popularity inventions.

Parent links never establish admission. Only a nearby returned parent can
subsume an unrequested child; missing parents and explicit choices remain.
"""
import math
import re
from datetime import datetime, timezone
from .place_identity import normalized, parent_id

FACILITY = re.compile(r'(?:停车场|停车库|售票处|售票厅|检票口|售票窗口|游客服务中心|游客中心|管理处|管理办公室|公共厕所|卫生间|出入口|入口|出口)(?:[（(][^）)]*[）)])?$')


def requires_independent_stops(request):
    return bool(re.search(r'(?:最多|每天|每日).{0,8}(?:主体|独立)景点|(?:避免|不要|不).{0,10}重复.{0,10}(?:景点|园内|附属)', request.free_text_input or ''))


def candidate_scope_advice(pois, request, *, now=None):
    """Surface cross-query parent facts BEFORE drafting; never remove a candidate."""
    if not requires_independent_stops(request):
        return None
    from .fact_evidence import MAX_AGE_DAYS
    now = now or datetime.now(timezone.utc)
    by_id = {p.get('poi_id'): p for p in pois if p.get('poi_id')}
    pairs = []
    for child in by_id.values():
        parent = by_id.get(parent_id(child.get('parent_poi_id'), child.get('poi_id')))
        if not parent or not nearby_parent(child, parent):
            continue
        try:
            stamp = datetime.fromisoformat(child.get('observed_at', '').replace('Z', '+00:00'))
            if not stamp.tzinfo or not 0 <= (now-stamp).total_seconds() < MAX_AGE_DAYS['parent'] * 86400:
                continue
        except (ValueError, TypeError, AttributeError):
            continue
        visited, cursor = set(), child
        while cursor and cursor.get('poi_id') not in visited:
            visited.add(cursor.get('poi_id'))
            cursor = by_id.get(parent_id(cursor.get('parent_poi_id'), cursor.get('poi_id')))
        if cursor:
            continue  # Cyclic provider metadata cannot establish containment.
        pairs.append({'poi_id': child['poi_id'], 'parent_poi_id': parent['poi_id'],
                      'explicitly_requested': explicit_choice(child, request)})
    if not pairs:
        return None
    return {'observed_parent_pairs': pairs[:20],
            'guidance': '这些是已查询到的地图登记关系，不代表入内或预约保证。不要把未点名的景区整体和下属地点当作两个独立主体，也不要拆到不同天重复安排。多日游优先用已查到的不同具体游览点替代笼统景区名。明确点名、必去或用户指定的跨日安排应保留。最多N个是上限，不必凑满，可少选主体并放慢游览；不能为减少地点而丢弃必去要求。'}


def explicit_choice(poi, request=None, keyword=''):
    name = poi.get('name') or ''
    aliases = {normalized(name)}
    # A requested pavilion such as 养心殿 must survive a broad parent query.
    tail = re.split(r'[-—－]', name)[-1]
    if len(tail) >= 3:
        aliases.add(normalized(tail))
    text = normalized(keyword)
    if request:
        text += normalized('\n'.join([request.free_text_input or '', request.reference_content or '',
                                     *(s.text or '' for s in request.reference_sources)]))
        if request.reference_mode == 'strict':
            return True
        if any(c.priority == 'required' and ((c.place and c.place.poi_id == poi.get('poi_id'))
               or normalized(c.place.name if c.place else c.name) in aliases) for c in request.reference_candidates):
            return True
    return any(len(alias) >= 3 and alias in text for alias in aliases)


def nearby_parent(child, parent):
    try:
        x, y = child['coordinates'], parent['coordinates']
        if len(x) != 2 or len(y) != 2 or any(isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v) for v in [*x, *y]):
            return False
        if any(not -180 <= p[0] <= 180 or not -90 <= p[1] <= 90 for p in (x, y)):
            return False
        lat = math.radians((x[1] + y[1]) / 2)
        return math.hypot((x[0]-y[0])*111.32*math.cos(lat), (x[1]-y[1])*110.57) <= 5
    except (KeyError, TypeError, ValueError):
        return False


def select_candidates(pois, request=None, keyword=''):
    by_id = {p.get('poi_id'): p for p in pois if p.get('poi_id')}
    kept, notes = [], []
    for poi in pois:
        if explicit_choice(poi, request, keyword):
            kept.append(poi)
            continue
        name = poi.get('name') or ''
        category = poi.get('category') or ''
        if FACILITY.search(name) or any(word in category for word in ('停车场', '公共厕所')):
            notes.append(f'{name}为配套设施候选，未作为默认游览景点。')
            continue
        identity = parent_id(poi.get('parent_poi_id'), poi.get('poi_id'))
        parent = by_id.get(identity)
        seen, cursor = {poi.get('poi_id')}, parent
        cycle = False
        while cursor:
            if cursor.get('poi_id') in seen:
                cycle = True
                break
            seen.add(cursor.get('poi_id'))
            cursor = by_id.get(parent_id(cursor.get('parent_poi_id'), cursor.get('poi_id')))
        parent_is_facility = parent and (FACILITY.search(parent.get('name') or '') or any(w in (parent.get('category') or '') for w in ('停车场', '公共厕所')))
        if parent and not cycle and not parent_is_facility and nearby_parent(poi, parent):
            if request and request.travel_days > 1 and concrete_visit(poi):
                kept.append(poi)
                continue
            notes.append(f'{name}登记属于{parent["name"]}，本批默认保留主体景点；不代表已核实入内条件。')
            continue
        kept.append(poi)
    return kept, notes


def _overlapping_places(plan, request=None):
    from .fact_evidence import fact_state
    places = [(day, p) for day in plan.days for p in day.attractions]
    indexed = {p.poi_id: (day, p) for day, p in places if p.poi_id}
    for day, child in places:
        state = fact_state(child, 'parent')
        if state['source'] != 'amap' or state['status'] != 'recent_reference':
            continue
        entry = indexed.get(child.parent_poi_id)
        if not entry:
            continue
        parent_day, parent = entry
        a = {'coordinates': [child.location.longitude, child.location.latitude]}
        b = {'coordinates': [parent.location.longitude, parent.location.latitude]}
        if not nearby_parent(a, b):
            continue
        protected = child.locked or child.has_time_constraint or explicit_choice({'name': child.name, 'poi_id': child.poi_id}, request)
        yield day, child, parent_day, parent, protected


def overlap_issues(plan, request=None):
    return [dict(code='nested_attraction', severity='info' if protected else 'warning', day_index=day.day_index,
                 message=f'{child.name}登记属于{parent.name}，两者分别安排在第{day.day_index+1}天和第{parent_day.day_index+1}天；请合并游览范围或确认需要单独再访，避免重复计算游览和门票。')
            for day, child, parent_day, parent, protected in _overlapping_places(plan, request)]


def concrete_visit(poi):
    name = poi.get('name') or ''
    if not name or re.search(r'酒店|餐饮|住宅|停车场|交通设施|购物服务', poi.get('category') or '') or FACILITY.search(name) or re.search(r'停车|厕所|门票|售票|游客中心|服务点|出入口|[东西南北正]门$|码头售票', name):
        return False
    return bool(re.search(r'公园|植物园|湿地|博物馆|美术馆|纪念馆|展览馆|景区|景点|名胜|古迹|寺庙|园林|旅游景点',
                          poi.get('category') or name))


def refine_overlaps(plan, request, candidates):
    # Narrow a broad first-draft stop to another verified POI within it.
    from .initial_planning import has_day_instructions, _km
    from .opening_hours import parse_place_hours
    from .place_facts import apply_provider_facts
    from .fact_evidence import fact_state
    from ..models.schemas import Attraction, Location
    if (len(plan.days) < 2 or request.reference_mode != 'flexible' or has_day_instructions(request)
            or re.search(r'跨日|分两天|再访|重复去|重游|分开游', request.free_text_input or '')):
        return []
    visits = [p for day in plan.days for p in day.attractions]
    occupied = {p.poi_id for p in visits} | {p.parent_poi_id for p in visits}
    names = {normalized(p.name) for p in visits}
    ignored = [c for c in request.reference_candidates if c.priority == 'ignored']
    occupied.update(c.place.poi_id for c in ignored if c.place)
    names.update(normalized(c.place.name if c.place else c.name) for c in ignored)
    excluded = re.findall(r'(?:不去|避开|不要去|不想去|别去)([^，。！？、,\s]+)', request.free_text_input or '')
    required = re.findall(r'(?:必去|一定要去|必须去)([^，。！？、,\s]+)', request.free_text_input or '')
    notes = []
    pairs = list(_overlapping_places(plan, request))
    protected_ids = {p.poi_id for _, _, _, p, protected in pairs if protected}
    for day, child, root_day, root, protected in pairs:
        if (protected or root.parent_poi_id == child.poi_id or root.poi_id in protected_ids or root.locked or root.has_time_constraint
                or any(term in root.name for term in required)
                or root_day.visit_order or root_day.planned_start_times or root not in root_day.attractions
                or explicit_choice({'name': root.name, 'poi_id': root.poi_id}, request)
                or any(b.item_id == root.item_id for b in plan.ticket_bookings)):
            continue
        options = []
        for poi in candidates:
            identity = poi.get('poi_id')
            name = poi.get('name') or ''
            if (not identity or identity in occupied or normalized(name) in names
                    or parent_id(poi.get('parent_poi_id'), identity) != root.poi_id
                    or not concrete_visit(poi) or not poi.get('address')
                    or not nearby_parent(poi, {'coordinates': [root.location.longitude, root.location.latitude]})):
                continue
            if any(term in name for term in excluded) or normalized(re.split(r'[-—－]', name)[-1]) in names:
                continue
            rule = parse_place_hours(poi, root_day.date)
            if rule.closed or rule.outside_weekday:
                continue
            x, y = poi['coordinates']
            stop = Attraction(item_id=root.item_id, poi_id=identity, name=name, address=poi['address'],
                              location=Location(longitude=x, latitude=y), category=poi.get('category') or '景点',
                              visit_duration=root.visit_duration, description=f'在{root.name}内选择具体游览点，避免重复安排。')
            apply_provider_facts(stop, poi)
            if fact_state(stop, 'parent')['status'] != 'recent_reference':
                continue
            options.append(stop)
        if not options:
            continue
        anchor = root_day.hotel if root_day.hotel and root_day.hotel.location else root
        replacement = min(options, key=lambda p: _km(p, anchor))
        root_day.attractions[root_day.attractions.index(root)] = replacement
        root_day.description = ' → '.join(p.name for p in root_day.attractions)
        occupied.add(replacement.poi_id)
        names.add(normalized(replacement.name))
        notes.append(f'为避免与{child.name}重复，将{root.name}细化为{replacement.name}。')
    return notes


def validate_initial_candidates(plan, request):
    # Containment alone cannot forbid a separate visit (e.g. a large scenic
    # area across two days). Read checks flag scope; they never delete visits.
    for day in plan.days:
        for place in day.attractions:
            if FACILITY.search(place.name) and not explicit_choice({'name': place.name, 'poi_id': place.poi_id}, request):
                raise ValueError(f'{place.name}是配套设施候选，请选择真实游览主体；不能仅凭地图名称安排为独立景点')
    # A same-day parent/child pair is not two independent main destinations.
    # Only enforce this when the user explicitly asks for main/independent stops;
    # retain named, required, locked visits and legitimate separate-day scopes.
    if requires_independent_stops(request):
        for day, child, parent_day, parent, protected in _overlapping_places(plan, request):
            if day.date == parent_day.date and not protected:
                raise ValueError(f'{child.name}登记属于{parent.name}，同一天不能把两者计为两个独立主体景点；请选择一个主体或用已查询的其他地点替换，保留用户明确必去地点')
