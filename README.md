# video-links-to-drive

His input box for video links. Paste links, and the videos land in Google Drive
(account **anuragwankhede65@gmail.com**, folder **Video Intake**).

This repository holds **only the links**. It is not the thing that downloads them.

## What runs where

| Step | Where it runs |
|------|----------------|
| Paste the links | GitHub, in `links.txt` (or the Run workflow box) |
| Read the list, download the videos | Instinct, on its own machine, on a schedule |
| Create the batch folder, upload, share it | Instinct, into Google Drive |

There is no GitHub Action doing the work, and no Google credential stored in this
repository. Nothing private goes in here: only video links.

## How to use it

1. Open `links.txt`.
2. Tap the pencil.
3. Paste your links, separated by commas or one per line.
4. Commit changes.

That is the whole job. The next intake pass picks the list up, downloads every link
and creates one Drive folder named `YYYY-MM-DD HH:MM` inside **Video Intake**, holding
the videos plus a `manifest.json` with each source link, file name, size and Drive
link. The folder is shared as "anyone with the link".

Want a readable folder name? Add a line anywhere in the file:

```
#name: diwali reels
```

The folder then becomes `2026-12-24 19:05 diwali reels`.

Each link is processed once. The intake keeps a marker of what it already handled, so
re-saving the same file does not download or upload anything twice.

## Supported links

- Instagram reels and posts - yes
- YouTube videos and Shorts - **not yet**. YouTube asks a server for a sign-in
  ("Sign in to confirm you're not a bot") and that needs cookies from his own browser.
  Until he supplies them, YouTube links are reported as failed and skipped.
- Other sites yt-dlp supports - usually yes.

## When a link fails

The batch still finishes. The run summary lists each failed link with the reason, and
`manifest.json` in the Drive folder records it under `failures`, so nothing fails
silently and nothing is retried behind his back.
