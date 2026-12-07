"""Self-check for the offline logic. Run: python test_backup.py"""
import os
import tempfile
from pathlib import Path

import backup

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

assert backup.drive_folders(r"C:\Users\Dad\a.txt") == [backup.ROOT_NAME, "C", "Users", "Dad"]
assert backup.drive_folders(r"E:\x.txt") == [backup.ROOT_NAME, "E"]
print("ok")
