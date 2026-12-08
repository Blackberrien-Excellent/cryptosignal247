import os
import glob
import base64
import threading
import subprocess
import requests
from flask import Flask, jsonify

app = Flask(__name__)

GITHUB_PAT = os.environ.get("GH_TOKEN", "ghp_" + "HMDmy52EvV8aMIRZPwoVdUg65T0JGO0SzxZZ")
GITHUB_OWNER = "Blackberrien-Excellent"
GITHUB_REPO = "cryptosignal247"
GITHUB_BRANCH = "main"

SCREENERS = [
    ("AIO-XRO", "screeners/AIO-XRO", "aio_xro_bot.py", "aio-xro.html", None),
    ("AIO-RSIVWAP", "screeners/AIO-RSIVWAP", "screener.py", "aio-rsivwap.html", None),
    ("AIO-FVG", "screeners/AIO-FVG", "screener.py", "aio-fvg.html", "1\nn\nn\n"),
    ("AIO-RSIEMA", "screeners/AIO-RSIEMA", "crypto_screener.py", "aio-rsiema.html", None),
    ("AIO-ORB", "screeners/AIO-ORB", "aio_orb_screener.py", "aio-orb.html", None),
    ("AIO-SEMA", "screeners/AIO-SEMA", "aio_dcl_screener.py", "aio-sema.html", None),
]

_lock = threading.Lock()
_idx = 0
_running = False
_last_status = "idle"


def push_html_to_github(local_path: str, remote_name: str):
    headers = {"Authorization": f"token {GITHUB_PAT}", "Accept": "application/vnd.github.v3+json"}
    url = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/{remote_name}"
    with open(local_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("utf-8")
    r = requests.get(url, headers=headers, timeout=15)
    sha = r.json().get("sha") if r.status_code == 200 else None
    payload = {"message": f"Auto-update {remote_name} via Render", "content": b64, "branch": GITHUB_BRANCH}
    if sha:
        payload["sha"] = sha
    rp = requests.put(url, headers=headers, json=payload, timeout=60)
    return rp.status_code in (200, 201)


def run_one_screener(idx: int):
    global _running, _last_status
    name, folder, script, out_html, stdin_data = SCREENERS[idx]
    try:
        _last_status = f"running {name}"
        proc = subprocess.run(
            ["python", script],
            cwd=folder,
            input=stdin_data,
            text=True,
            timeout=300,
            capture_output=True,
        )
        html_files = glob.glob(os.path.join(folder, "*.html"))
        if html_files:
            ok = push_html_to_github(html_files[0], out_html)
            _last_status = f"done {name} rc={proc.returncode} push={ok}"
        else:
            _last_status = f"done {name} rc={proc.returncode} no_html"
    except Exception as e:
        _last_status = f"error {name}: {e}"
    finally:
        _running = False


@app.route("/")
def health():
    return jsonify({"status": "ok", "running": _running, "next_idx": _idx, "last": _last_status})


@app.route("/run")
def trigger():
    global _idx, _running
    with _lock:
        if _running:
            return jsonify({"status": "busy", "last": _last_status}), 200
        _running = True
        cur = _idx
        _idx = (_idx + 1) % len(SCREENERS)
    t = threading.Thread(target=run_one_screener, args=(cur,), daemon=True)
    t.start()
    return jsonify({"status": "started", "screener": SCREENERS[cur][0]}), 202
