# Retired.

# This was the version that uploaded straight from a GitHub Action through a Google
# token bridge. That approach is gone. Intake now runs on the Instinct side:
#   scripts/intake_pass.py   check links.txt for a new commit, download the batch
#   scripts/local_intake.py  the downloader (yt-dlp -> out/<batch>/ + manifest.json)
# See README.md.
