#!/usr/bin/env python3
"""Tests for the JMA forecast parser and the Open-Meteo fallback.

Run with: python -m unittest test_generate_image
"""

import unittest
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import requests

import generate_image


def jma_payload_17():
    """Trimmed copy of the real 2026-12-17 17:00 JST payload structure."""
    return [
        {
            "publishingOffice": "気象庁",
            "reportDatetime": "2026-12-17T17:00:00+09:00",
            "timeSeries": [
                {
                    "timeDefines": ["2026-12-17T17:00:00+09:00",
                                    "2026-12-18T00:00:00+09:00",
                                    "2026-12-19T00:00:00+09:00"],
                    "areas": [{
                        "area": {"name": "東京地方", "code": "130010"},
                        "weatherCodes": ["211", "100", "200"],
                        "weathers": ["くもり　夜　晴れ", "晴れ", "くもり"],
                    }],
                },
                {
                    "timeDefines": ["2026-12-17T18:00:00+09:00",
                                    "2026-12-18T00:00:00+09:00",
                                    "2026-12-18T06:00:00+09:00",
                                    "2026-12-18T12:00:00+09:00",
                                    "2026-12-18T18:00:00+09:00"],
                    "areas": [{
                        "area": {"name": "東京地方", "code": "130010"},
                        "pops": ["10", "0", "0", "0", "0"],
                    }],
                },
                {
                    "timeDefines": ["2026-12-18T00:00:00+09:00",
                                    "2026-12-18T09:00:00+09:00"],
                    "areas": [{
                        "area": {"name": "東京", "code": "44132"},
                        "temps": ["5", "16"],
                    }],
                },
            ],
        },
        {
            "publishingOffice": "気象庁",
            "reportDatetime": "2026-12-17T17:00:00+09:00",
            "timeSeries": [
                {
                    "timeDefines": ["2026-12-18T00:00:00+09:00",
                                    "2026-12-19T00:00:00+09:00",
                                    "2026-12-20T00:00:00+09:00"],
                    "areas": [{
                        "area": {"name": "東京地方", "code": "130010"},
                        "weatherCodes": ["100", "200", "207"],
                        "pops": ["", "30", "60"],
                        "reliabilities": ["", "", "B"],
                    }],
                },
                {
                    "timeDefines": ["2026-12-18T00:00:00+09:00",
                                    "2026-12-19T00:00:00+09:00",
                                    "2026-12-20T00:00:00+09:00"],
                    "areas": [{
                        "area": {"name": "東京", "code": "44132"},
                        "tempsMin": ["", "8", "4"],
                        "tempsMax": ["", "15", "9"],
                    }],
                },
            ],
        },
    ]


def jma_payload_05():
    """05:00 report structure: today's temps are present, pops start at 06:00."""
    return [
        {
            "publishingOffice": "気象庁",
            "reportDatetime": "2026-12-18T05:00:00+09:00",
            "timeSeries": [
                {
                    "timeDefines": ["2026-12-18T05:00:00+09:00",
                                    "2026-12-19T00:00:00+09:00",
                                    "2026-12-20T00:00:00+09:00"],
                    "areas": [{
                        "area": {"name": "東京地方", "code": "130010"},
                        "weatherCodes": ["100", "200", "203"],
                        "weathers": ["晴れ", "くもり", "くもり　時々　雨"],
                    }],
                },
                {
                    "timeDefines": ["2026-12-18T06:00:00+09:00",
                                    "2026-12-18T12:00:00+09:00",
                                    "2026-12-18T18:00:00+09:00",
                                    "2026-12-19T00:00:00+09:00",
                                    "2026-12-19T06:00:00+09:00",
                                    "2026-12-19T12:00:00+09:00",
                                    "2026-12-19T18:00:00+09:00"],
                    "areas": [{
                        "area": {"name": "東京地方", "code": "130010"},
                        "pops": ["0", "0", "10", "20", "30", "40", "30"],
                    }],
                },
                {
                    "timeDefines": ["2026-12-18T00:00:00+09:00",
                                    "2026-12-18T09:00:00+09:00",
                                    "2026-12-19T00:00:00+09:00",
                                    "2026-12-19T09:00:00+09:00"],
                    "areas": [{
                        "area": {"name": "東京", "code": "44132"},
                        "temps": ["5", "16", "8", "15"],
                    }],
                },
            ],
        },
        {
            "publishingOffice": "気象庁",
            "reportDatetime": "2026-12-18T05:00:00+09:00",
            "timeSeries": [
                {
                    "timeDefines": ["2026-12-19T00:00:00+09:00",
                                    "2026-12-20T00:00:00+09:00",
                                    "2026-12-21T00:00:00+09:00"],
                    "areas": [{
                        "area": {"name": "東京地方", "code": "130010"},
                        "weatherCodes": ["200", "203", "201"],
                        "pops": ["", "60", "40"],
                        "reliabilities": ["", "B", "C"],
                    }],
                },
                {
                    "timeDefines": ["2026-12-19T00:00:00+09:00",
                                    "2026-12-20T00:00:00+09:00",
                                    "2026-12-21T00:00:00+09:00"],
                    "areas": [{
                        "area": {"name": "東京", "code": "44132"},
                        "tempsMin": ["", "4", "3"],
                        "tempsMax": ["", "9", "7"],
                    }],
                },
            ],
        },
    ]


class ParseJmaForecastTest(unittest.TestCase):
    def test_evening_report_next_morning(self):
        # 01:17 run: latest report is yesterday 17:00, display starts today.
        result = generate_image.parse_jma_forecast(
            jma_payload_17(), date(2026, 12, 18))
        self.assertEqual(
            [(d["date"].isoformat(), d["label"], d["max_temp"],
              d["min_temp"], d["pop"]) for d in result],
            [("2026-12-18", "晴れ", 16, 5, 0),
             ("2026-12-19", "曇り", 15, 8, 30),
             ("2026-12-20", "曇時々雨か雪", 9, 4, 60)])

    def test_evening_report_same_evening_skips_today(self):
        # Run delayed past the 17:00 report: today has no temperatures,
        # so the display starts tomorrow instead of showing "?/?°C".
        result = generate_image.parse_jma_forecast(
            jma_payload_17(), date(2026, 12, 17))
        self.assertEqual([d["date"].isoformat() for d in result],
                         ["2026-12-18", "2026-12-19", "2026-12-20"])
        self.assertTrue(all(d["max_temp"] is not None for d in result))

    def test_morning_report(self):
        result = generate_image.parse_jma_forecast(
            jma_payload_05(), date(2026, 12, 18))
        self.assertEqual(
            [(d["date"].isoformat(), d["label"], d["max_temp"],
              d["min_temp"], d["pop"]) for d in result],
            [("2026-12-18", "晴れ", 16, 5, 10),
             ("2026-12-19", "曇り", 15, 8, 40),
             ("2026-12-20", "曇時々雨", 9, 4, 60)])

    def test_unknown_code_falls_back_to_weather_text(self):
        payload = jma_payload_17()
        payload[0]["timeSeries"][0]["areas"][0]["weatherCodes"][1] = "999"
        payload[0]["timeSeries"][0]["areas"][0]["weathers"][1] = "くもり　夜　晴れ"
        result = generate_image.parse_jma_forecast(payload, date(2026, 12, 18))
        self.assertEqual(result[0]["label"], "曇り")


class GetWeatherFallbackTest(unittest.TestCase):
    def test_falls_back_to_open_meteo(self):
        today = datetime.now(tz=ZoneInfo("Asia/Tokyo")).date()
        open_meteo = {"daily": {
            "time": [(today + timedelta(days=i)).isoformat() for i in range(3)],
            "weather_code": [0, 3, 61],
            "temperature_2m_max": [16.2, 15.0, 9.4],
            "temperature_2m_min": [5.1, 8.0, 4.0],
            "precipitation_probability_max": [0, 30, 60],
        }}
        ok = Mock()
        ok.json.return_value = open_meteo
        ok.raise_for_status.return_value = None
        with patch.object(generate_image.requests, "get",
                          side_effect=[requests.ConnectionError("down"), ok]):
            result = generate_image.get_weather()
        self.assertEqual(result["source"], "Open-Meteo")
        self.assertEqual([d["label"] for d in result["days"]],
                         ["晴れ", "曇り", "雨弱"])
        self.assertEqual(result["days"][0]["max_temp"], 16)
        self.assertEqual(result["days"][2]["pop"], 60)



ICAL_SAMPLE = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//EN
BEGIN:VEVENT
UID:finished
DTSTART:20261218T000000Z
DTEND:20261218T010000Z
SUMMARY:終わった予定
END:VEVENT
BEGIN:VEVENT
UID:ongoing
DTSTART:20261218T003000Z
DTEND:20261218T020000Z
SUMMARY:進行中の予定
END:VEVENT
BEGIN:VEVENT
UID:cancelled
DTSTART:20261218T060000Z
DTEND:20261218T070000Z
STATUS:CANCELLED
SUMMARY:キャンセル済み
END:VEVENT
BEGIN:VEVENT
UID:allday
DTSTART;VALUE=DATE:20261218
DTEND;VALUE=DATE:20261219
SUMMARY:野菜到着
END:VEVENT
BEGIN:VEVENT
UID:multiday
DTSTART;VALUE=DATE:20261219
DTEND;VALUE=DATE:20261226
SUMMARY:理人 冬季講習
END:VEVENT
BEGIN:VEVENT
UID:timed
DTSTART:20261219T110000Z
DTEND:20261219T113000Z
SUMMARY:ジュンボイトレ
END:VEVENT
END:VCALENDAR
"""


class ParseCalendarEventsTest(unittest.TestCase):
    def test_filters_and_sorts(self):
        # 2026-12-18 10:00 JST: 00:00-01:00Z event is finished,
        # 00:30-02:00Z event (09:30-11:00 JST) is ongoing.
        now = datetime(2026, 12, 18, 10, 0)
        events = generate_image.parse_calendar_events(
            ICAL_SAMPLE.encode(), ZoneInfo("Asia/Tokyo"), now=now)
        self.assertEqual([e["summary"] for e in events],
                         ["野菜到着", "進行中の予定", "理人 冬季講習",
                          "ジュンボイトレ"])
        self.assertTrue(events[0]["all_day"])
        self.assertFalse(events[1]["all_day"])


class EventLineTest(unittest.TestCase):
    def test_relative_labels_and_multiday(self):
        today = date(2026, 12, 18)
        all_day = {"summary": "野菜到着", "all_day": True,
                   "dtstart": datetime(2026, 12, 18),
                   "dtend": datetime(2026, 12, 19)}
        self.assertEqual(generate_image._event_line(all_day, today),
                         "今日 終日 野菜到着")
        multi = {"summary": "理人 冬季講習", "all_day": True,
                 "dtstart": datetime(2026, 12, 19),
                 "dtend": datetime(2026, 12, 26)}
        self.assertEqual(generate_image._event_line(multi, today),
                         "明日 終日 理人 冬季講習 〜12/25")
        timed = {"summary": "ジュン眼科", "all_day": False,
                 "dtstart": datetime(2026, 12, 21, 10, 45),
                 "dtend": datetime(2026, 12, 21, 11, 15)}
        self.assertEqual(generate_image._event_line(timed, today),
                         "12/21(月) 10:45 ジュン眼科")


if __name__ == "__main__":
    unittest.main()
