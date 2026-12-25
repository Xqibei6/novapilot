from __future__ import annotations

import logging
import httpx
from langchain_core.tools import StructuredTool, ToolException
from pydantic import BaseModel, Field

from app.core.config import get_settings

logger = logging.getLogger(__name__)

WMO_CODE_ZH = {
    0: "晴朗",
    1: "大部晴朗",
    2: "局部多云",
    3: "阴天",
    45: "有雾",
    48: "冻雾",
    51: "毛毛雨",
    53: "中度毛毛雨",
    55: "浓毛毛雨",
    61: "小雨",
    63: "中雨",
    65: "大雨",
    66: "小冻雨",
    67: "大冻雨",
    71: "小雪",
    73: "中雪",
    75: "大雪",
    77: "雪粒",
    80: "小阵雨",
    81: "中阵雨",
    82: "强阵雨",
    85: "小阵雪",
    86: "大阵雪",
    95: "雷阵雨",
    96: "雷阵雨伴小冰雹",
    99: "雷阵雨伴大冰雹",
}


class WeatherInput(BaseModel):
    city: str = Field(..., description="城市或地区名称，例如：北京、上海、杭州、Tokyo")


async def _query_seniverse(city: str, api_key: str) -> str:
    url = "https://api.seniverse.com/v3/weather/now.json"
    params = {"key": api_key, "location": city, "language": "zh-Hans", "unit": "c"}
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
        res = data["results"][0]
        loc = res["location"]["name"]
        now = res["now"]
        return f"{loc}当前天气：{now['text']}，气温 {now['temperature']}°C（数据源：心知天气）。"


async def _query_open_meteo(city: str) -> str:
    async with httpx.AsyncClient(timeout=15) as client:
        geo_resp = await client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": city, "count": 1, "language": "zh", "format": "json"},
        )
        geo_resp.raise_for_status()
        geo_data = geo_resp.json()
        results = geo_data.get("results") or []
        if not results:
            raise ToolException(f"未找到城市 '{city}' 的地理位置信息，请尝试标准城市名称。")

        place = results[0]
        lat, lon = place["latitude"], place["longitude"]
        display_name = place.get("name", city)
        admin = place.get("admin1") or place.get("country") or ""

        weather_resp = await client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,relative_humidity_2m,apparent_temperature,weather_code,wind_speed_10m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min",
                "forecast_days": 3,
                "timezone": "auto",
            },
        )
        weather_resp.raise_for_status()
        wdata = weather_resp.json()

        curr = wdata.get("current", {})
        code = int(curr.get("weather_code", -1))
        desc = WMO_CODE_ZH.get(code, f"天气码 {code}")

        lines = [
            f"📍 {display_name}（{admin}）实时天气：",
            f"- 天气状况：{desc}",
            f"- 当前气温：{curr.get('temperature_2m')}°C（体感 {curr.get('apparent_temperature')}°C）",
            f"- 相对湿度：{curr.get('relative_humidity_2m')}% | 风速：{curr.get('wind_speed_10m')} km/h",
        ]

        daily = wdata.get("daily", {})
        dates = daily.get("time", [])
        tmax = daily.get("temperature_2m_max", [])
        tmin = daily.get("temperature_2m_min", [])
        dcodes = daily.get("weather_code", [])
        if dates:
            lines.append("- 未来 3 天预报：")
            for d, hi, lo, dc in zip(dates, tmax, tmin, dcodes):
                lines.append(f"  * {d}：{WMO_CODE_ZH.get(int(dc), '未知')}，{lo}°C ~ {hi}°C")

        lines.append("（数据源：Open-Meteo）")
        return "\n".join(lines)


async def _get_weather(city: str) -> str:
    clean_city = city.strip().partition("\n")[0].strip()
    if not clean_city:
        raise ToolException("请提供要查询的城市名称。")

    settings = get_settings()
    if settings.seniverse_api_key.strip():
        try:
            return await _query_seniverse(clean_city, settings.seniverse_api_key.strip())
        except Exception as exc:
            logger.warning("Seniverse unavailable, falling back to Open-Meteo: %s", type(exc).__name__)

    try:
        return await _query_open_meteo(clean_city)
    except ToolException:
        raise
    except Exception as exc:
        logger.warning("Open-Meteo weather query failed: %s", exc)
        raise ToolException(f"暂时无法获取 '{clean_city}' 的天气信息，请稍后重试。") from exc


def make_weather_tool() -> StructuredTool:
    return StructuredTool.from_function(
        coroutine=_get_weather,
        name="get_weather",
        description="查询指定城市或地区的实时天气状况、温度、湿度、风速及未来 3 天天气预报。",
        args_schema=WeatherInput,
    )
