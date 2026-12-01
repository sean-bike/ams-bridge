import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def script_data(data):
    return json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")


def write_html(path, title, subtitle, body, scripts=""):
    style = (ROOT / "report.css").read_text(encoding="utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title><style>{style}</style></head>
<body><header><h1>{escape(title)}</h1><p>{escape(subtitle)}</p></header>
{body}{scripts}</body></html>""", encoding="utf-8")
