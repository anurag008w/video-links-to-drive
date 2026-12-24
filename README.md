# video-links-to-drive

Paste video links, and the videos land in a dated folder in Google Drive
(account **anuragwankhede65@gmail.com**, folder **Video Intake**).

Works with Instagram reels, YouTube videos and Shorts, and anything else yt-dlp reads.

## How to use it

**Option 1 - edit the file (normal way)**

1. Open `links.txt`.
2. Tap the pencil (edit).
3. Paste your links, separated by commas or one per line.
4. Commit changes.

The download starts on its own. When it finishes you get a new folder named with the
date and time, holding every video plus a `manifest.json` with each source link,
file name, size and Drive link. The batch folder is shared as "anyone with the link".

Want a readable folder name? Add a line anywhere in the file:

```
#name: diwali reels
```

**Option 2 - Run workflow button**

Actions -> "Links to Drive" -> Run workflow -> paste the links in the box -> Run.
Use this when you do not want to edit `links.txt`.

## Layout

```
links.txt                          your input (one save = one batch)
scripts/fetch_to_drive.py          parses the links, downloads, uploads, writes manifest.json
.github/workflows/intake.yml       runs it on GitHub's machine
```

## How Drive access works

The workflow does not hold a Google password or a Google service account. It asks a
small Apps Script web app deployed on the owner's Google account for a short-lived
access token, using two repository secrets:

- `DRIVE_BRIDGE_URL` - the web app URL
- `DRIVE_BRIDGE_SECRET` - shared secret the web app checks

## If a link fails

The run finishes with a red mark and the summary lists exactly which link failed and
why. Nothing is silently skipped: the other links in the batch still upload.

YouTube sometimes asks a server for a sign-in ("Sign in to confirm you're not a bot").
If that starts happening, a `YT_COOKIES` secret with exported YouTube cookies is
supported (written to a file and passed to yt-dlp).
