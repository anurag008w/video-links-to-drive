#!/usr/bin/env python3
"""Download video links with yt-dlp and file them into a dated folder in Google Drive.

Input : a list of links (comma separated, or one per line) from --links or a file.
Output: one Drive folder per run, holding the videos plus a manifest.json.

Drive access comes from a small Apps Script web app (see README). It returns a
short-lived OAuth access token on request, so no Google secret is stored in the
repository.
"""

import argparse
import datetime
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

BRIDGE_URL = os.environ.get("DRIVE_BRIDGE_URL", "").strip()
BRIDGE_SECRET = os.environ.get("DRIVE_BRIDGE_SECRET", "").strip()
ROOT_FOLDER_NAME = os.environ.get("DRIVE_ROOT_FOLDER", "Video Intake").strip() or "Video Intake"
COOKIES_PATH = os.environ.get("YT_COOKIES_PATH", "").strip()
MAX_NAME = 110

YTDLP = shutil.which("yt-dlp") or "yt-dlp"


# ---------------------------------------------------------------- links

def parse_links(text):
    parts = re.split(r"[,\n\r]+", text or "")
    out, seen = [], set()
    for raw in parts:
        url = raw.strip().strip('"\'')
        if not url or url.startswith("#"):
            continue
        if not re.match(r"^https?://", url):
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out


def batch_label(text):
    """Optional '#name: something' line in the links text names the batch folder."""
    for line in (text or "").splitlines():
        m = re.match(r"^\s*#\s*(?:name|batch)\s*:\s*(.+)$", line, re.I)
        if m:
            return safe_name(m.group(1).strip())
    return ""


def safe_name(name, limit=MAX_NAME):
    name = re.sub(r"[\\/:*?\"<>|\r\n\t]+", " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if len(name) > limit:
        name = name[:limit].rsplit(" ", 1)[0].strip()
    return name or "video"


# ---------------------------------------------------------------- drive

def bridge_token():
    if not BRIDGE_URL or not BRIDGE_SECRET:
        raise SystemExit("DRIVE_BRIDGE_URL / DRIVE_BRIDGE_SECRET are not set")
    body = json.dumps({"secret": BRIDGE_SECRET}).encode()
    req = urllib.request.Request(
        BRIDGE_URL, data=body, method="POST",
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as resp:
        payload = json.loads(resp.read().decode())
    if not payload.get("ok") or not payload.get("token"):
        raise SystemExit("drive bridge refused the request: %s" % payload)
    return payload["token"]


def api(url, token, method="GET", body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json; charset=UTF-8",
    })
    with urllib.request.urlopen(req, timeout=90) as resp:
        raw = resp.read().decode()
    return json.loads(raw) if raw.strip() else {}


def find_folder(name, token):
    q = ("name = '%s' and mimeType = 'application/vnd.google-apps.folder' "
         "and trashed = false") % name.replace("'", "\\'")
    url = ("https://www.googleapis.com/drive/v3/files?q=%s&fields=files(id,name)"
           "&pageSize=10" % urllib.parse.quote(q))
    try:
        files = api(url, token).get("files", [])
    except urllib.error.HTTPError:
        files = []
    return files[0]["id"] if files else None


def create_folder(name, token, parent=None):
    meta = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
    if parent:
        meta["parents"] = [parent]
    res = api("https://www.googleapis.com/drive/v3/files?fields=id,name", token,
              method="POST", body=meta)
    return res["id"]


def ensure_folder(name, token, parent=None):
    return find_folder(name, token) or create_folder(name, token, parent)


def share_public(file_id, token):
    api("https://www.googleapis.com/drive/v3/files/%s/permissions?fields=id" % file_id,
        token, method="POST", body={"role": "reader", "type": "anyone"})


def upload_file(path, name, folder_id, token):
    size = os.path.getsize(path)
    mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
    meta = {"name": name, "parents": [folder_id]}
    start = urllib.request.Request(
        "https://www.googleapis.com/upload/drive/v3/files"
        "?uploadType=resumable&fields=id,name,size,webViewLink",
        data=json.dumps(meta).encode(), method="POST",
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": mime,
            "X-Upload-Content-Length": str(size),
        })
    with urllib.request.urlopen(start, timeout=120) as resp:
        session = resp.headers["Location"]

    chunk = 8 * 1024 * 1024
    sent = 0
    with open(path, "rb") as fh:
        while sent < size:
            blob = fh.read(chunk)
            if not blob:
                break
            end = sent + len(blob) - 1
            req = urllib.request.Request(session, data=blob, method="PUT", headers={
                "Content-Length": str(len(blob)),
                "Content-Range": "bytes %d-%d/%d" % (sent, end, size),
            })
            try:
                with urllib.request.urlopen(req, timeout=300) as resp:
                    raw = resp.read().decode()
                    sent = size
                    return json.loads(raw) if raw.strip() else {}
            except urllib.error.HTTPError as err:
                if err.code == 308:  # chunk accepted, more expected
                    sent = end + 1
                    continue
                raise
    raise RuntimeError("upload did not complete for %s" % name)


# ---------------------------------------------------------------- yt-dlp

def youtube_attempts(url):
    attempts = [[]]
    if re.search(r"(youtube\.com|youtu\.be)", url):
        attempts.append(["--extractor-args", "youtube:player_client=tv,web_embedded,mweb"])
        attempts.append(["--extractor-args", "youtube:player_client=android,ios"])
    return attempts


def run_ytdlp(url, workdir, extra):
    out_tpl = os.path.join(workdir, "%(id)s.%(ext)s")
    cmd = [YTDLP, "--no-warnings", "--no-playlist", "--restrict-filenames",
           "-f", "bv*+ba/b", "--merge-output-format", "mp4",
           "--write-info-json", "-o", out_tpl]
    if COOKIES_PATH and os.path.exists(COOKIES_PATH):
        cmd += ["--cookies", COOKIES_PATH]
    cmd += extra + [url]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        return None, (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
    files = [f for f in os.listdir(workdir) if not f.endswith(".info.json")]
    if not files:
        return None, ["yt-dlp produced no file"]
    media = max(files, key=lambda f: os.path.getsize(os.path.join(workdir, f)))
    info = {}
    info_path = os.path.join(workdir, os.path.splitext(media)[0] + ".info.json")
    if os.path.exists(info_path):
        try:
            info = json.load(open(info_path))
        except Exception:
            info = {}
    return (os.path.join(workdir, media), info), []


def download(url, workdir):
    errors = []
    for extra in youtube_attempts(url):
        got, err = run_ytdlp(url, workdir, extra)
        if got:
            return got, None
        errors.append(" ".join(err))
    return None, " | ".join(errors)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--links", default="", help="comma separated links")
    ap.add_argument("--links-file", default="", help="file holding the links")
    ap.add_argument("--label", default="", help="batch folder name")
    args = ap.parse_args()

    text = args.links
    if not text and args.links_file and os.path.exists(args.links_file):
        text = open(args.links_file, encoding="utf-8").read()
    links = parse_links(text)
    if not links:
        print("No links found. Put one or more video links in links.txt (comma separated).")
        return 1

    token = None
    root = None
    try:
        token = bridge_token()
        root = ensure_folder(ROOT_FOLDER_NAME, token)
    except Exception as exc:  # Drive not reachable with a write scope: keep the files locally
        print("Drive unavailable (%s). Downloading only; files stay in ./out." % exc)
        token = None
    label = safe_name(args.label) if args.label else batch_label(text)
    stamp = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30)))
    folder_name = "%s %s" % (stamp.strftime("%Y-%m-%d %H:%M"), label) if label else stamp.strftime("%Y-%m-%d %H:%M")
    folder_name = folder_name.strip()
    if token:
        batch = create_folder(folder_name, token, parent=root)
        share_public(batch, token)
        folder_link = "https://drive.google.com/drive/folders/%s" % batch
    else:
        batch = None
        folder_link = "" 
        out_root = os.path.join(os.getcwd(), "out", folder_name.replace(" ", "_").replace(":", ""))
        os.makedirs(out_root, exist_ok=True)
    print("Batch folder: %s" % folder_link)

    entries, failures = [], []
    for i, url in enumerate(links, 1):
        workdir = tempfile.mkdtemp(prefix="dl%d-" % i)
        print("\n[%d/%d] %s" % (i, len(links), url))
        try:
            got, err = download(url, workdir)
            if not got:
                print("   failed: %s" % (err or "")[:400])
                failures.append({"source_url": url, "error": (err or "")[:500]})
                continue
            path, info = got
            title = info.get("title") or os.path.splitext(os.path.basename(path))[0]
            uploader = info.get("uploader") or info.get("channel") or ""
            base = safe_name(("%s - %s" % (uploader, title)) if uploader else title)
            ext = os.path.splitext(path)[1] or ".mp4"
            name = base + ext
            size = os.path.getsize(path)
            if token:
                print("   downloaded %s (%.1f MB), uploading" % (name, size / 1048576.0))
            else:
                print("   downloaded %s (%.1f MB)" % (name, size / 1048576.0))
                shutil.copy(path, os.path.join(out_root, name))
                entries.append({"source_url": url, "file_name": name, "size_bytes": size,
                                "title": title, "uploader": uploader,
                                "local_path": os.path.join(out_root, name)})
                continue
            res = upload_file(path, name, batch, token)
            entry = {
                "source_url": url,
                "file_name": res.get("name", name),
                "drive_file_id": res.get("id"),
                "drive_link": res.get("webViewLink"),
                "size_bytes": size,
                "title": title,
                "uploader": uploader,
                "duration_seconds": info.get("duration"),
                "upload_date": info.get("upload_date"),
                "downloaded_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            }
            entries.append(entry)
            print("   uploaded: %s" % entry["drive_link"])
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    manifest = {
        "batch_folder": folder_name,
        "drive_folder_id": batch,
        "drive_folder_link": folder_link,
        "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "requested": len(links),
        "downloaded": len(entries),
        "failed": len(failures),
        "videos": entries,
        "failures": failures,
    }
    if not token:
        print("\nNo Drive upload. Files saved locally:")
        for e in entries:
            print("  %s (%.1f MB)" % (e.get("file_name"), (e.get("size_bytes") or 0) / 1048576.0))
        return 0 if entries and not failures else 1

    man_path = os.path.join(tempfile.mkdtemp(prefix="manifest-"), "manifest.json")
    with open(man_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)
    upload_file(man_path, "manifest.json", batch, token)

    summary = ["### Video intake", "",
               "Folder: [%s](%s)" % (folder_name, folder_link), "",
               "| # | File | Size | Link |", "|---|------|------|------|"]
    for i, e in enumerate(entries, 1):
        summary.append("| %d | %s | %.1f MB | [open](%s) |" % (
            i, e["file_name"], e["size_bytes"] / 1048576.0, e["drive_link"]))
    for f in failures:
        summary.append("")
        summary.append("Failed: %s" % f["source_url"])
        summary.append("```\n%s\n```" % f["error"])
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as fh:
            fh.write("\n".join(summary) + "\n")
    print("\n".join(summary))
    print("\nDone: %d downloaded, %d failed." % (len(entries), len(failures)))
    return 0 if entries and not failures else 1


if __name__ == "__main__":
    sys.exit(main())
