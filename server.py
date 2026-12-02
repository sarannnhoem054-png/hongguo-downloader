import os
import json
import threading
import uuid
import urllib.request
import urllib.parse
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

tasks = {}


class DownloadCancelled(Exception):
    pass


@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


def normalize_lang(code, default="auto"):
    if not code:
        return default
    c = str(code).strip().lower()
    if c in ("zh", "zh-cn", "zh-hans", "chinese", "cn"):
        return "zh-CN"
    if c in ("zh-tw", "zh-hant"):
        return "zh-TW"
    if c in ("km", "kh", "khmer"):
        return "km"
    if c in ("en", "eng", "english"):
        return "en"
    if c == "auto":
        return "auto"
    return code


@app.route("/api/translate", methods=["POST"])
def translate_text():
    data = request.json or {}
    text = (data.get("text") or data.get("q") or "").strip()
    if not text:
        return jsonify({"error": "សូមបញ្ចូលអត្ថបទដែលចង់បកប្រែ"}), 400

    src = normalize_lang(
        data.get("source") or data.get("from") or data.get("sl"), "auto"
    )
    tgt = normalize_lang(
        data.get("target") or data.get("to") or data.get("tl"), "km"
    )

    try:
        encoded = urllib.parse.quote(text)
        api_url = (
            f"https://translate.googleapis.com/translate_a/single"
            f"?client=gtx&sl={src}&tl={tgt}&dt=t&q={encoded}"
        )
        req = urllib.request.Request(
            api_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8"))

        translated = "".join(
            part[0] for part in (raw[0] or []) if part and part[0]
        ).strip()

        return jsonify(
            {
                "translated": translated,
                "translatedText": translated,
                "text": translated,
                "source": src,
                "target": tgt,
            }
        )
    except Exception as e:
        return jsonify({"error": f"ការបកប្រែមានបញ្ហា៖ {str(e)}"}), 400


def fetch_tiktok_fallback(url):
    api_
