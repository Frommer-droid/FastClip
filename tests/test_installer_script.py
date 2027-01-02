from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

_SETUP_PATH = Path(__file__).resolve().parent.parent / "00_CrRel_setup.pyw"
_SPEC = importlib.util.spec_from_file_location("fastclip_setup", _SETUP_PATH)
assert _SPEC is not None and _SPEC.loader is not None
setup = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(setup)


class InstallerScriptTests(unittest.TestCase):
    def test_iss_script_is_russian_only_and_keeps_upgrade_path(self) -> None:
        iss = setup.build_iss_script(
            version="9.9.9",
            exe_name="FastClip.exe",
            work_dir=Path(r"C:\Temp\stage"),
            output_dir=Path(r"C:\Temp\out"),
            setup_icon_file=Path(r"C:\Temp\stage\logo.ico"),
        )
        self.assertIn('Name: "russian"; MessagesFile: "compiler:Languages\\Russian.isl"', iss)
        self.assertIn("LanguageDetectionMethod=none", iss)
        self.assertIn("ShowLanguageDialog=no", iss)
        self.assertIn("DefaultDirName={code:GetDefaultInstallDir}", iss)
        self.assertIn("UsePreviousAppDir=no", iss)
        self.assertIn("PrivilegesRequired=admin", iss)
        self.assertEqual(
            iss.count("AppId={{0B60340C-C71C-4CC0-8F26-09AB478B47FA}"),
            1,
        )
        self.assertIn(
            "UninstallKey = 'Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\"
            "{0B60340C-C71C-4CC0-8F26-09AB478B47FA}_is1';",
            iss,
        )
        self.assertIn("if DirExists('C:\\') then", iss)
        self.assertIn("Result := 'C:\\Apps\\{#MyAppName}'", iss)
        self.assertIn("Result := 'D:\\Apps\\{#MyAppName}'", iss)
        self.assertIn(
            'Filename: "{app}\\{#MyAppExeName}"; Description: "Запустить {#MyAppName}"',
            iss,
        )
        self.assertIn("Flags: nowait postinstall skipifsilent", iss)
        self.assertNotIn("unchecked", iss)
        self.assertIn('Source: "C:\\Temp\\stage\\*"', iss)
        self.assertIn('OutputDir="C:\\Temp\\out"', iss)
        self.assertIn('SetupIconFile="C:\\Temp\\stage\\logo.ico"', iss)

    def test_iscc_discovery_uses_sibling_tools_without_personal_path(self) -> None:
        candidates = setup.iscc_candidate_paths()
        self.assertTrue(
            any(path.replace("\\", "/").endswith("tools/Inno Setup 6/ISCC.exe") for path in candidates)
        )
        source = _SETUP_PATH.read_text(encoding="utf-8")
        forbidden_paths = ("D:" + "\\dev\\", "D:/" + "dev/", "C:" + "\\Users\\")
        for forbidden in forbidden_paths:
            self.assertNotIn(forbidden, source)

    def test_runtime_files_are_excluded_from_installer_staging(self) -> None:
        noise = (
            "settings.json",
            "settings.json.backup",
            "clipboard_history.txt",
            "clipboard_history.txt.20261231-120000.deadbeef.bak",
            "FastClip.log",
            "FastClip.log.1",
            "old.bak",
            "temp.tmp",
        )
        release_files = ("VERSION", "LICENSE", "logo.ico", "RUNTIME_MANIFEST.json", "FastClip.exe")
        for name in noise:
            self.assertTrue(setup.should_remove_runtime_file(name), name)
        for name in release_files:
            self.assertFalse(setup.should_remove_runtime_file(name), name)

    def test_prepare_work_dir_removes_personal_runtime_data(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            source = base / "source"
            source.mkdir()
            (source / "_internal").mkdir()
            (source / "_internal" / "library.dll").write_bytes(b"binary")
            (source / "VERSION").write_text("0.16.5\n", encoding="utf-8")
            (source / "FastClip.exe").write_bytes(b"exe")
            (source / "settings.json").write_text("{}", encoding="utf-8")
            (source / "clipboard_history.txt").write_text("{}", encoding="utf-8")
            (source / "clipboard_history.txt.20261231-120000.deadbeef.bak").write_text(
                "{}", encoding="utf-8"
            )
            (source / "FastClip.log").write_text("log", encoding="utf-8")
            (source / "clipboard_images").mkdir()
            (source / "clipboard_images" / "item.png").write_bytes(b"png")

            work_dir = base / "work"
            setup.prepare_work_dir(source, work_dir)

            self.assertTrue((work_dir / "_internal" / "library.dll").is_file())
            self.assertTrue((work_dir / "VERSION").is_file())
            self.assertTrue((work_dir / "FastClip.exe").is_file())
            self.assertFalse((work_dir / "settings.json").exists())
            self.assertFalse((work_dir / "clipboard_history.txt").exists())
            self.assertFalse((work_dir / "FastClip.log").exists())
            self.assertFalse((work_dir / "clipboard_images").exists())
            self.assertFalse(any("bak" in item.name for item in work_dir.iterdir()))


if __name__ == "__main__":
    unittest.main()
