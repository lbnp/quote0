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


if __name__ == "__main__":
    unittest.main()
