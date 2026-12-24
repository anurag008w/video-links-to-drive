#!/usr/bin/env python3
"""Download the links in a batch into ./out/<batch>/ with friendly names + manifest.json.

Used by the scheduled intake task: this script only downloads. The upload to
Google Drive happens with the agent's own Drive tools.
"""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

YTDLP = shutil.which("yt-dlp") or "yt-dlp"
COOKIES = os.environ.get("YT_COOKIES_PATH", "").strip()


def parse_links(text):
    out, seen = [], set()
    for raw in re.split(r"[,\n\r]+", text or ""):
        url = raw.strip().strip('"\'')
        if url and not url.startswith("#") and re.match(r"^https?://", url) and url not in seen:
            seen.add(url)
            out.append(url)
    return out


def label_of(text):
    for line in (text or "").splitlines():
        m = re.match(r"^\s*#\s*(?:name|batch)\s*:\s*(.+)$", line, re.I)
        if m:
            return safe(m.group(1))
    return ""


def safe(name, limit=110):
    name = re.sub(r"[\\/:*?\"<>|\r\n\t]+", " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if len(name) > limit:
        name = name[:limit].rsplit(" ", 1)[0].strip()
    return name or "video"


def attempts(url):
    a = [[]]
    if re.search(r"(youtube\.com|youtu\.be)", url):
        a.append(["--extractor-args", "youtube:player_client=tv,web_embedded,mweb"])
    return a


def grab(url, workdir, extra):
    cmd = [YTDLP, "--no-warnings", "--no-playlist", "-f", "bv*+ba/b",
           "--merge-output-format", "mp4", "--write-info-json",
           "-o", os.path.join(workdir, "%(id)s.%(ext)s")]
    if COOKIES and os.path.exists(COOKIES):
        cmd += ["--cookies", COOKIES]
    p = subprocess.run(cmd + extra + [url], capture_output=True, text=True)
    if p.returncode != 0:
        return None, (p.stderr or p.stdout or "").strip().splitlines()[-2:]
    files = [f for f in os.listdir(workdir) if not f.endswith(".info.json")]
    if not files:
        return None, ["no file produced"]
    media = max(files, key=lambda f: os.path.getsize(os.path.join(workdir, f)))
    info = {}
    ip = os.path.join(workdir, os.path.splitext(media)[0] + ".info.json")
    if os.path.exists(ip):
        try:
            info = json.load(open(ip))
        except Exception:
            pass
    return (os.path.join(workdir, media), info), []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--links", default="")
    ap.add_argument("--links-file", default="")
    ap.add_argument("--out-root", default="out")
    ap.add_argument("--links-sha", default="", help="blob sha of links.txt this batch came from")
    args = ap.parse_args()

    text = args.links or (open(args.links_file, encoding="utf-8").read()
                          if args.links_file and os.path.exists(args.links_file) else "")
    links = parse_links(text)
    if not links:
        print("No links found.")
        return 1

    ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    stamp = datetime.datetime.now(ist)
    name = stamp.strftime("%Y-%m-%d %H:%M") + (" " + label_of(text) if label_of(text) else "")
    outdir = os.path.join(args.out_root, safe(name).replace(" ", "_").replace(":", ""))
    os.makedirs(outdir, exist_ok=True)

    done, failed = [], []
    for i, url in enumerate(links, 1):
        wd = tempfile.mkdtemp(prefix="dl%d-" % i)
        print("[%d/%d] %s" % (i, len(links), url))
        got, err = None, None
        for extra in attempts(url):
            got, err = grab(url, wd, extra)
            if got:
                break
        if not got:
            print("   FAILED: %s" % (" ".join(err))[:300])
            failed.append({"source_url": url, "error": " ".join(err)[:400]})
            shutil.rmtree(wd, ignore_errors=True)
            continue
        path, info = got
        title = info.get("title") or os.path.splitext(os.path.basename(path))[0]
        who = info.get("uploader") or info.get("channel") or ""
        base = safe(("%s - %s" % (who, title)) if who else title)
        target = os.path.join(outdir, base + (os.path.splitext(path)[1] or ".mp4"))
        shutil.move(path, target)
        size = os.path.getsize(target)
        print("   saved %s (%.1f MB)" % (os.path.basename(target), size / 1048576.0))
        done.append({"source_url": url, "file_path": target, "file_name": os.path.basename(target),
                     "size_bytes": size, "title": title, "uploader": who,
                     "duration_seconds": info.get("duration")})
        shutil.rmtree(wd, ignore_errors=True)

    manifest = {"batch": name, "links_sha": args.links_sha,
                "created_at": stamp.isoformat(timespec="seconds"),
                "out_dir": outdir, "requested": len(links), "downloaded": len(done),
                "failed": len(failed), "videos": done, "failures": failed}
    with open(os.path.join(outdir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0 if done and not failed else 1


if __name__ == "__main__":
    sys.exit(main())
