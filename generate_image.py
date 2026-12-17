#!/usr/bin/env python3
"""Script to generate a PNG image from iCal calendar events and weather forecast, then send it to an API."""

import argparse
import base64
import io
import json
import os
import sys
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import recurring_ical_events
import requests
from icalendar import Calendar
from PIL import Image, ImageDraw, ImageFont

# Candidate font paths tried in order; first match wins.
_EMOJI_FONT_CANDIDATES = [
    # Linux — NotoEmoji monochrome (fonts-noto or manually installed)
    "/usr/share/fonts/truetype/noto/NotoEmoji-Regular.ttf",
    "/usr/share/fonts/noto/NotoEmoji-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoEmoji[wght].ttf",
    # Ubuntu/Debian — Symbola (fonts-symbola package, fallback)
    "/usr/share/fonts/truetype/ancient-scripts/Symbola_hint.ttf",
    # macOS — NotoEmoji[wght].ttf (current monochrome outline font)
    os.path.expanduser("~/Library/Fonts/NotoEmoji[wght].ttf"),
    "/Library/Fonts/NotoEmoji[wght].ttf",
    # macOS legacy filename
    os.path.expanduser("~/Library/Fonts/NotoEmoji-Regular.ttf"),
    "/Library/Fonts/NotoEmoji-Regular.ttf",
    # Windows built-in
    "C:/Windows/Fonts/seguiemj.ttf",
    "C:/Windows/Fonts/NotoEmoji[wght].ttf",
    "C:/Windows/Fonts/NotoEmoji-Regular.ttf",
]

_JP_FONT_CANDIDATES = [
    # macOS built-in (Hiragino Sans) — W6 for better legibility on e-ink
    "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
    "/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    # Windows built-in
    "C:/Windows/Fonts/meiryo.ttc",
    # Linux — Bold > Black > Regular for e-ink legibility
    # NotoSansJP (Japan-only subset, fonts-noto-cjk or noto-fonts-cjk package)
    "/usr/share/fonts/truetype/noto/NotoSansJP-Bold.ttf",        # Ubuntu/Debian
    "/usr/share/fonts/opentype/noto/NotoSansJP-Bold.otf",        # Ubuntu/Debian alt
    "/usr/share/fonts/google-noto/NotoSansJP-Bold.ttf",          # Fedora/RHEL
    "/usr/share/fonts/noto/NotoSansJP-Bold.ttf",                 # Arch
    # Bold weight (fonts-noto-cjk package)
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",       # Ubuntu/Debian
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Bold.ttc",     # Fedora/RHEL
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",            # Arch
    # Black weight (fonts-noto-cjk-extra on Ubuntu/Debian)
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc",      # Ubuntu/Debian
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Black.ttc",    # Fedora/RHEL
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Black.ttc",           # Arch
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",    # Ubuntu/Debian fallback
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",  # Fedora/RHEL fallback
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",         # Arch fallback
]


def _load_font(candidates, size, debug=False):
    for path in candidates:
        try:
            font = ImageFont.truetype(path, size)
            if debug:
                print(f"  [font] loaded: {path}", file=sys.stderr)
            return font
        except Exception as e:
            if debug:
                print(f"  [font] failed {path}: {e}", file=sys.stderr)
            continue
    return None


# Weather code -> emoji mapping
WEATHER_EMOJI = {
    0: "☀️", 1: "☀️",  # Clear
    2: "⛅", 3: "☁️",  # Cloudy
    45: "🌫️", 48: "🌫️",  # Fog
    51: "🌦️", 53: "🌦️", 55: "🌧️",  # Drizzle
    56: "🌧️", 57: "🌧️",  # Freezing drizzle
    61: "🌧️", 63: "🌧️", 65: "🌧️",  # Rain
    66: "🌧️", 67: "🌧️",  # Freezing rain
    71: "🌨️", 73: "🌨️", 75: "🌨️",  # Snow
    77: "🌨️",  # Snow grains
    80: "🌦️", 81: "🌧️", 82: "🌧️",  # Rain showers
    85: "🌨️", 86: "🌨️",  # Snow showers
    95: "⛈️", 96: "⛈️", 99: "⛈️",  # Thunderstorm
}

# WMO weather code (Open-Meteo fallback) -> display text (Japanese)
WEATHER_TEXT = {
    0: "晴れ", 1: "晴れ",
    2: "曇り晴れ", 3: "曇り",
    45: "霧", 48: "霧",
    51: "霧雨弱", 53: "霧雨", 55: "霧雨強",
    56: "凍雨弱", 57: "凍雨強",
    61: "雨弱", 63: "雨", 65: "雨強",
    66: "凍雨弱", 67: "凍雨強",
    71: "雪弱", 73: "雪", 75: "雪強",
    77: "雪粒",
    80: "驟雨弱", 81: "驟雨", 82: "驟雨強",
    85: "驟雪弱", 86: "驟雪強",
    95: "雷雨", 96: "雷雨ひょう", 99: "雷雨強",
}

# --- Japan Meteorological Agency (気象庁) forecast ---
# The JMA website loads its forecast pages from a JSON file per prefecture
# office. It is not a documented public API, so the URL and fields may change
# without notice; get_weather() falls back to Open-Meteo if this breaks.
# Data use follows the JMA website terms (公共データ利用規約 第1.0版):
# the image credits 気象庁 as the source. See README.md for details.
JMA_OFFICE_CODE = "130000"      # 東京都 (forecast office)
JMA_AREA_CODE = "130010"        # 東京地方 (weather / precipitation probability)
JMA_TEMP_AREA_CODE = "44132"    # 東京 (temperature point)

# JMA weather code (テロップ番号) -> short display text. Only common codes are
# listed; anything else falls back to the representative weather by hundreds
# digit (1xx 晴れ, 2xx 曇り, 3xx 雨, 4xx 雪).
JMA_WEATHER_TEXT = {
    100: "晴れ", 101: "晴時々曇", 102: "晴一時雨", 103: "晴時々雨",
    104: "晴一時雪", 105: "晴時々雪", 106: "晴一時雨か雪", 107: "晴時々雨か雪",
    110: "晴後時々曇", 111: "晴後曇", 112: "晴後一時雨", 113: "晴後時々雨",
    114: "晴後雨", 115: "晴後一時雪", 116: "晴後時々雪", 117: "晴後雪",
    118: "晴後雨か雪", 120: "晴朝夕一時雨", 121: "晴朝一時雨",
    122: "晴夕方一時雨", 126: "晴昼頃から雨", 127: "晴夕方から雨",
    128: "晴夜は雨", 130: "晴朝霧後晴", 131: "晴明け方霧", 132: "晴朝夕曇",
    200: "曇り", 201: "曇時々晴", 202: "曇一時雨", 203: "曇時々雨",
    204: "曇一時雪", 205: "曇時々雪", 206: "曇一時雨か雪", 207: "曇時々雨か雪",
    208: "曇一時雨か雷雨", 209: "霧", 210: "曇後時々晴", 211: "曇後晴",
    212: "曇後一時雨", 213: "曇後時々雨", 214: "曇後雨", 215: "曇後一時雪",
    216: "曇後時々雪", 217: "曇後雪", 218: "曇後雨か雪", 220: "曇朝夕一時雨",
    221: "曇朝一時雨", 222: "曇夕方一時雨", 224: "曇昼頃から雨",
    225: "曇夕方から雨", 226: "曇夜は雨", 228: "曇昼頃から雪",
    229: "曇夕方から雪", 230: "曇夜は雪", 240: "曇時々雨で雷",
    250: "曇時々雪で雷", 260: "曇一時雪か雨", 270: "曇時々雪か雨",
    300: "雨", 301: "雨時々晴", 302: "雨時々止む", 303: "雨時々雪",
    304: "雨か雪", 306: "大雨", 307: "風雨共に強い", 308: "雨で暴風",
    309: "雨一時雪", 311: "雨後晴", 313: "雨後曇", 314: "雨後時々雪",
    315: "雨後雪", 320: "朝雨後晴", 321: "朝雨後曇", 323: "雨昼頃から晴",
    324: "雨夕方から晴", 325: "雨夜は晴", 326: "雨夕方から雪",
    327: "雨夜は雪", 328: "雨一時強く", 340: "雪か雨", 350: "雨で雷",
    400: "雪", 401: "雪時々晴", 402: "雪時々止む", 403: "雪時々雨",
    405: "大雪", 406: "風雪強い", 407: "暴風雪", 409: "雪一時雨",
    411: "雪後晴", 413: "雪後曇", 414: "雪後雨", 420: "朝雪後晴",
    421: "朝雪後曇", 422: "雪昼頃から雨", 423: "雪夕方から雨",
    425: "雪一時強く", 450: "雪で雷",
}

_JMA_REPRESENTATIVE = {1: "晴れ", 2: "曇り", 3: "雨", 4: "雪"}


def _jma_weather_label(code, weather_text=None):
    """Short Japanese label for a JMA weather code."""
    if code in JMA_WEATHER_TEXT:
        return JMA_WEATHER_TEXT[code]
    if weather_text:
        # e.g. "くもり　夜　晴れ　所により　雨" -> "くもり"
        return weather_text.split("　")[0].replace("くもり", "曇り")
    return _JMA_REPRESENTATIVE.get(code // 100, "不明")


def _jma_weather_emoji(code):
    """Emoji for a JMA weather code, by representative weather."""
    if code == 209:
        return "🌫️"
    if code in (101, 110, 111, 132, 201, 210, 211):
        return "⛅"
    if code in (202, 203, 206, 207, 208, 212, 213, 214, 218, 219, 220, 221,
                222, 224, 225, 226, 227, 240, 260, 270, 281):
        return "🌦️"  # cloudy with rain mixed in
    return {1: "☀️", 2: "☁️", 3: "🌧️", 4: "🌨️"}.get(code // 100, "☁️")


def parse_args():
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Generate a PNG image from iCal calendar events and weather forecast, then send it to an API"
    )
    parser.add_argument(
        "--ical-url",
        type=str,
        help="Google Calendar iCal URL"
    )
    parser.add_argument(
        "--device-id",
        type=str,
        help="Device unique ID"
    )
    parser.add_argument(
        "--api-key",
        type=str,
        help="API key"
    )
    parser.add_argument(
        "--timezone",
        type=str,
        help="Timezone name, e.g. Asia/Tokyo (default: Asia/Tokyo)"
    )
    parser.add_argument(
        "--config",
        type=str,
        default="config.json",
        help="Path to JSON config file (default: config.json)"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build the image but do not send it to the device"
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Dump raw iCal response and parsed events to stdout"
    )
    return parser.parse_args()


def load_config(path):
    """Load settings from a JSON config file. Returns an empty dict if the file doesn't exist."""
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as e:
        print(f"Warning: could not read config file {path!r}: {e}", file=sys.stderr)
        return {}


def _to_naive_local(value, tz):
    """Convert an iCal DTSTART/DTEND value to a naive local datetime.

    Returns (datetime, all_day). Date values are all-day events.
    """
    if isinstance(value, date) and not isinstance(value, datetime):
        return datetime(value.year, value.month, value.day), True
    if value.tzinfo is not None:
        value = value.astimezone(tz).replace(tzinfo=None)
    return value, False


def parse_calendar_events(ical_data, tz, now=None):
    """Parse iCal data into upcoming event dicts.

    Each event is {"summary", "dtstart", "dtend", "all_day"} with naive local
    datetimes. Cancelled events and events that have already finished are
    dropped (ongoing events are kept), all-day events sort before timed
    events on the same day.
    """
    cal = Calendar.from_ical(ical_data)
    if now is None:
        now = datetime.now(tz=tz).replace(tzinfo=None)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_date = today + timedelta(days=90)
    occurrences = recurring_ical_events.of(cal).between(today, end_date)

    events = []
    for component in occurrences:
        if component.name != "VEVENT":
            continue
        if str(component.get("STATUS", "")).upper() == "CANCELLED":
            continue
        dtstart_prop = component.get("DTSTART")
        if not dtstart_prop:
            continue
        dtstart, all_day = _to_naive_local(dtstart_prop.dt, tz)

        dtend_prop = component.get("DTEND")
        if dtend_prop:
            dtend, _ = _to_naive_local(dtend_prop.dt, tz)
        elif component.get("DURATION") is not None:
            dtend = dtstart + component.get("DURATION").dt
        elif all_day:
            dtend = dtstart + timedelta(days=1)
        else:
            dtend = dtstart

        if dtend <= now:
            continue  # already finished (all-day DTEND is exclusive)
        events.append({
            "summary": str(component.get("SUMMARY", "(無題)")),
            "dtstart": dtstart,
            "dtend": dtend,
            "all_day": all_day,
        })

    events.sort(key=lambda e: (e["dtstart"].date(), not e["all_day"],
                               e["dtstart"], e["summary"]))
    return events


def get_calendar_events(ical_url, tz, debug=False):
    """Fetch calendar events from an iCal URL, including recurring events."""
    try:
        response = requests.get(ical_url, timeout=10)
        response.raise_for_status()
        ical_data = response.content
    except requests.RequestException as e:
        print(f"Failed to fetch calendar: {e}", file=sys.stderr)
        return []

    if debug:
        print("\n========== iCal Raw Response ==========")
        print(f"Status: {response.status_code}")
        print(f"Content-Type: {response.headers.get('Content-Type', 'unknown')}")
        print(f"Length: {len(ical_data)} bytes")
        print("-------- Body (first 2000 chars) --------")
        print(ical_data[:2000].decode("utf-8", errors="replace"))
        if len(ical_data) > 2000:
            print(f"... ({len(ical_data) - 2000} more bytes)")
        print("=======================================\n")

    try:
        events = parse_calendar_events(ical_data, tz)
    except Exception as e:
        print(f"Failed to parse iCal data: {e}", file=sys.stderr)
        return []

    if debug:
        print(f"Parsed {len(events)} upcoming VEVENT(s) (incl. recurrences):")
        for i, ev in enumerate(events):
            print(f"  [{i}] dtstart={ev.get('dtstart')} summary={ev.get('summary')!r}")
        print()

    return events


def _to_int(value):
    """JMA numeric fields are strings, with "" for missing. Return int or None."""
    if value is None or value == "":
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def parse_jma_forecast(data, today, days=3,
                       area_code=JMA_AREA_CODE, temp_area_code=JMA_TEMP_AREA_CODE):
    """Merge a JMA forecast JSON payload into per-day forecast dicts.

    The payload is [short-term, weekly]. Which dates and hours appear depends
    on the report time (05:00 / 11:00 / 17:00 JST), so everything is keyed by
    date rather than array position:
    - weather codes: short-term wins over weekly for the same date
    - precipitation probability: short-term gives 6-hour blocks (daily value
      is their maximum); weekly gives a daily value
    - temperatures: short-term "temps" points are 00:00 = morning minimum and
      09:00 = daytime maximum of that date; weekly tempsMin/tempsMax fill in
      the remaining dates (blank strings where the short-term forecast covers)

    Returns a list of {"date", "label", "emoji", "max_temp", "min_temp", "pop"}
    for `days` dates starting at `today` (a datetime.date in JST).
    """
    by_date = {}

    def slot(day):
        return by_date.setdefault(day, {
            "date": day, "code": None, "weather_text": None,
            "max_temp": None, "min_temp": None, "pop": None,
        })

    # Weekly first, then short-term, so short-term values overwrite weekly ones.
    for block in reversed(data):
        for series in block.get("timeSeries", []):
            defines = []
            for value in series.get("timeDefines", []):
                try:
                    defines.append(datetime.fromisoformat(value))
                except ValueError:
                    defines.append(None)
            for area in series.get("areas", []):
                code = area.get("area", {}).get("code")
                if code == area_code:
                    for dt, weather_code in zip(defines, area.get("weatherCodes", [])):
                        if dt is None or dt.date() < today:
                            continue
                        entry = slot(dt.date())
                        entry["code"] = _to_int(weather_code)
                    for dt, weather_text in zip(defines, area.get("weathers", [])):
                        if dt is None or dt.date() < today:
                            continue
                        slot(dt.date())["weather_text"] = weather_text
                    pops = area.get("pops", [])
                    if pops:
                        if any(dt is not None and dt.hour != 0 for dt in defines):
                            # 6-hour blocks: daily probability is the maximum.
                            daily_max = {}
                            for dt, pop in zip(defines, pops):
                                pop = _to_int(pop)
                                if dt is None or dt.date() < today or pop is None:
                                    continue
                                day = dt.date()
                                daily_max[day] = max(pop, daily_max.get(day, pop))
                            for day, pop in daily_max.items():
                                slot(day)["pop"] = pop
                        else:
                            for dt, pop in zip(defines, pops):
                                pop = _to_int(pop)
                                if dt is None or dt.date() < today or pop is None:
                                    continue
                                slot(dt.date())["pop"] = pop
                elif code == temp_area_code:
                    for dt, temp in zip(defines, area.get("temps", [])):
                        temp = _to_int(temp)
                        if dt is None or dt.date() < today or temp is None:
                            continue
                        if dt.hour == 0:
                            slot(dt.date())["min_temp"] = temp
                        elif dt.hour == 9:
                            slot(dt.date())["max_temp"] = temp
                    for dt, temp in zip(defines, area.get("tempsMin", [])):
                        temp = _to_int(temp)
                        if dt is None or dt.date() < today or temp is None:
                            continue
                        slot(dt.date())["min_temp"] = temp
                    for dt, temp in zip(defines, area.get("tempsMax", [])):
                        temp = _to_int(temp)
                        if dt is None or dt.date() < today or temp is None:
                            continue
                        slot(dt.date())["max_temp"] = temp

    result = []
    for day in sorted(by_date):
        entry = by_date[day]
        if entry["code"] is None:
            continue
        result.append({
            "date": day,
            "label": _jma_weather_label(entry["code"], entry["weather_text"]),
            "emoji": _jma_weather_emoji(entry["code"]),
            "max_temp": entry["max_temp"],
            "min_temp": entry["min_temp"],
            "pop": entry["pop"],
        })
        if len(result) > days:
            break
    # In the 17:00 report, "today" is only the remaining evening and has no
    # temperature forecast. If the daily run was delayed into the evening,
    # showing tomorrow onwards is more useful than a "?/?°C" row.
    if (len(result) > days and result[0]["date"] == today
            and result[0]["max_temp"] is None and result[0]["min_temp"] is None):
        result = result[1:]
    return result[:days]


def _get_weather_jma(today, days=3):
    """Fetch the JMA forecast JSON for Tokyo and parse it. Raises on failure."""
    url = f"https://www.jma.go.jp/bosai/forecast/data/forecast/{JMA_OFFICE_CODE}.json"
    response = requests.get(
        url, timeout=10, headers={"User-Agent": "quote0 (personal e-ink display)"}
    )
    response.raise_for_status()
    forecast = parse_jma_forecast(response.json(), today, days=days)
    if not forecast:
        raise ValueError("JMA forecast contained no usable days")
    return forecast


def _get_weather_open_meteo(today, days=3, timezone="Asia/Tokyo",
                            latitude=35.6762, longitude=139.6503):
    """Fallback: fetch the forecast from Open-Meteo. Raises on failure."""
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": latitude,
        "longitude": longitude,
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "precipitation_probability_max",
        "forecast_days": days,
        "timezone": timezone,
    }
    response = requests.get(url, params=params, timeout=10)
    response.raise_for_status()
    daily = response.json().get("daily", {})

    forecast = []
    for i, date_str in enumerate(daily.get("time", [])):
        code = daily["weather_code"][i] if i < len(daily.get("weather_code", [])) else 3
        forecast.append({
            "date": datetime.strptime(date_str, "%Y-%m-%d").date(),
            "label": WEATHER_TEXT.get(code, "不明"),
            "emoji": WEATHER_EMOJI.get(code, "☁️"),
            "max_temp": _to_int(daily["temperature_2m_max"][i])
                        if i < len(daily.get("temperature_2m_max", [])) else None,
            "min_temp": _to_int(daily["temperature_2m_min"][i])
                        if i < len(daily.get("temperature_2m_min", [])) else None,
            "pop": _to_int(daily["precipitation_probability_max"][i])
                   if i < len(daily.get("precipitation_probability_max", [])) else None,
        })
    if not forecast:
        raise ValueError("Open-Meteo forecast contained no usable days")
    return forecast


def get_weather(days=3, timezone="Asia/Tokyo"):
    """Fetch the weather forecast, preferring the JMA (気象庁) forecast.

    Returns {"source": <display credit>, "days": [per-day forecast dicts]}.
    The JMA JSON is not a documented API and may change without notice, so
    any failure falls back to Open-Meteo; the credit line follows whichever
    source actually supplied the data.
    """
    today = datetime.now(tz=ZoneInfo(timezone)).date()
    try:
        return {"source": "気象庁", "days": _get_weather_jma(today, days=days)}
    except Exception as e:
        print(f"Failed to fetch JMA weather data, falling back to Open-Meteo: {e}",
              file=sys.stderr)
    try:
        return {"source": "Open-Meteo",
                "days": _get_weather_open_meteo(today, days=days, timezone=timezone)}
    except Exception as e:
        print(f"Failed to fetch weather data: {e}", file=sys.stderr)
        return {"source": "", "days": []}



def _event_line(event, today):
    """One-line text for an event: relative day, time (or 終日), full title."""
    dtstart = event["dtstart"]
    delta = (dtstart.date() - today).days
    if delta <= 0:
        day_label = "今日"
    elif delta == 1:
        day_label = "明日"
    elif delta == 2:
        day_label = "明後日"
    else:
        weekday_jp = "月火水木金土日"
        day_label = f"{dtstart.month}/{dtstart.day}({weekday_jp[dtstart.weekday()]})"

    if event.get("all_day"):
        line = f"{day_label} 終日 {event['summary']}"
        # All-day DTEND is exclusive; show the last day for multi-day events.
        last_day = (event["dtend"] - timedelta(days=1)).date()
        if last_day > dtstart.date():
            line += f" 〜{last_day.month}/{last_day.day}"
    else:
        line = f"{day_label} {dtstart.hour}:{dtstart.minute:02d} {event['summary']}"
        if event["dtend"].date() > dtstart.date():
            line += f" 〜{event['dtend'].month}/{event['dtend'].day}"
    return line


def _wrap_text(draw, text, font, max_width):
    """Wrap text to max_width, preferring breaks at spaces when they are
    reasonably far along the line. Titles are kept in full; the caller
    decides how many lines it can afford."""
    lines = []
    current = ""
    for char in text:
        if current and draw.textlength(current + char, font=font) > max_width:
            space = current.rfind(" ")
            if space > 0 and draw.textlength(current[:space], font=font) > max_width * 0.8:
                lines.append(current[:space])
                current = current[space + 1:] + char
            else:
                lines.append(current)
                current = char.lstrip()
        else:
            current += char
    if current:
        lines.append(current)
    return lines


def _truncate_to_width(draw, text, font, max_width):
    """Truncate text with an ellipsis so it fits max_width."""
    if draw.textlength(text, font=font) <= max_width:
        return text
    while text and draw.textlength(text + "…", font=font) > max_width:
        text = text[:-1]
    return text + "…"


def generate_image(events, weather_data, debug=False, today=None):
    """Generate a PNG image from calendar events and weather data."""
    width, height = 296, 152

    # Create a white-background image
    img = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(img)

    # Load fonts
    emoji_font = _load_font(_EMOJI_FONT_CANDIDATES, 15, debug=debug)
    if emoji_font is None:
        tried = "\n  ".join(_EMOJI_FONT_CANDIDATES)
        print(f"Warning: no emoji font found. Paths tried:\n  {tried}", file=sys.stderr)

    jp_font = _load_font(_JP_FONT_CANDIDATES, 12, debug=debug)
    if jp_font is None:
        jp_font = ImageFont.load_default()
        tried = "\n  ".join(_JP_FONT_CANDIDATES)
        print(f"Warning: no Japanese font found, using default. Paths tried:\n  {tried}", file=sys.stderr)
    jp_font_bold = _load_font(_JP_FONT_CANDIDATES, 13, debug=debug) or jp_font

    # Black
    black = (0, 0, 0)

    # Starting draw position
    y_pos = 2

    # Header row
    header = "スケジュール                 天気予報"
    try:
        draw.text((4, y_pos), header, font=jp_font_bold, fill=black)
        y_pos += 20
    except Exception:
        y_pos += 14

    # Divider line
    draw.line([(4, y_pos), (width - 4, y_pos)], fill=black, width=1)
    y_pos += 4

    # Right panel: 3-day weather forecast
    weather_days = weather_data.get("days", []) if isinstance(weather_data, dict) else []
    weather_x = 150  # Right panel position
    weather_y = 26   # Below the header divider
    weekday_jp = "月火水木金土日"

    for day in weather_days[:3]:
        date_obj = day["date"]
        display_date = f"{date_obj.month}/{date_obj.day}({weekday_jp[date_obj.weekday()]})"
        emoji = day["emoji"]
        weather_name = day["label"]
        max_temp = day["max_temp"] if day["max_temp"] is not None else "?"
        min_temp = day["min_temp"] if day["min_temp"] is not None else "?"
        pop = day.get("pop")

        # Draw weather info
        try:
            # Emoji icon
            if emoji_font:
                draw.text((weather_x, weather_y), emoji, font=emoji_font, fill=black)
                # Measure emoji width to offset the text start
                try:
                    text_start_x = weather_x + int(draw.textlength(emoji, font=emoji_font)) + 2
                except Exception:
                    text_start_x = weather_x + 18
            else:
                text_start_x = weather_x + 2

            # Date label (to the right of the emoji)
            draw.text((text_start_x, weather_y), display_date, font=jp_font, fill=black)
            weather_y += 16

            # Weather label with temperatures and precipitation probability.
            # Trim the label if the line would run off the right edge.
            suffix = f" {max_temp}/{min_temp}°C"
            if pop is not None:
                suffix += f" {pop}%"
            label = weather_name
            while label and draw.textbbox(
                    (0, 0), label + suffix, font=jp_font)[2] > width - weather_x - 4:
                label = label[:-1]
            draw.text((weather_x, weather_y), label + suffix, font=jp_font, fill=black)
            weather_y += 16
        except Exception as e:
            print(f"Weather rendering error: {e}", file=sys.stderr)

    # Source credit for the weather data (required by the JMA website terms)
    source = weather_data.get("source") if isinstance(weather_data, dict) else None
    if source:
        draw.text((weather_x, height - 16), f"出典：{source}", font=jp_font, fill=black)

    # Left panel: calendar events. Titles are shown in full (wrapped), so
    # the limit is a line budget rather than an event count: short events
    # pack in more, long titles wrap instead of being cut off.
    if today is None:
        today = date.today()
    left_x = 4
    max_line_width = 140  # Leave space for the right-side weather panel
    line_height = 13
    max_lines = 9
    max_lines_per_event = 4
    y_pos = 26  # Aligned with the weather panel
    lines_used = 0

    for event in events:
        if lines_used >= max_lines:
            break
        wrapped = _wrap_text(draw, _event_line(event, today), jp_font, max_line_width)
        remaining = max_lines - lines_used
        allowed = min(len(wrapped), max_lines_per_event, remaining)
        if allowed < len(wrapped):
            # Show as much as fits, marking the cut with an ellipsis.
            wrapped = wrapped[:allowed]
            wrapped[-1] = _truncate_to_width(
                draw, wrapped[-1] + "…", jp_font, max_line_width)
        for wrapped_line in wrapped[:allowed]:
            try:
                draw.text((left_x, y_pos), wrapped_line, font=jp_font, fill=black)
            except Exception:
                pass
            y_pos += line_height
            lines_used += 1

    # Convert to 1-bit monochrome for e-ink
    img_mono = img.convert("1", dither=Image.Dither.NONE)

    return img_mono


def send_image(device_id, api_key, image, debug=False):
    """Base64-encode the PNG image and send it to the device API."""
    img_bytes = io.BytesIO()
    image.save(img_bytes, format="PNG")
    img_bytes.seek(0)

    image_b64 = base64.b64encode(img_bytes.read()).decode("utf-8")

    url = f"https://dot.mindreset.tech/api/authV2/open/device/{device_id}/image"

    payload = {
        "image": image_b64,
        "border": 0,
        "ditherType": "NONE",
        "refreshNow": True
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    if debug:
        print("\n========== API Request ==========")
        print(f"POST {url}")
        print("-------- Headers --------")
        for key, value in headers.items():
            print(f"  {key}: {value}")
        print("-------- Body --------")
        print(f'  {{"image": "{image_b64[:100]}...", "border": {payload["border"]}, "ditherType": "{payload["ditherType"]}", "refreshNow": {"true" if payload["refreshNow"] else "false"}}}')
        print("=================================\n")

    try:
        response = requests.post(url, json=payload, headers=headers, timeout=30)

        if debug:
            print("\n========== API Response ==========")
            print(f"Status: {response.status_code}")
            print("-------- Response Headers --------")
            for key, value in response.headers.items():
                print(f"  {key}: {value}")
            print("-------- Response Body --------")
            try:
                print(f"  {response.json()}")
            except Exception:
                print(f"  {response.text}")
            print("==================================\n")

        response.raise_for_status()
        return response
    except requests.RequestException as e:
        print(f"Failed to send image: {e}", file=sys.stderr)
        return None


def main():
    args = parse_args()
    config = load_config(args.config)

    interactive = sys.stdin.isatty()

    def resolve(value, env_key, config_key, prompt):
        result = value or os.environ.get(env_key) or config.get(config_key)
        if not result:
            if interactive:
                result = input(f"{prompt}: ").strip()
            if not result:
                print(
                    f"Error: {prompt} is required. "
                    f"Use --{prompt.lower().replace(' ', '-')}, "
                    f"{env_key} env var, or config.json.",
                    file=sys.stderr,
                )
                sys.exit(1)
        return result

    ical_url = resolve(args.ical_url, "ICAL_URL", "ical_url", "iCal URL")
    device_id = resolve(args.device_id, "DEVICE_ID", "device_id", "Device ID")
    api_key = resolve(args.api_key, "API_KEY", "api_key", "API Key")

    tz_name = args.timezone or os.environ.get("TIMEZONE") or config.get("timezone", "Asia/Tokyo")
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        print(f"Error: unknown timezone {tz_name!r}.", file=sys.stderr)
        sys.exit(1)

    events = get_calendar_events(ical_url, tz=tz, debug=args.debug)
    weather_data = get_weather(timezone=tz_name)
    image = generate_image(events, weather_data, debug=args.debug,
                           today=datetime.now(tz=tz).date())

    if args.debug or args.dry_run:
        image.save("output.png")
        print("Image saved: output.png")

    if args.dry_run:
        return

    result = send_image(device_id, api_key, image, debug=args.debug)

    if not result:
        print("Failed to send image.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
