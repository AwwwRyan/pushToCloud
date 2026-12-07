"""Self-check for the offline logic. Run: python test_backup.py"""
import os
import tempfile
from pathlib import Path

import backup
from backup import norm, state, toggled

with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    (d / "sub").mkdir()
    (d / "a.txt").write_text("a")
    (d / "sub" / "b.txt").write_text("bb")

    # folder + a file inside it: each file listed once
    files = sorted(backup.iter_files([str(d), str(d / "a.txt")]))
    assert files == [d / "a.txt", d / "sub" / "b.txt"], files

    index = {}
    assert backup.needs_upload(d / "a.txt", index)
    st = (d / "a.txt").stat()
    index[str(d / "a.txt")] = [st.st_mtime, st.st_size, "id1"]
    assert not backup.needs_upload(d / "a.txt", index)
    (d / "a.txt").write_text("changed")
    os.utime(d / "a.txt", (st.st_mtime + 5, st.st_mtime + 5))
    assert backup.needs_upload(d / "a.txt", index)

    assert list(backup.iter_files([str(d / "missing")])) == []

    api = backup.Api.__new__(backup.Api)
    api._sel = [str(d / "sub")]
    listing = api.list_dir(str(d), "backup")["items"]  # backup view: only the way to picked items
    assert [i["name"] for i in listing] == ["sub"], listing
    assert len(api.list_dir(str(d), "pc")["items"]) == 2

assert backup.drive_folders(r"D:\Photos\a.jpg") == ["Backup", "D", "Photos"]
assert backup.drive_folders(r"E:\x.txt") == ["Backup", "E"]

sel = {norm(r"D:\Photos")}
assert state(r"d:\photos", sel) == "on"
assert state(r"D:\Photos\2023\a.jpg", sel) == "inherited"
assert state("D:\\", sel) == "partial"
assert state(r"D:\Photo", sel) == "off"  # prefix is not a parent
assert state("E:\\", sel) == "off"

s = toggled([r"D:\Photos\2023", r"E:\Docs"], r"D:\Photos")  # picking a parent absorbs its children
assert s == [r"D:\Photos", r"E:\Docs"], s
assert toggled(s, r"d:\photos") == [r"E:\Docs"]
print("ok")

idx = {"dir:/Backup": "R", "dir:/Backup/D": "Dd", "dir:/Backup/D/Photos": "P", r"D:\Photos\a.jpg": [0, 1, "F"]}
assert backup.drive_url("", idx).endswith("/folders/R")
assert backup.drive_url("D:\\", idx).endswith("/folders/Dd")
assert backup.drive_url(r"D:\Photos", idx).endswith("/folders/P")
assert backup.drive_url(r"D:\Photos\a.jpg", idx).endswith("/file/d/F/view")
assert backup.drive_url(r"D:\Other", idx) is None
print("ok links")
