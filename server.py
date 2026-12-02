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


@app.route("/api/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"})


def fetch_tiktok_fallback(url):
    api_url = "https://www.tikwm.com/api/"
    payload = urllib.parse.urlencode({"url": url, "hd": 1}).encode("utf-8")
    req = urllib.request.Request(
        api_url,
        data=payload,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        res = json.loads(resp.read().decode("utf-8"))

    if res.get("code") != 0 or not res.get("data"):
        raise Exception(res.get("msg") or "មិនអាចទាញទិន្នន័យពី TikTok បានទេ")

    d = res["data"]

    def fix_url(u):
        if not u:
            return ""
        return f"https://www.tikwm.com{u}" if u.startswith("/") else u

    return {
        "title": d.get("title") or f"TikTok_{d.get('id', 'video')}",
        "thumbnail": fix_url(d.get("cover") or d.get("origin_cover") or ""),
        "duration": d.get("duration") or 0,
        "extractor": "TikTok",
        "hdplay": fix_url(d.get("hdplay") or d.get("play") or ""),
        "play": fix_url(d.get("play") or d.get("hdplay") or ""),
        "music": fix_url(d.get("music") or ""),
    }


def download_direct_stream(task_id, media_url, out_path):
    req = urllib.request.Request(
        media_url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Referer": "https://www.tikwm.com/",
        },
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        downloaded = 0
        chunk_size = 65536
        with open(out_path, "wb") as f:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if total > 0:
                    tasks[task_id]["progress"] = round((downloaded / total) * 100, 1)


def download_worker(task_id, url, quality, custom_name):
    tasks[task_id]["status"] = "downloading"

    def progress_hook(d):
        if d["status"] == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes", 0)
            percent = round((downloaded / total) * 100, 1) if total > 0 else 0
            tasks[task_id]["progress"] = percent
            tasks[task_id]["speed"] = d.get("_speed_str", "").strip()
        elif d["status"] == "finished":
            tasks[task_id]["progress"] = 99
            tasks[task_id]["status"] = "merging"

    safe_name = "".join(c for c in custom_name if c not in r'\/:*?"<>|').strip()
    outtmpl = (
        os.path.join(DOWNLOAD_DIR, f"{safe_name}.%(ext)s")
        if safe_name
        else os.path.join(DOWNLOAD_DIR, "%(title)s.%(ext)s")
    )

    q = str(quality).lower()
    is_audio = q in ("mp3", "audio")

    if is_audio:
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": outtmpl,
            "postprocessors": [
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": "192",
                }
            ],
            "progress_hooks": [progress_hook],
            "quiet": True,
            "no_warnings": True,
        }
    else:
        fmt = "bestvideo+bestaudio/best"
        if "720" in q:
            fmt = "bestvideo[height<=720]+bestaudio/best[height<=720]/best"
        elif "480" in q:
            fmt = "bestvideo[height<=480]+bestaudio/best[height<=480]/best"

        ydl_opts = {
            "format": fmt,
            "outtmpl": outtmpl,
            "merge_output_format": "mp4",
            "progress_hooks": [progress_hook],
            "quiet": True,
            "no_warnings": True,
        }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            tasks[task_id]["title"] = safe_name or info.get("title", "Video")
            tasks[task_id]["progress"] = 100
            tasks[task_id]["status"] = "completed"
    except Exception as e:
        if "tiktok.com" in url.lower():
            try:
                fb = fetch_tiktok_fallback(url)
                media_url = (
                    fb["music"]
                    if is_audio
                    else (fb["play"] if "720" in q or "480" in q else fb["hdplay"])
                )
                if not media_url:
                    raise Exception("រកមិនឃើញតំណទាញយកវីដេអូ TikTok")

                ext = "mp3" if is_audio else "mp4"
                clean_title = "".join(
                    c for c in fb["title"] if c not in r'\/:*?"<>|'
                ).strip()[:80]
                final_name = safe_name or clean_title or f"tiktok_{task_id}"
                out_path = os.path.join(DOWNLOAD_DIR, f"{final_name}.{ext}")

                download_direct_stream(task_id, media_url, out_path)
                tasks[task_id]["title"] = final_name
                tasks[task_id]["progress"] = 100
                tasks[task_id]["status"] = "completed"
                return
            except Exception as fb_err:
                tasks[task_id]["status"] = "error"
                tasks[task_id]["error"] = str(fb_err)
                return

        tasks[task_id]["status"] = "error"
        tasks[task_id]["error"] = str(e)


@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/api/search", methods=["POST"])
def search_videos():
    data = request.json or {}
    query = data.get("query", "").strip()
    source = data.get("source", "youtube")
    limit = int(data.get("limit", 10))

    if not query:
        return jsonify({"error": "សូមវាយឈ្មោះរឿងដែលចង់ស្វែងរក"}), 400

    prefix = "bilisearch" if source == "bilibili" else "ytsearch"
    search_query = f"{prefix}{limit}:{query}"

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(search_query, download=False)
            results = []
            for entry in info.get("entries", []):
                if not entry:
                    continue
                video_url = entry.get("url") or entry.get("webpage_url")
                if source == "youtube" and video_url and not video_url.startswith("http"):
                    video_url = f"https://www.youtube.com/watch?v={video_url}"
                thumbs = entry.get("thumbnails") or []
                thumb = entry.get("thumbnail") or (
                    thumbs[-1].get("url", "") if thumbs else ""
                )
                results.append(
                    {
                        "id": entry.get("id", ""),
                        "title": entry.get("title", "Untitled"),
                        "url": video_url,
                        "duration": entry.get("duration", 0),
                        "thumbnail": thumb,
                        "channel": entry.get("channel") or entry.get("uploader", ""),
                    }
                )
            return jsonify({"results": results})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.route("/api/fetch", methods=["POST"])
def fetch_info():
    url = (request.json or {}).get("url", "").strip()
    if not url:
        return jsonify({"error": "សូមបញ្ចូលតំណភ្ជាប់ (URL)"}), 400
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
            info = ydl.extract_info(url, download=False)
            return jsonify(
                {
                    "title": info.get("title", "Untitled"),
                    "thumbnail": info.get("thumbnail", ""),
                    "duration": info.get("duration", 0),
                    "extractor": info.get("extractor_key", "Direct"),
                }
            )
    except Exception as e:
        if "tiktok.com" in url.lower():
            try:
                fb = fetch_tiktok_fallback(url)
                return jsonify(
                    {
                        "title": fb["title"],
                        "thumbnail": fb["thumbnail"],
                        "duration": fb["duration"],
                        "extractor": "TikTok",
                    }
                )
            except Exception as fb_err:
                return jsonify({"error": str(fb_err)}), 400
        return jsonify({"error": str(e)}), 400


@app.route("/api/download", methods=["POST"])
def start_download():
    data = request.json or {}
    url = data.get("url", "").strip()
    quality = data.get("quality", "1080p")
    custom_name = data.get("title", "").strip()

    if not url:
        return jsonify({"error": "មិនមាន URL"}), 400

    task_id = str(uuid.uuid4())[:8]
    tasks[task_id] = {
        "id": task_id,
        "url": url,
        "title": custom_name or url,
        "quality": quality,
        "progress": 0,
        "speed": "",
        "status": "queued",
        "error": "",
    }

    t = threading.Thread(
        target=download_worker, args=(task_id, url, quality, custom_name), daemon=True
    )
    t.start()
    return jsonify({"task_id": task_id, "task": tasks[task_id]})


@app.route("/api/downloads", methods=["GET"])
def get_downloads():
    return jsonify(list(tasks.values()))


@app.route("/api/library", methods=["GET"])
def get_library():
    files = []
    for f in os.listdir(DOWNLOAD_DIR):
        if f.endswith((".mp4", ".mkv", ".webm", ".mp3")):
            path = os.path.join(DOWNLOAD_DIR, f)
            size_mb = round(os.path.getsize(path) / (1024 * 1024), 2)
            files.append({"name": f, "size_mb": size_mb, "url": f"/downloads/{f}"})
    return jsonify(files)


@app.route("/downloads/<path:filename>")
def serve_video(filename):
    return send_from_directory(DOWNLOAD_DIR, filename, as_attachment=True)


@app.route("/api/open-folder", methods=["POST"])
def open_folder():
    if os.name == "nt":
        os.startfile(DOWNLOAD_DIR)
    return jsonify({"ok": True})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
