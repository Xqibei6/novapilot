from __future__ import annotations

from datetime import datetime
from langchain_core.tools import StructuredTool

WEEKDAYS_ZH = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]


def _get_current_time() -> str:
    now = datetime.now().astimezone()
    weekday = WEEKDAYS_ZH[now.weekday()]
    return f"{now.strftime('%Y-%m-%d %H:%M:%S')} {weekday}（时区 {now.tzname() or 'Local'}）"


def make_datetime_tool() -> StructuredTool:
    return StructuredTool.from_function(
        func=_get_current_time,
        name="get_current_time",
        description="获取当前本地日期、时间、星期和时区信息。当用户询问今天几号、现在几点、星期几或需要基于当前日期推算时使用。",
    )
