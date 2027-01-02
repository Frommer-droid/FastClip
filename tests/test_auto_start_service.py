from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.services.auto_start_service import (
    SW_SHOWNORMAL,
    AutoStartService,
    ElevationCancelledError,
)


@unittest.skipUnless(os.name == "nt", "Windows autostart requires Windows")
class AutoStartServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="fastclip-autostart-"))
        self.appdata = self.temp_dir / "AppData" / "Roaming"
        self.appdata.mkdir(parents=True)
        self.startup_dir = (
            self.appdata
            / "Microsoft"
            / "Windows"
            / "Start Menu"
            / "Programs"
            / "Startup"
        )
        self.env_patch = patch.dict(os.environ, {"APPDATA": str(self.appdata)})
        self.env_patch.start()
        self.resolve_patch = patch.object(
            AutoStartService,
            "_resolve_startup_dir",
            return_value=self.startup_dir,
        )
        self.resolve_patch.start()
        self.service = AutoStartService(app_name="FastClipTest")

    def tearDown(self) -> None:
        self.resolve_patch.stop()
        self.env_patch.stop()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_enabled_creates_valid_shortcut(self) -> None:
        self.service.set_enabled(True)

        self.assertTrue(self.service.is_enabled())
        self.assertFalse(self.service.is_elevated_enabled())
        self.assertTrue(self.service._shortcut_path.is_file())

    def test_disabled_removes_shortcut(self) -> None:
        self.service.set_enabled(True)
        self.service.set_enabled(False)

        self.assertFalse(self.service.is_enabled())
        self.assertFalse(self.service._shortcut_path.exists())

    def test_shortcut_with_missing_target_is_disabled(self) -> None:
        missing_target = self.temp_dir / "removed" / "FastClip.exe"
        self._write_shortcut(str(missing_target))

        self.assertFalse(self.service.is_enabled())

    def test_shortcut_with_missing_working_directory_is_disabled(self) -> None:
        target = self.temp_dir / "FastClip.exe"
        target.write_bytes(b"")
        self._write_shortcut(
            str(target),
            working_directory=str(self.temp_dir / "removed"),
        )

        self.assertFalse(self.service.is_enabled())

    def test_repair_recreates_stale_shortcut(self) -> None:
        self._write_shortcut(str(self.temp_dir / "removed" / "FastClip.exe"))
        self.assertFalse(self.service.is_enabled())

        self.assertTrue(self.service.repair_if_stale())
        self.assertTrue(self.service.is_enabled())

    def test_repair_keeps_valid_shortcut(self) -> None:
        self.service.set_enabled(True)

        self.assertFalse(self.service.repair_if_stale())

    def test_repair_without_shortcut_does_nothing(self) -> None:
        self.assertFalse(self.service.repair_if_stale())
        self.assertFalse(self.service._shortcut_path.exists())

    def test_repair_migrates_legacy_shortcut(self) -> None:
        legacy_dir = self.temp_dir / "legacy-startup"
        legacy_dir.mkdir()
        legacy_path = legacy_dir / "FastClipTest.lnk"
        target = self.temp_dir / "FastClip.exe"
        target.write_bytes(b"")
        self._write_shortcut(
            str(target),
            working_directory=str(self.temp_dir),
            path=legacy_path,
        )
        self.service._legacy_startup_dir = legacy_dir
        self.service._legacy_shortcut_path = legacy_path

        self.assertFalse(self.service._shortcut_path.exists())
        self.assertTrue(self.service.repair_if_stale())
        self.assertTrue(self.service.is_enabled())
        self.assertFalse(legacy_path.exists())

    def test_disable_removes_legacy_shortcut(self) -> None:
        legacy_dir = self.temp_dir / "legacy-startup"
        legacy_dir.mkdir()
        legacy_path = legacy_dir / "FastClipTest.lnk"
        target = self.temp_dir / "FastClip.exe"
        target.write_bytes(b"")
        self._write_shortcut(
            str(target),
            working_directory=str(self.temp_dir),
            path=legacy_path,
        )
        self.service._legacy_startup_dir = legacy_dir
        self.service._legacy_shortcut_path = legacy_path

        self.service.set_enabled(False)

        self.assertFalse(legacy_path.exists())

    def test_scheduled_task_xml_round_trip(self) -> None:
        target = self.temp_dir / "Папка & Тест" / "FastClip.exe"
        xml_text = self.service._build_scheduled_task_xml(
            user_id="PC\\User",
            target_path=str(target),
            arguments="",
            working_directory=str(target.parent),
        )

        self.assertIn("<RunLevel>HighestAvailable</RunLevel>", xml_text)
        self.assertIn("<LogonType>InteractiveToken</LogonType>", xml_text)
        self.assertIn("<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>", xml_text)
        self.assertIn("<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>", xml_text)
        self.assertIn("<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>", xml_text)

        parsed = self.service._parse_scheduled_task_xml(xml_text)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["Enabled"], "true")
        self.assertEqual(parsed["RunLevel"], "HighestAvailable")
        self.assertEqual(parsed["Execute"], str(target))
        self.assertEqual(parsed["Arguments"], "")
        self.assertEqual(parsed["WorkingDirectory"], str(target.parent))

    def test_scheduled_task_validation_rules(self) -> None:
        exe = self.temp_dir / "FastClip.exe"
        exe.write_bytes(b"")
        base_fields = {
            "Enabled": "true",
            "RunLevel": "HighestAvailable",
            "Execute": f'"{exe}"',
            "Arguments": "",
            "WorkingDirectory": str(self.temp_dir),
        }

        self.assertTrue(self.service._is_scheduled_task_valid(base_fields))
        self.assertFalse(
            self.service._is_scheduled_task_valid({**base_fields, "Enabled": "false"})
        )
        self.assertFalse(
            self.service._is_scheduled_task_valid(
                {**base_fields, "RunLevel": "LeastPrivilege"}
            )
        )
        self.assertFalse(
            self.service._is_scheduled_task_valid(
                {**base_fields, "Execute": str(self.temp_dir / "missing.exe")}
            )
        )
        self.assertFalse(
            self.service._is_scheduled_task_valid(
                {**base_fields, "WorkingDirectory": str(self.temp_dir / "missing-dir")}
            )
        )

    def test_set_elevated_enabled_creates_task_and_removes_shortcut(self) -> None:
        self.service.set_enabled(True)
        self.assertTrue(self.service._shortcut_path.exists())

        with patch.object(self.service, "_create_scheduled_task") as create_task:
            self.service.set_elevated_enabled(True)

        create_task.assert_called_once()
        self.assertFalse(self.service._shortcut_path.exists())

    def test_set_elevated_disabled_removes_task_and_creates_shortcut(self) -> None:
        exe = self.temp_dir / "FastClip.exe"
        exe.write_bytes(b"")
        valid_task = {
            "Enabled": "true",
            "RunLevel": "HighestAvailable",
            "Execute": str(exe),
            "Arguments": "",
            "WorkingDirectory": str(self.temp_dir),
        }

        with (
            patch.object(
                self.service, "_read_scheduled_task", return_value=valid_task
            ),
            patch.object(self.service, "_remove_scheduled_task") as remove_task,
        ):
            self.service.set_elevated_enabled(False)

        remove_task.assert_called_once()
        self.assertTrue(self.service._shortcut_path.exists())

    def test_set_enabled_false_removes_both_task_and_shortcut(self) -> None:
        self.service.set_enabled(True)
        self.assertTrue(self.service._shortcut_path.exists())

        with (
            patch.object(
                self.service,
                "_read_scheduled_task",
                return_value={"Enabled": "true", "RunLevel": "HighestAvailable"},
            ),
            patch.object(self.service, "_remove_scheduled_task") as remove_task,
        ):
            self.service.set_enabled(False)

        remove_task.assert_called_once()
        self.assertFalse(self.service._shortcut_path.exists())

    def test_disable_keeps_shortcut_when_uac_cancelled(self) -> None:
        self.service.set_enabled(True)

        with (
            patch.object(
                self.service,
                "_read_scheduled_task",
                return_value={"Enabled": "true", "RunLevel": "HighestAvailable"},
            ),
            patch.object(
                self.service,
                "_remove_scheduled_task",
                side_effect=ElevationCancelledError("cancelled"),
            ),
        ):
            with self.assertRaises(ElevationCancelledError):
                self.service.set_enabled(False)

        self.assertTrue(self.service._shortcut_path.exists())

    def test_repair_removes_duplicate_shortcut_when_elevated_task_valid(self) -> None:
        self.service.set_enabled(True)
        exe = self.temp_dir / "FastClip.exe"
        exe.write_bytes(b"")
        valid_task = {
            "Enabled": "true",
            "RunLevel": "HighestAvailable",
            "Execute": str(exe),
            "Arguments": "",
            "WorkingDirectory": str(self.temp_dir),
        }

        with patch.object(
            self.service, "_read_scheduled_task", return_value=valid_task
        ):
            repaired = self.service.repair_if_stale()

        self.assertTrue(repaired)
        self.assertFalse(self.service._shortcut_path.exists())

    def test_repair_skips_stale_elevated_task_when_not_admin(self) -> None:
        stale_task = {
            "Enabled": "true",
            "RunLevel": "HighestAvailable",
            "Execute": str(self.temp_dir / "removed" / "FastClip.exe"),
            "Arguments": "",
            "WorkingDirectory": str(self.temp_dir / "removed"),
        }

        with (
            patch.object(
                self.service, "_read_scheduled_task", return_value=stale_task
            ),
            patch.object(self.service, "is_running_as_admin", return_value=False),
            patch.object(self.service, "_create_scheduled_task") as create_task,
        ):
            repaired = self.service.repair_if_stale()

        self.assertFalse(repaired)
        create_task.assert_not_called()

    def test_repair_recreates_stale_elevated_task_when_admin(self) -> None:
        stale_task = {
            "Enabled": "true",
            "RunLevel": "HighestAvailable",
            "Execute": str(self.temp_dir / "removed" / "FastClip.exe"),
            "Arguments": "",
            "WorkingDirectory": str(self.temp_dir / "removed"),
        }

        with (
            patch.object(
                self.service, "_read_scheduled_task", return_value=stale_task
            ),
            patch.object(self.service, "is_running_as_admin", return_value=True),
            patch.object(self.service, "_create_scheduled_task") as create_task,
        ):
            repaired = self.service.repair_if_stale()

        self.assertTrue(repaired)
        create_task.assert_called_once()

    def test_relaunch_as_admin_uses_windowless_pythonw_in_dev(self) -> None:
        with patch.object(
            self.service, "_shell_execute_runas", return_value=0
        ) as runas_mock:
            launched = self.service.relaunch_as_admin()

        self.assertTrue(launched)
        runas_mock.assert_called_once()
        kwargs = runas_mock.call_args.kwargs
        self.assertEqual(kwargs["show_cmd"], SW_SHOWNORMAL)
        self.assertFalse(kwargs["wait"])
        self.assertEqual(Path(kwargs["executable"]).name.lower(), "pythonw.exe")
        self.assertIn("fastclip.pyw", kwargs["parameters"].lower())

    def test_relaunch_as_admin_uses_frozen_executable(self) -> None:
        fake_exe = self.temp_dir / "FastClip.exe"
        fake_exe.write_bytes(b"")
        with (
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "executable", str(fake_exe)),
            patch.object(
                self.service, "_shell_execute_runas", return_value=0
            ) as runas_mock,
        ):
            launched = self.service.relaunch_as_admin()

        self.assertTrue(launched)
        kwargs = runas_mock.call_args.kwargs
        self.assertEqual(Path(kwargs["executable"]).resolve(), fake_exe.resolve())
        self.assertEqual(kwargs["parameters"], "")
        self.assertEqual(Path(kwargs["working_directory"]).resolve(), self.temp_dir.resolve())

    def test_run_schtasks_elevated_uses_direct_subprocess_when_admin(self) -> None:
        completed = MagicMock(returncode=0, stdout=b"", stderr=b"")
        with (
            patch.object(self.service, "is_running_as_admin", return_value=True),
            patch("app.services.auto_start_service.subprocess.run", return_value=completed) as run_mock,
        ):
            self.service._run_schtasks_elevated(["/Delete", "/TN", "FastClipTest", "/F"])

        run_mock.assert_called_once()
        self.assertEqual(
            run_mock.call_args.args[0],
            ["schtasks.exe", "/Delete", "/TN", "FastClipTest", "/F"],
        )

    def _write_shortcut(
        self,
        target: str,
        arguments: str = "",
        working_directory: str = "",
        path: Path | None = None,
    ) -> None:
        shortcut_path = path or self.service._shortcut_path
        shortcut_path.parent.mkdir(parents=True, exist_ok=True)
        command = self.service._build_shortcut_command(
            shortcut_path=str(shortcut_path),
            target_path=target,
            arguments=arguments,
            working_directory=working_directory,
            icon_location=target,
        )
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-Command",
                command,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)


if __name__ == "__main__":
    unittest.main()
