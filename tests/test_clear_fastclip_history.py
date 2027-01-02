from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "Clear-FastClipHistory.ps1"
PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"
SHELLS = [name for name in ("powershell.exe", "pwsh.exe") if shutil.which(name)]

FIXTURE = '''
import json
import os
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget

root = Path(__file__).resolve().parent
app = QApplication([])
app.setQuitOnLastWindowClosed(False)
window = QWidget()
window.winId()  # Hidden native Qt window, also present in a tray application.
history_path = root / "clipboard_history.txt"
history = json.loads(history_path.read_text(encoding="utf-8"))
first_start = not (root / "ready.json").exists()
if first_start:
    # A last in-memory cell must be included in the backup and then cleared.
    history["tabs"][0]["items"].append({"kind": "text", "text": "last unsaved cell"})
def shutdown():
    history_path.write_text(json.dumps(history, ensure_ascii=False), encoding="utf-8")
    (root / "shutdown.txt").write_text("graceful", encoding="utf-8")
app.aboutToQuit.connect(shutdown)
(root / "ready.json").write_text(json.dumps({"pid": os.getpid(), "first": first_start}), encoding="utf-8")
QTimer.singleShot(30000, app.quit)  # Test process can never outlive its timeout.
app.exec()
'''


@unittest.skipUnless(os.name == "nt" and SHELLS, "Windows PowerShell required")
class ClearFastClipHistoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="fastclip-clear-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.history = {
            "version": 5,
            "active_tab": "Работа",
            "tabs": [
                {"name": "Буфер", "items": [{"kind": "text", "text": "Удалить", "pinned": True}]},
                {"name": "Фото", "items": [{"kind": "image", "image_path": "clipboard_images/shared.png", "pinned": True}]},
                {"name": "Работа", "capture_locked": True, "items": [
                    {"kind": "text", "text": "Сохранить\nвсё", "pinned": True, "note": "Заметка"},
                    {"kind": "text", "text": "Незакреплённое", "pinned": False},
                    {"kind": "image", "image_path": "clipboard_images/shared.png", "pinned": True},
                ]},
            ],
        }
        self.history_path = self.root / "clipboard_history.txt"
        self.original = json.dumps(self.history, ensure_ascii=False).encode("utf-8")
        self.history_path.write_bytes(self.original)
        self.settings_path = self.root / "settings.json"
        self.settings = json.dumps({"user_tabs": self.history["tabs"][2:], "tabs_state": {
            "order": ["Буфер", "Фото", "Работа"], "active_tab": "Работа",
        }}, ensure_ascii=False).encode("utf-8")
        self.settings_path.write_bytes(self.settings)
        (self.root / "clipboard_images").mkdir()
        self.image_path = self.root / "clipboard_images" / "shared.png"
        self.image_path.write_bytes(b"user-tab-image")
        (self.root / "fastclip.pyw").write_text(FIXTURE, encoding="utf-8")
        self.processes: list[subprocess.Popen] = []
        self.addCleanup(self.stop_fixtures)

    def stop_fixtures(self) -> None:
        for process in self.processes:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
        marker = self.root / "ready.json"
        if marker.exists():
            fixture_pid = json.loads(marker.read_text())["pid"]
            # The PID belongs to our own isolated fixture, never real FastClip.
            subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId = {fixture_pid}'; "
                "if ($p -and $p.CommandLine -and $p.CommandLine.Contains($env:FASTCLIP_TEST_ROOT)) "
                "{ Stop-Process -Id $p.ProcessId -ErrorAction SilentlyContinue }"],
                env={**os.environ, "FASTCLIP_TEST_ROOT": str(self.root)}, capture_output=True, timeout=15)

    def run_script(self, shell: str, *, what_if: bool = False) -> subprocess.CompletedProcess:
        # Ignore unrelated installed FastClip processes in the test harness only.
        # Production script remains conservative when an elevated process hides its path.
        command = """
function Get-CimInstance {
    param($ClassName, $Filter)
    CimCmdlets\\Get-CimInstance -ClassName $ClassName -Filter $Filter |
        Where-Object { $_.Name -ine 'FastClip.exe' }
}
try {
    & $env:FASTCLIP_TEST_SCRIPT -AppDirectory $env:FASTCLIP_TEST_ROOT -PythonExecutable $env:FASTCLIP_TEST_PYTHON WHATIF
} catch { [Console]::Error.WriteLine($_.Exception.ToString()); exit 1 }
""".replace("WHATIF", "-WhatIf" if what_if else "")
        return subprocess.run([shell, "-NoProfile", "-Command", command],
            env={**os.environ, "FASTCLIP_TEST_SCRIPT": str(SCRIPT),
                "FASTCLIP_TEST_ROOT": str(self.root), "FASTCLIP_TEST_PYTHON": str(PYTHONW)},
            capture_output=True, timeout=40)

    def assert_preserved(self) -> None:
        self.assertEqual(self.settings, self.settings_path.read_bytes())
        self.assertEqual(b"user-tab-image", self.image_path.read_bytes())
        state = json.loads(self.history_path.read_text(encoding="utf-8"))
        self.assertEqual([], state["tabs"][0]["items"])
        self.assertEqual([], state["tabs"][1]["items"])
        self.assertEqual(self.history["tabs"][2], state["tabs"][2])
        self.assertEqual("Работа", state["active_tab"])
        self.assertEqual(5, state["version"])
        self.assertFalse(list(self.root.glob(".fastclip-clear-*.tmp")))

    def test_closed_app_clears_pinned_system_cells_and_preserves_user_data(self) -> None:
        for shell in SHELLS:
            with self.subTest(shell=shell):
                self.history_path.write_bytes(self.original)
                result = self.run_script(shell)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assert_preserved()
        for backup in self.root.glob("*.bak"):
            self.assertEqual(self.original, backup.read_bytes())

    def test_what_if_changes_nothing(self) -> None:
        for shell in SHELLS:
            result = self.run_script(shell, what_if=True)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual(self.original, self.history_path.read_bytes())
            self.assertFalse(list(self.root.glob("*.bak")))

    def test_invalid_history_is_not_overwritten(self) -> None:
        for content in (b'{"tabs":', b'{"tabs": {}}', b'{"tabs": [{"name":"x"}]}'):
            self.history_path.write_bytes(content)
            result = self.run_script(SHELLS[0])
            self.assertNotEqual(0, result.returncode)
            self.assertEqual(content, self.history_path.read_bytes())
            self.assertFalse(list(self.root.glob("*.bak")))

    def test_second_clear_does_not_create_another_backup(self) -> None:
        self.assertEqual(0, self.run_script(SHELLS[0]).returncode)
        backups = list(self.root.glob("*.bak"))
        result = self.run_script(SHELLS[0])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(backups, list(self.root.glob("*.bak")))

    def test_old_backups_are_removed_and_latest_is_kept(self) -> None:
        for index in range(3):
            path = self.root / f"clipboard_history.txt.2026010{index + 1}-000000.{index:032x}.bak"
            path.write_bytes(b"old")
            old_time = time.time() - (index + 1) * 3600
            os.utime(path, (old_time, old_time))
        result = self.run_script(SHELLS[0])
        self.assertEqual(0, result.returncode, result.stderr)
        backups = list(self.root.glob("clipboard_history.txt.*.bak"))
        self.assertEqual(1, len(backups))
        self.assertEqual(self.original, backups[0].read_bytes())

    def test_already_empty_history_keeps_only_newest_backup(self) -> None:
        self.assertEqual(0, self.run_script(SHELLS[0]).returncode)
        newest = list(self.root.glob("clipboard_history.txt.*.bak"))
        self.assertEqual(1, len(newest))
        older = self.root / "clipboard_history.txt.20200101-000000.00000000000000000000000000000000.bak"
        older.write_bytes(b"older")
        old_time = time.time() - 3600
        os.utime(older, (old_time, old_time))
        result = self.run_script(SHELLS[0])
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(newest, list(self.root.glob("clipboard_history.txt.*.bak")))

    def test_running_qt_app_exits_gracefully_and_restarts_with_empty_system_tabs(self) -> None:
        for shell in SHELLS:
            with self.subTest(shell=shell):
                self.history_path.write_bytes(self.original)
                for path in (self.root / "ready.json", self.root / "shutdown.txt"):
                    path.unlink(missing_ok=True)
                process = subprocess.Popen([str(PYTHONW), str(self.root / "fastclip.pyw")])
                self.processes.append(process)
                marker = self.root / "ready.json"
                deadline = time.monotonic() + 10
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(0.1)
                self.assertTrue(marker.exists(), "Qt fixture did not start")
                result = self.run_script(shell, what_if=True)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertIsNone(process.poll(), "WhatIf stopped the fixture")
                self.assertEqual(self.original, self.history_path.read_bytes())
                result = self.run_script(shell)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(0, process.wait(timeout=5))
                self.assertEqual("graceful", (self.root / "shutdown.txt").read_text())
                restarted = json.loads(marker.read_text())
                self.assertNotEqual(process.pid, restarted["pid"])
                self.assertFalse(restarted["first"])
                self.assert_preserved()
                saved = [json.loads(path.read_text(encoding="utf-8")) for path in self.root.glob("*.bak")]
                self.assertTrue(any(s["tabs"][0]["items"][-1].get("text") == "last unsaved cell" for s in saved))
                self.stop_fixtures()


if __name__ == "__main__":
    unittest.main()
