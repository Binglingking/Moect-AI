"""One place for every time value the AI module shows, filters or sends.

WeChat's `create_time` is a Unix timestamp (UTC seconds).  The desktop UI,
the archive viewer and every label in this program use Beijing time, so all
formatting and all day boundaries go through this module.  Mixing local time
with `toISOString` (UTC) shifted ranges by eight hours, which made "today"
and "this week" occasionally miss messages or include yesterday's.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

BEIJING = timezone(timedelta(hours=8), 'Asia/Shanghai')
DAY = 86400


def now_ts() -> int:
    return int(datetime.now(tz=BEIJING).timestamp())


def to_local(ts) -> datetime | None:
    try:
        value = int(ts or 0)
    except (TypeError, ValueError):
        return None
    if not value:
        return None
    try:
        return datetime.fromtimestamp(value, tz=BEIJING)
    except (OverflowError, OSError, ValueError):
        return None


def fmt_time(ts, *, seconds: bool = False) -> str:
    moment = to_local(ts)
    if moment is None:
        return '未知时间'
    return moment.strftime('%Y-%m-%d %H:%M:%S' if seconds else '%Y-%m-%d %H:%M')


def day_start(ts) -> int:
    moment = to_local(ts) or datetime.now(tz=BEIJING)
    start = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    return int(start.timestamp())


def day_end(ts) -> int:
    return day_start(ts) + DAY - 1


def week_start(ts) -> int:
    """Monday 00:00 Beijing time."""
    moment = to_local(ts) or datetime.now(tz=BEIJING)
    start = moment - timedelta(days=moment.weekday())
    return int(start.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def month_start(ts) -> int:
    """First day of the current month, not a rolling 30-day window."""
    moment = to_local(ts) or datetime.now(tz=BEIJING)
    return int(moment.replace(day=1, hour=0, minute=0, second=0,
                              microsecond=0).timestamp())


def parse_bound(value, *, edge: str = 'start') -> int | None:
    """Accept a timestamp, an ISO-like string or a bare date from the UI.

    Bare dates have no time zone in JavaScript, so they used to be interpreted
    as UTC and shifted.  A date without a clock is a Beijing calendar day and
    expands to its first or last second depending on `edge`.
    """
    if value in (None, '', 0, '0'):
        return None
    if isinstance(value, bool):
        raise ValueError('时间范围格式无效')
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    if ' ' in text and 'T' not in text:
        text = text.replace(' ', 'T', 1)
    text = text.replace('/', '-')
    if len(text) == 10:
        try:
            moment = datetime.strptime(text, '%Y-%m-%d').replace(tzinfo=BEIJING)
        except ValueError:
            raise ValueError('时间范围格式无效') from None
        return int(moment.timestamp()) + (DAY - 1 if edge == 'end' else 0)
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError('时间范围格式无效') from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=BEIJING)
    return int(moment.timestamp())


def resolve(start=None, end=None, *, now: int | None = None) -> tuple[int, int]:
    """Return an inclusive `[start, end]`; an absent side means unbounded.

    The analysis page now offers a single explicit range.  No selection at all
    must mean "everything", so an unset `start` becomes 0 and an unset
    `end` only becomes "now" when a start was supplied.  Previously the code
    silently fell back to the last seven days.
    """
    now = int(now if now is not None else now_ts())
    begin = parse_bound(start, edge='start')
    finish = parse_bound(end, edge='end')
    if begin is None and finish is None:
        return 0, 0
    if begin is not None and finish is None:
        finish = now
    elif begin is None and finish is not None:
        begin = 0
    if begin > finish:
        raise ValueError('开始时间不能晚于结束时间')
    return int(begin), int(finish)


def label(start, end) -> str:
    """Human label for the resolved range shown in UI and sent to the model."""
    if not start and not end:
        return '全部时间'
    if start and not end:
        return f'{fmt_time(start)} 起'
    if end and not start:
        return f'截至 {fmt_time(end)}'
    return f'{fmt_time(start)} 至 {fmt_time(end)}'


def context(start, end, *, now: int | None = None) -> str:
    """Time block appended to every model prompt.

    Models have no clock and previously only saw "2026-01-01 00:00 ~ ..." with
    no reference point, so "today"/"this week" in a question was guessed.  This
    spells out the current moment, the resolved range and the rule for reading
    the timestamps attached to each excerpt.
    """
    now = int(now if now is not None else now_ts())
    current = to_local(now)
    weekday = '一二三四五六日'[current.weekday()]
    lines = [f'当前北京时间：{fmt_time(now)}（星期{weekday}）',
             f'本次时间范围：{label(start, end)}']
    if start or end:
        lines.append('范围外的内容不得引用；判断“今天/本周/上周”等相对说法时，'
                     '以当前北京时间为准，并只用该范围内真实出现的时间。')
    else:
        lines.append('未限定时间范围，可引用全部历史记录；判断“今天/本周/上周”等'
                     '相对说法时，以当前北京时间为准。')
    lines.append('片段和消息行首的时间均为北京时间（UTC+8），不要改写或推算日期。')
    return '\n'.join(lines)
