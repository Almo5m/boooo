"""حد لطلبات الذكاء لكل عضو، عشان واحد مايخلصش الحصة على الباقي."""
import time
from collections import defaultdict, deque

MAX_REQUESTS = 10
WINDOW_SECONDS = 600

_requests: dict[int, deque] = defaultdict(deque)
_warned: set[int] = set()


def check(user_id: int) -> str:
    """بترجع "ok"، أو "warn" أول مرة يعدّي الحد، وبعدها "silent"."""
    now = time.monotonic()
    history = _requests[user_id]
    while history and now - history[0] > WINDOW_SECONDS:
        history.popleft()
    if len(history) < MAX_REQUESTS:
        history.append(now)
        _warned.discard(user_id)
        return "ok"
    if user_id in _warned:
        return "silent"
    _warned.add(user_id)
    return "warn"


LIMIT_MESSAGE = "كفاية عليا كده شوية 😄 جرب تاني بعد كام دقيقة."


def reset():
    _requests.clear()
    _warned.clear()
