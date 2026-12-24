#!/usr/bin/env python3
"""One intake pass: has links.txt changed since the last pass? If yes, download the batch.

Prints a JSON object on stdout:
  {"status": "unchanged"}                                  nothing to do
  {"status": "empty"}                                      no links in the file
  {"status": "downloaded", "batch": ..., "dir": ..., "files": [...], "failures": [...], "sha": ...}

The marker is only advanced by the caller after the upload succeeded, with --mark.
"""

import argparse
import json
import os
import subprocess
import sys
import urllib.request

REPO = "anurag008w/video-links-to-drive"
BRANCH = "main"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(HERE, "state", "last_sha.txt")
LINKS_URL = "https://raw.githubusercontent.com/%s/%s/links.txt" % (REPO, BRANCH)
COMMITS_URL = ("https://api.github.com/repos/%s/commits?path=links.txt&sha=%s&per_page=1"
               % (REPO, BRANCH))


def latest_sha():
    req = urllib.request.Request(COMMITS_URL, headers={"User-Agent": "instinct-intake"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read().decode())
    return data[0]["sha"] if data else ""


def last_sha():
    if os.path.exists(STATE):
        return open(STATE).read().strip()
    return ""


def fetch_links():
    req = urllib.request.Request(LINKS_URL, headers={"User-Agent": "instinct-intake"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mark", default="", help="sha to remember after a successful upload")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    if args.mark:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        open(STATE, "w").write(args.mark.strip())
        print(json.dumps({"status": "marked", "sha": args.mark.strip()}))
        return 0

    sha = latest_sha()
    if not args.force and sha and sha == last_sha():
        print(json.dumps({"status": "unchanged", "sha": sha}))
        return 0

    text = fetch_links()
    open(os.path.join(HERE, "state", "links_snapshot.txt"), "w").write(text)

    out = subprocess.run([sys.executable, os.path.join(HERE, "scripts", "local_intake.py"),
                          "--links-file", os.path.join(HERE, "state", "links_snapshot.txt")],
                         capture_output=True, text=True)
    sys.stderr.write(out.stdout[-2000:])
    if out.returncode not in (0, 1):
        print(json.dumps({"status": "error", "sha": sha, "log": out.stdout[-1500:] + out.stderr[-1500:]}))
        return 1

    manifest_path = None
    for line in out.stdout.splitlines():
        if line.strip().startswith('"out_dir"'):
            manifest_path = line.split(':', 1)[1].strip().strip('",')
    if not manifest_path:
        print(json.dumps({"status": "empty", "sha": sha}))
        return 0

    man = json.load(open(os.path.join(manifest_path, "manifest.json")))
    print(json.dumps({"status": "downloaded", "sha": sha, "batch": man["batch"],
                      "dir": manifest_path, "files": man["videos"],
                      "failures": man["failures"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
