# quote0

Generates a 296×152 monochrome PNG image from Google Calendar events and a 3-day weather forecast, then uploads it to an e-ink display device via REST API.

## Requirements

- Python 3
- Works on Windows, macOS, and Linux

```bash
pip install -r requirements.txt
```

### Fonts

**Japanese text** is rendered with the first available font from this priority list:

| Platform | Font |
|---|---|
| macOS | Hiragino Sans (built-in) |
| Windows | Meiryo (built-in) |
| Linux | Noto Sans CJK (`fonts-noto-cjk` package) |

**Emoji** requires a Noto Emoji font, which is not bundled with any OS:

```bash
# Ubuntu/Debian — Symbola (fonts-symbola package)
sudo apt install fonts-symbola

# macOS — NotoEmoji[wght].ttf (current monochrome outline font)
curl -L -o ~/Library/Fonts/"NotoEmoji[wght].ttf" \
  "https://github.com/google/fonts/raw/main/ofl/notoemoji/NotoEmoji%5Bwght%5D.ttf"
```

On Windows, place `NotoEmoji[wght].ttf` in `C:\Windows\Fonts\` or use the built-in Segoe UI Emoji (already detected automatically).

## Usage

```bash
# Interactive mode (prompts for missing values)
python generate_image.py

# With CLI arguments
python generate_image.py --ical-url <URL> --device-id <ID> --api-key <KEY>

# With environment variables
set ICAL_URL=<url>
set DEVICE_ID=<id>
set API_KEY=<key>
python generate_image.py
```

Priority order: CLI argument → environment variable → interactive prompt.

A debug copy of the generated image is saved as `output.png`.

## Weather source

The 3-day forecast (weather, max/min temperature, precipitation probability)
comes from the Japan Meteorological Agency (気象庁) forecast JSON for Tokyo
(東京地方 weather, 東京 temperature point):

- https://www.jma.go.jp/bosai/forecast/data/forecast/130000.json

This is the data file behind the JMA forecast pages, not a documented public
API, so it may change without notice. If fetching or parsing it fails, the
script falls back to [Open-Meteo](https://open-meteo.com/). The image credits
whichever source supplied the data (出典：気象庁 / 出典：Open-Meteo), per the
[JMA website terms](https://www.jma.go.jp/jma/kishou/info/coment.html)
(公共データ利用規約 第1.0版). Area codes are the `JMA_*_CODE` constants at the
top of `generate_image.py`.

## Parameters

| Parameter | CLI flag | Environment variable |
|---|---|---|
| Google Calendar iCal URL | `--ical-url` | `ICAL_URL` |
| Device ID | `--device-id` | `DEVICE_ID` |
| API key | `--api-key` | `API_KEY` |
