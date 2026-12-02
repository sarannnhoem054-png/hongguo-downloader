import os
import threading
import uuid
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
import yt_dlp

app = Flask(__name__)
CORS(app)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

tasks = {}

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

    fmt = "bestvideo+bestaudio/best"
    if quality == "720p":
        fmt = "bestvideo[height<=720]+bestaudio/best[height<=720]/best"
    elif quality == "480p":
        fmt = "bestvideo[height<=480]+bestaudio/best[height<=480]/best"

    safe_name = "".join(c for c in custom_name if c not in r'\/:*?"<>|').strip()
    outtmpl = os.path.join(DOWNLOAD_DIR, f"{safe_name}.%(ext)s") if safe_name else os.path.join(DOWNLOAD_DIR, "%(title)s.%(ext)s")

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
        tasks[task_id]["status"] = "error"
        tasks[task_id]["error"] = str(e)

@app.route("/")
def index():
    index_path = os.path.join(BASE_DIR, "index.html")
    if os.path.exists(index_path):
        return send_from_directory(BASE_DIR, "index.html")
    return f"<h3>រកមិនឃើញ index.html នៅក្នុង៖ {BASE_DIR}</h3>"

@app.route("/api/fetch", methods=["POST"])
def fetch_info():
    url = request.json.get("url", "").strip()
    if not url:
        return jsonify({"error": "សូមបញ្ចូលតំណភ្ជាប់ (URL)"}), 400
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
            info = ydl.extract_info(url, download=False)
            return jsonify({
                "title": info.get("title", "Untitled"),
                "thumbnail": info.get("thumbnail", ""),
                "duration": info.get("duration", 0),
                "extractor": info.get("extractor_key", "Direct"),
            })
    except Exception as e:
        return jsonify({"error": str(e)}), 400

@app.route("/api/download", methods=["POST"])
def start_download():
    data = request.json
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
        "error": ""
    }

    t = threading.Thread(target=download_worker, args=(task_id, url, quality, custom_name), daemon=True)
    t.start()
    return jsonify({"task_id": task_id, "task": tasks[task_id]})

@app.route("/api/downloads", methods=["GET"])
def get_downloads():
    return jsonify(list(tasks.values()))

@app.route("/api/library", methods=["GET"])
def get_library():
    files = []
    for f in os.listdir(DOWNLOAD_DIR):
        if f.endswith((".mp4", ".mkv", ".webm")):
            path = os.path.join(DOWNLOAD_DIR, f)
            size_mb = round(os.path.getsize(path) / (1024 * 1024), 2)
            files.append({"name": f, "size_mb": size_mb, "url": f"/downloads/{f}"})
    return jsonify(files)

@app.route("/downloads/<path:filename>")
def serve_video(filename):
    return send_from_directory(DOWNLOAD_DIR, filename)

@app.route("/api/open-folder", methods=["POST"])
def open_folder():
    os.startfile(DOWNLOAD_DIR)
    return jsonify({"ok": True})

if __name__ == "__main__":
    print("=========================================")
    print("Server ដំណើរការជោគជ័យ! បើក: http://127.0.0.1:5000")
    print("=========================================")
    app.run(host="127.0.0.1", port=5000, debug=False)