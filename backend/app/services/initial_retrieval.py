"""Small, bounded head start for simple new day trips.

These are retrieval hints from structured preferences, never itinerary choices.
The agent still sees the complete request and can query other places.
"""
from .lodging_policy import needs_lodging_search


THEME_QUERIES = {"自然风光": "公园", "历史文化": "博物馆"}


def initial_retrieval_calls(request):
    if (request.travel_days != 1 or len(request.preferences) != 1
            or (request.free_text_input or '').strip()
            or request.reference_mode != "flexible"
            or request.reference_type not in (None, "none")
            or request.reference_content or request.reference_sources
            or request.reference_candidates or needs_lodging_search(request)):
        return []
    keyword = THEME_QUERIES.get(request.preferences[0])
    if not keyword:
        return []
    return [
        {"name": "search_attractions", "args": {"keyword": keyword}, "id": "initial-theme"},
        {"name": "check_weather", "args": {}, "id": "initial-weather"},
    ]
