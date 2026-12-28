import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tidisle.services import netease as mod
from tidisle.services.netease import NeteaseLog


def _encode(text: str) -> bytes:
    return bytes(mod._INV[b] for b in text.encode("utf-8")) + bytes([mod.NEWLINE])


def _event(pid: int, event: str, data: dict) -> bytes:
    line = (
        f'[{pid}:23184:1228/214103:{int(mod._k32.GetTickCount64())}:INFO:app.cpp(1231)] '
        f'[2026-12-28 21:41:03] 【playing】,"{event}",'
        + json.dumps(data, ensure_ascii=False)
    )
    return _encode(line)


def _track_data(song_id: str = "1318831487", title: str = "Karma") -> dict:
    return {
        "id": song_id,
        "duration": 188906,
        "name": title,
        "artists": [{"name": "Summer Walker"}],
        "album": {"name": "Karma (Deluxe)", "picUrl": "https://example.invalid/cover.jpg"},
    }


def _resume_data(song_id: str = "1318831487") -> dict:
    return {"bitrate": 320, "type": 4, "songId": song_id, "fileSize": 1234}


class NeteaseResumeTests(unittest.TestCase):
    def make_file(self, content: bytes = b""):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name) / "cloudmusic.elog"
        path.write_bytes(content)
        return path

    def test_resume_after_restart_restores_song_metadata(self):
        # 上一进程留下了歌曲信息，随后退出；新进程续播时只写“load 完成”和 songId。
        path = self.make_file(_event(111, "checkPlayPrivilege", _track_data()))
        ne = NeteaseLog(str(path))
        with mock.patch.object(mod.psutil, "pid_exists", side_effect=lambda pid: pid == 111):
            ne.poll()
            first = ne.snapshot()
        self.assertEqual(first["title"], "Karma")
        self.assertEqual(first["artist"], "Summer Walker")

        with mock.patch.object(mod.psutil, "pid_exists", return_value=False):
            self.assertIsNone(ne.snapshot())

        with path.open("ab") as f:
            f.write(_event(222, "native播放资源load完成，开始播放", _resume_data()))
        with mock.patch.object(mod.psutil, "pid_exists", side_effect=lambda pid: pid == 222):
            ne.poll()
            resumed = ne.snapshot()
        self.assertIsNotNone(resumed)
        self.assertEqual(resumed["song_id"], "1318831487")
        self.assertEqual(resumed["title"], "Karma")
        self.assertEqual(resumed["artist"], "Summer Walker")
        self.assertEqual(resumed["album"], "Karma (Deluxe)")
        self.assertEqual(resumed["cover"], "https://example.invalid/cover.jpg")
        self.assertTrue(resumed["playing"])
        self.assertEqual(ne.pid, 222)

    def test_resume_finds_metadata_outside_recent_preload_window(self):
        # 新进程续播的歌曲信息可能在最近 4MB 日志之前，需要按 songId 从更早日志恢复。
        old = _event(111, "checkPlayPrivilege", _track_data())
        filler = _encode("[1:2:1228/214103:1:INFO:other.cpp(1)] filler log line " + "x" * 80) * 40
        resume = _event(222, "native播放资源load完成，开始播放", _resume_data())
        path = self.make_file(old + filler + resume)
        ne = NeteaseLog(str(path))
        with mock.patch.object(mod, "PRELOAD_BYTES", 1024), \
                mock.patch.object(mod.psutil, "pid_exists", side_effect=lambda pid: pid == 222):
            ne.poll()
            resumed = ne.snapshot()
        self.assertIsNotNone(resumed)
        self.assertEqual(resumed["title"], "Karma")
        self.assertEqual(resumed["artist"], "Summer Walker")

    def test_new_song_event_replaces_previous_track(self):
        path = self.make_file(_event(111, "checkPlayPrivilege", _track_data()))
        with path.open("ab") as f:
            f.write(_event(
                111,
                "playOneTrackInPlayingList",
                {"id": "1931191699", "track": _track_data("1931191699", "No Love")},
            ))
        ne = NeteaseLog(str(path))
        with mock.patch.object(mod.psutil, "pid_exists", side_effect=lambda pid: pid == 111):
            ne.poll()
            snapshot = ne.snapshot()
        self.assertEqual(snapshot["song_id"], "1931191699")
        self.assertEqual(snapshot["title"], "No Love")
        self.assertTrue(snapshot["playing"])

    def test_resume_without_any_metadata_stays_hidden_until_metadata_arrives(self):
        path = self.make_file(_event(222, "native播放资源load完成，开始播放", _resume_data("999")))
        ne = NeteaseLog(str(path))
        with mock.patch.object(mod.psutil, "pid_exists", side_effect=lambda pid: pid == 222):
            ne.poll()
            self.assertIsNone(ne.snapshot())
            with path.open("ab") as f:
                f.write(_event(222, "checkPlayPrivilege", _track_data("999", "Later Title")))
            ne.poll()
            snapshot = ne.snapshot()
        self.assertEqual(snapshot["title"], "Later Title")


if __name__ == "__main__":
    unittest.main()
