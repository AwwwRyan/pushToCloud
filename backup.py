"""Backup: pick files/folders once, back them up to Google Drive with one click."""
import json
import os
import threading
import time
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
SELECTION = HERE / "selection.json"  # the remembered list of files/folders
INDEX = HERE / "index.json"  # local path -> [mtime, size, drive id]; lets us skip unchanged files
LAST = HERE / "last.json"  # summary of the last backup, shown in the window
FAILED = HERE / "failed.txt"
TOKEN = HERE / "token.json"  # saved Google login (refresh token), so login happens once
CREDS = HERE / "credentials.json"  # OAuth client from Google Cloud Console
SCOPES = ["https://www.googleapis.com/auth/drive.file"]  # app only sees files it created
ROOT_NAME = "Backup"


def load(p, default):
    return json.loads(p.read_text("utf-8")) if p.exists() else default


def save(p, data):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), "utf-8")
    os.replace(tmp, p)  # atomic, so a crash never leaves a half-written file


# ---------------- Selection logic ----------------

def norm(p):
    return os.path.normcase(os.path.normpath(p))


def inside(child, parent):
    """Both normed. True if child is strictly below parent (D:\\Photos is not inside D:\\Photo)."""
    return child.startswith(parent.rstrip("\\") + "\\")


def state(path, sel):
    """on: picked itself; inherited: a parent is picked; partial: something inside is picked; off."""
    n = norm(path)
    if n in sel:
        return "on"
    if any(inside(n, s) for s in sel):
        return "inherited"
    if any(inside(s, n) for s in sel):
        return "partial"
    return "off"


def toggled(selection, path):
    n = norm(path)
    if any(norm(s) == n for s in selection):
        return [s for s in selection if norm(s) != n]
    # picking a folder makes picks inside it redundant
    return sorted([s for s in selection if not inside(norm(s), n)] + [os.path.normpath(path)])


def iter_files(selection):
    """Every file under the selection, once each (overlapping picks are deduped)."""
    seen = set()
    for s in selection:
        p = Path(s)
        walk = [(str(p.parent), [], [p.name])] if p.is_file() else os.walk(p)  # os.walk skips unreadable dirs
        for root, _, files in walk:
            for f in files:
                fp = Path(root, f)
                if fp not in seen:
                    seen.add(fp)
                    yield fp


def needs_upload(path, index):
    st = path.stat()
    prev = index.get(str(path))
    return prev is None or prev[0] != st.st_mtime or prev[1] != st.st_size


def drive_folders(path):
    """D:\\Photos\\a.jpg -> ['Backup', 'D', 'Photos'] (mirrors the disk on Drive)."""
    p = Path(path)
    return [ROOT_NAME, p.drive.rstrip(":").strip("\\") or "root", *p.parent.parts[1:]]


def drive_url(path, index):
    """Link to the uploaded copy of a local file/folder ('' = root Backup folder), or None if not uploaded."""
    if not path:
        fid = index.get("dir:/" + ROOT_NAME)
        return fid and "https://drive.google.com/drive/folders/" + fid
    if path in index:
        return "https://drive.google.com/file/d/" + index[path][2] + "/view"
    fid = index.get("dir:/" + "/".join(drive_folders(Path(path, "_"))))  # the folder as a parent of a child
    return fid and "https://drive.google.com/drive/folders/" + fid


# ---------------- Google Drive ----------------

def drive_service():
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES) if TOKEN.exists() else None
    if creds and not creds.valid and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:  # revoked or expired: log in again
            creds = None
    if not creds or not creds.valid:
        if not CREDS.exists():
            raise FileNotFoundError(f"Missing {CREDS.name}. See README.md for setup.")
        creds = InstalledAppFlow.from_client_secrets_file(str(CREDS), SCOPES).run_local_server(port=0)
    TOKEN.write_text(creds.to_json())
    return build("drive", "v3", credentials=creds)


def folder_id(svc, names, index):
    parent, key = None, ""
    for name in names:
        key += "/" + name
        fid = index.get("dir:" + key)
        if not fid:
            body = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
            if parent:
                body["parents"] = [parent]
            fid = svc.files().create(body=body, fields="id").execute()["id"]
            index["dir:" + key] = fid
        parent = fid
    return parent


def check_root(svc, index):
    """If the Backup folder is unknown, deleted or trashed on Drive, forget everything so it is re-uploaded."""
    from googleapiclient.errors import HttpError

    rid = index.get("dir:/" + ROOT_NAME)
    if rid:
        try:
            if not svc.files().get(fileId=rid, fields="trashed").execute()["trashed"]:
                return
        except HttpError as e:
            if e.resp.status != 404:
                raise
    index.clear()


def upload(svc, path, index):
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload

    st = path.stat()
    media = lambda: MediaFileUpload(str(path), resumable=st.st_size > 0)  # resumable rejects empty files
    prev = index.get(str(path))
    fid = prev[2] if prev else None
    if fid:
        try:
            svc.files().update(fileId=fid, media_body=media()).execute()  # new version of the same file
        except HttpError as e:
            if e.resp.status != 404:
                raise
            fid = None  # file was deleted on Drive: upload it fresh
    if not fid:
        parent = folder_id(svc, drive_folders(path), index)
        body = {"name": path.name, "parents": [parent]}
        fid = svc.files().create(body=body, media_body=media(), fields="id").execute()["id"]
    index[str(path)] = [st.st_mtime, st.st_size, fid]


def push(selection, report):
    svc = drive_service()
    index = load(INDEX, {})
    check_root(svc, index)
    files = list(iter_files(selection))
    done = skipped = 0
    failed = []
    try:
        for i, path in enumerate(files, 1):
            report(i, len(files), path)
            try:
                if not needs_upload(path, index):
                    skipped += 1
                    continue
                upload(svc, path, index)
                done += 1
                if done % 20 == 0:
                    save(INDEX, index)
            except Exception as e:  # locked/unreadable file: note it and keep going
                failed.append(f"{path}: {e}")
    finally:
        save(INDEX, index)
    return done, skipped, failed


# ---------------- Window (ui.html talks to this) ----------------

class Api:
    def __init__(self):
        self._sel = load(SELECTION, [])
        last = load(LAST, None)
        self._st = {"running": False, "done": 0, "total": 0, "current": "", "msg": "",
                    "error": "Last backup failed: " + last["error"] if last and last.get("error") else "",
                    "last": last}

    def list_dir(self, path, mode):
        sel = {norm(s) for s in self._sel}
        if not path:
            items = [{"name": d.rstrip("\\"), "path": d, "dir": True, "drive": True} for d in os.listdrives()]
        else:
            try:
                entries = list(os.scandir(path))
            except OSError as e:
                return {"error": e.strerror or str(e), "items": [], "count": len(sel)}
            items = []
            for e in entries:
                try:
                    is_dir, st = e.is_dir(), e.stat()
                except OSError:
                    continue
                items.append({"name": e.name, "path": e.path, "dir": is_dir,
                              "size": None if is_dir else st.st_size, "mtime": st.st_mtime})
        index = load(INDEX, {})
        for it in items:
            it["state"] = state(it["path"], sel)
            it["url"] = drive_url(it["path"], index)
        if mode == "backup" and not (path and state(path, sel) in ("on", "inherited")):
            items = [it for it in items if it["state"] != "off"]  # only show the way to picked items
        items.sort(key=lambda it: (not it["dir"], it["name"].lower()))
        return {"items": items, "count": len(sel), "url": drive_url(path, index)}

    def open_url(self, url):
        if url.startswith("https://drive.google.com/"):  # only ever open Drive links
            webbrowser.open(url)

    def root_url(self):
        return drive_url("", load(INDEX, {}))

    def toggle(self, path):
        self._sel = toggled(self._sel, path)
        save(SELECTION, self._sel)

    def open_path(self, path):
        os.startfile(path)

    def open_failed(self):
        if FAILED.exists():
            os.startfile(FAILED)

    def status(self):
        return self._st

    def backup(self):
        if self._st["running"]:
            return
        if not self._sel:
            self._st["error"] = "Pick at least one folder or file first (This PC tab)."
            return
        self._st.update(running=True, error="", done=0, total=0, current="",
                        msg="Connecting to Google Drive…" if TOKEN.exists()
                        else "Sign in to Google in the browser window that just opened…")
        threading.Thread(target=self._work, args=(list(self._sel),), daemon=True).start()

    def _work(self, sel):
        st = self._st
        try:
            st["last"] = run(sel, lambda i, n, p: st.update(done=i, total=n, current=p.name))
        except Exception as e:
            st["error"] = str(e)
        finally:
            st["running"] = False


def run(sel, report=lambda *a: None):
    """One backup; the result (or error) goes to last.json so the window shows it, even after a scheduled run."""
    try:
        up, skip, failed = push(sel, report)
    except Exception as e:
        save(LAST, {**load(LAST, {}), "error": str(e), "error_when": time.time()})
        raise
    FAILED.write_text("\n".join(failed), "utf-8") if failed else FAILED.unlink(missing_ok=True)
    last = {"when": time.time(), "uploaded": up, "unchanged": skip, "failed": len(failed)}
    save(LAST, last)
    return last


if __name__ == "__main__":
    import sys

    if "--auto" in sys.argv:  # scheduled run: no window
        if not TOKEN.exists():
            sys.exit("Open the app and back up once by hand first, to sign in to Google.")  # never pop a login unattended
        run(load(SELECTION, []))
        sys.exit()

    import webview

    webview.create_window("Backup", str(HERE / "ui.html"), js_api=Api(), width=1060, height=720,
                          min_size=(760, 480), background_color="#F4F5F7")
    webview.start()
