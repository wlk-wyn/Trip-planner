"""A hotel grade is a preference, not evidence of a stay on a day trip."""
import re

LODGING = re.compile(r'酒店|宾馆|旅馆|民宿|客栈|青旅|旅舍|钟点房|日间房|住宿|过夜|住一晚|住一夜|\b(?:hotels?|hostels?|lodging|accommodation|overnight|guesthouses?|day rooms?)\b', re.I)
DECLINED = re.compile(r"(?:不需要|无需|不用|不安排|不要|不找|不住|不考虑)(?:(?:再|另|另外|额外|任何|新|的|推荐|查找|安排|预订|订|住|找|帮我|一个|一家)){0,4}(?:酒店|宾馆|住宿|民宿|过夜|住一晚|住一夜)|\b(?:no|without|don['’]t\s+need|do\s+not\s+need|skip)\s+(?:(?:a|any)\s+)?(?:hotels?|hostels?|lodging|accommodation|overnight|guesthouses?)\b", re.I)


def needs_lodging_search(request):
    """Conservative default for a new plan; never changes an existing itinerary.

    Explicit text keeps the ability to look up an already booked hotel, a day
    room or a requested stay. Required reference candidates are untyped, so keep
    lookup available rather than risk blocking a selected hotel with an unusual
    name. Merely setting accommodation='经济型酒店' does not request a day-trip stay.
    """
    if request.travel_days > 1 or any(item.priority == 'required' for item in request.reference_candidates):
        return True
    texts = [request.free_text_input or '']
    if request.reference_mode == 'strict':
        texts += [request.reference_content or '', *(source.text for source in request.reference_sources)]
    for text in texts:
        clauses = re.split(r'[，。；;！!？?\n]|但是|不过|但|\bbut\b|\bhowever\b', text, flags=re.I)
        if any(LODGING.search(clause) and not DECLINED.search(clause) for clause in clauses):
            return True
    return False
