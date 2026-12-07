# Push to Cloud

Pick files and folders from any drive once. Press **Push to Cloud** to back them up to Google Drive, in a folder called `PushToCloud Backup` that mirrors the disk (`C/Users/...`, `D/...`). Only new or changed files are uploaded.

## One-time setup

1. Install Python 3.10 or later, then run `pip install -r requirements.txt`.
2. In [Google Cloud Console](https://console.cloud.google.com/), create a project and enable the **Google Drive API**.
3. Under **APIs & Services → OAuth consent screen**, choose External and add your dad's Gmail address as a test user. Then click **Publish app** so the status reads "In production". If you skip this, Google expires the login every 7 days. The app uses only the `drive.file` scope, so no Google review is needed. Your dad will see an "unverified app" screen once; click Advanced → Continue.
4. Under **Credentials → Create credentials → OAuth client ID → Desktop app**, download the JSON and save it next to `backup.py` as `credentials.json`.
5. Run `pythonw backup.py`. The first time you press Push, a browser opens for the Google login. After that the login is saved in `token.json`.

To give your dad a desktop icon, create a shortcut whose target is `pythonw.exe "E:\pushToCloud\backup.py"`.

## Files it keeps (next to backup.py)

- `selection.json`: the files and folders that are picked
- `index.json`: what has already been uploaded. Delete it to force a full re-upload.
- `token.json`: the saved login. Keep it private.
- `failed.txt`: files that could not be read in the last run, such as locked files

## Test

`python test_backup.py`
