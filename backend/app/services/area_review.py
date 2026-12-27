"""Optional one-day correction for a split scenic area in an unscheduled draft."""
import re
from collections import defaultdict

from .initial_planning import _area_membership, _km, has_day_instructions
from .attraction_candidates import concrete_visit, explicit_choice, separate_visits_requested, valid_coordinates, area_links, area_root, scenic_groups
from .opening_hours import parse_place_hours
from .place_identity import normalized, parent_id
from .place_facts import apply_provider_facts
from ..models.schemas import Attraction, Location


def area_options(plan, request, candidates):
    if (len(plan.days) < 2 or has_day_instructions(request) or separate_visits_requested(request)
            or request.reference_candidates or request.reference_content or request.reference_sources
            or plan.ticket_bookings or re.search(r'必去|必须|指定|一定要|只去|不要去|不想去|避开|不去', request.free_text_input or '')):
        return None
    stops = [p for day in plan.days for p in day.attractions]
    candidates = list(candidates)
    links = area_links(candidates)
    titles = scenic_groups(candidates, links)
    membership = {}
    parents = _area_membership(stops)
    for p in stops:
        root = area_root(parents.get(p.poi_id, p.poi_id), links)
        if root and (p.poi_id in parents or root in titles):
            membership[p.poi_id] = titles.get(root, root)
    areas = defaultdict(set)
    for i, day in enumerate(plan.days):
        for p in day.attractions:
            if p.poi_id in membership:
                areas[membership[p.poi_id]].add(i)
    repeated = {key for key, days in areas.items() if len(days) > 1}
    if not repeated:
        return None
    occupied = {p.poi_id for p in stops if p.poi_id}
    if len(occupied) != len(stops):
        return None
    occupied.update(areas)
    names = {normalized(p.name) for p in stops}
    # Prefer keeping the earliest visit, and never touch fixed or named visits.
    for i in reversed(range(len(plan.days))):
        day = plan.days[i]
        if (day.meals or day.visit_order or day.planned_start_times or day.schedule
                or any(p.locked or p.has_time_constraint for p in day.attractions)):
            continue
        targets = [p for p in day.attractions if membership.get(p.poi_id) in repeated]
        if not targets or any(explicit_choice({'name': p.name, 'poi_id': p.poi_id}, request)
                              or any(p.name[j:j+2] in (request.free_text_input or '') for j in range(len(p.name)-1)
                                     if p.name[j:j+2] not in {request.city, '公园', '景区', '风景', '名胜'})
                              for p in targets):
            continue
        options = {}
        for poi in candidates:
            identity = poi.get('poi_id')
            area = parent_id(poi.get('parent_poi_id'), identity)
            root = area_root(identity, links)
            if (not identity or identity in occupied or area in occupied or not root or root in occupied
                    or titles.get(root) in occupied or not poi.get('address') or not concrete_visit(poi) or normalized(poi['name']) in names
                    or not valid_coordinates(poi) or explicit_choice(poi, request)):
                continue
            rule = parse_place_hours(poi, day.date)
            if rule.closed or rule.outside_weekday:
                continue
            x, y = poi['coordinates']
            stop = Attraction(poi_id=identity, name=poi['name'], address=poi['address'],
                              location=Location(longitude=x, latitude=y), category=poi.get('category') or '景点',
                              visit_duration=targets[0].visit_duration, description='同片区游览，减少跨天折返。')
            apply_provider_facts(stop, poi)
            if min(_km(stop, p) for p in targets) <= 15:
                options[identity] = stop
            if len(options) >= 24:
                break
        if len(options) >= len(targets):
            return i, targets, options
    return None


def local_area_choice(plan, request, review):
    """One interchangeable visit with an explicit theme and nearby anchor."""
    index, targets, options = review
    if len(targets) != 1:
        return None
    text = request.free_text_input or ''
    themes = [theme for theme in ('公园', '湿地', '博物馆', '美术馆', '园林', '古镇', '历史街区')
              if theme in text and not re.search(r'(?:不|少|别|拒绝|避免)[^，。！？]{0,8}' + theme, text)]
    if not themes:
        return None
    day = plan.days[index]
    anchors = [p for p in day.attractions if p.poi_id != targets[0].poi_id]
    if not anchors and day.hotel and day.hotel.location:
        anchors = [day.hotel]
    if not anchors:
        return None
    nearby = [(max(_km(stop, p) for p in anchors), key) for key, stop in options.items()
              if any(stop.name.endswith(theme) for theme in themes)]
    for distance, key in sorted(nearby):
        if distance > 5:
            break
        candidate = adopt_area_choices(plan, review, [key])
        if candidate:
            return candidate
    return None


def adopt_area_choices(plan, review, ids):
    index, targets, options = review
    if (not isinstance(ids, list) or len(ids) != len(targets)
            or any(not isinstance(key, str) or key not in options for key in ids)
            or len(set(ids)) != len(ids)):
        return None
    day = plan.days[index]
    replacements = {old.poi_id: options[key].model_copy(update={
        'item_id': old.item_id, 'visit_duration': old.visit_duration}) for old, key in zip(targets, ids)}
    stops = [replacements.get(p.poi_id, p) for p in day.attractions]
    if (len({normalized(p.name) for p in stops}) != len(stops)
            or any(p.parent_poi_id in replacements or p.parent_poi_id in ids for p in stops)
            or any(_km(p, q) > 5 for p in replacements.values() for q in stops)):
        return None
    result = plan.model_copy(deep=True)
    revised = result.days[index]
    revised.attractions = [p.model_copy(deep=True) for p in stops]
    revised.description = ' → '.join(p.name for p in stops)
    old_names = '、'.join(p.name for p in targets)
    new_names = '、'.join(p.name for p in replacements.values())
    result.adjustment_notes.append(f'为减少跨天重复游览同一景区，第{index+1}天将{old_names}调整为{new_names}。')
    return result
