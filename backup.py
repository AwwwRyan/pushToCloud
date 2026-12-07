"""Push to Cloud: pick files/folders once, back them up to Google Drive with one click."""
import json
import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

HERE = Path(__file__).resolve().parent
SELECTION = HERE / "selection.json"  # the remembered list of files/folders
INDEX = HERE / "index.json"  # local path -> [mtime, size, drive id]; lets us skip unchanged files
TOKEN = HERE / "token.json"  # saved Google login (refresh token), so login happens once
CREDS = HERE / "credentials.json"  # OAuth client from Google Cloud Console
SCOPES = ["https://www.googleapis.com/auth/drive.file"]  # app only sees files it created
ROOT_NAME = "PushToCloud Backup"


def load(p, default):
    return json.loads(p.read_text("utf-8")) if p.exists() else default


def save(p, data):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), "utf-8")
    os.replace(tmp, p)  # atomic, so a crash never leaves a half-written file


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
    """C:\\Users\\Dad\\a.txt -> [ROOT_NAME, 'C', 'Users', 'Dad'] (mirrors the disk on Drive)."""
    p = Path(path)
    return [ROOT_NAME, p.drive.rstrip(":").strip("\\") or "root", *p.parent.parts[1:]]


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


def root_alive(svc, index):
    """If the backup folder was deleted/trashed on Drive, forget everything so it is re-uploaded."""
    from googleapiclient.errors import HttpError

    rid = index.get("dir:/" + ROOT_NAME)
    if not rid:
        return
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
    root_alive(svc, index)
    done = skipped = 0
    failed = []
    try:
        for i, path in enumerate(iter_files(selection), 1):
            report(f"Checked {i} files, uploaded {done}... {path}")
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


# ---------------- Window ----------------

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Push to Cloud")
        self.geometry("760x480")
        self.option_add("*Font", "{Segoe UI} 11")
        self.sel = load(SELECTION, [])
        self.msg = "Ready."

        self.lb = tk.Listbox(self, selectmode=tk.EXTENDED)
        self.lb.pack(fill="both", expand=True, padx=8, pady=8)
        bar = tk.Frame(self)
        bar.pack(fill="x", padx=8)
        for text, cmd in [("Add folder", self.add_folder), ("Add files", self.add_files),
                          ("Remove selected", self.remove)]:
            tk.Button(bar, text=text, command=cmd).pack(side="left", padx=2)
        self.btn = tk.Button(bar, text="Push to Cloud", command=self.push, bg="#1a73e8", fg="white")
        self.btn.pack(side="right")
        self.status = tk.Label(self, anchor="w")
        self.status.pack(fill="x", padx=8, pady=6)
        self.refresh()
        self.poll()

    def refresh(self):
        self.sel = sorted(set(self.sel))
        save(SELECTION, self.sel)
        self.lb.delete(0, "end")
        for s in self.sel:
            self.lb.insert("end", s)

    def add_folder(self):
        d = filedialog.askdirectory(title="Choose a folder to back up")
        if d:
            self.sel.append(str(Path(d)))
            self.refresh()

    def add_files(self):
        self.sel += [str(Path(f)) for f in filedialog.askopenfilenames(title="Choose files to back up")]
        self.refresh()

    def remove(self):
        drop = {self.lb.get(i) for i in self.lb.curselection()}
        self.sel = [s for s in self.sel if s not in drop]
        self.refresh()

    def poll(self):  # tkinter is not thread-safe: the worker sets self.msg, the UI thread shows it
        self.status.config(text=self.msg[:140])
        self.after(200, self.poll)

    def push(self):
        if not self.sel:
            messagebox.showinfo("Push to Cloud", "Add some files or folders first.")
            return
        self.btn.config(state="disabled")
        threading.Thread(target=self.work, daemon=True).start()

    def work(self):
        try:
            done, skipped, failed = push(self.sel, lambda m: setattr(self, "msg", m))
            self.msg = f"Done. Uploaded {done}, unchanged {skipped}, failed {len(failed)}."
            if failed:
                (HERE / "failed.txt").write_text("\n".join(failed), "utf-8")
                self.msg += " See failed.txt."
        except Exception as e:
            self.msg = f"Backup stopped: {e}"
        finally:
            self.after(0, lambda: self.btn.config(state="normal"))


if __name__ == "__main__":
    App().mainloop()
