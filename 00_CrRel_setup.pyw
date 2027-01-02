# -*- coding: utf-8 -*-
"""Create the FastClip Windows installer with Inno Setup."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path

APP_NAME = "FastClip"
APP_PUBLISHER = "Frommer"
APP_ID = "0B60340C-C71C-4CC0-8F26-09AB478B47FA"

KEEP_FOLDERS = ("_internal",)
REQUIRED_RELEASE_FILES = (
    "VERSION",
    "logo.ico",
    "LICENSE",
    "RUNTIME_MANIFEST.json",
)
RUNTIME_NOISE_FILES = (
    "settings.json",
    "clipboard_history.txt",
    "FastClip.log",
)
RUNTIME_NOISE_DIRS = (
    "clipboard_images",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
)


def resolve_desktop_dir() -> Path:
    try:
        import ctypes

        buffer = ctypes.create_unicode_buffer(260)
        result = ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buffer)
        if result == 0 and buffer.value:
            return Path(buffer.value)
    except Exception:
        pass
    return Path.home() / "Desktop"


INSTALLER_OUTPUT_DIR = resolve_desktop_dir()

def iscc_candidate_paths() -> tuple[str, ...]:
    project_root = Path(__file__).resolve().parent
    sibling_tools = project_root.parent / "tools" / "Inno Setup 6" / "ISCC.exe"
    return tuple(
        path
        for path in (
            os.environ.get("INNO_SETUP_ISCC", ""),
            str(sibling_tools),
            shutil.which("ISCC.exe") or "",
            r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
            r"C:\Program Files\Inno Setup 6\ISCC.exe",
            r"C:\Program Files (x86)\Inno Setup 5\ISCC.exe",
            r"C:\Program Files\Inno Setup 5\ISCC.exe",
        )
        if path
    )


def find_iscc_path() -> str:
    for path in iscc_candidate_paths():
        if path and os.path.exists(path):
            return path
    return ""


def remove_readonly(func, path, _exc_info) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception as exc:
        print(f"[ERROR] Failed to remove {path}: {exc}")


def should_remove_runtime_file(filename: str) -> bool:
    name_lower = filename.lower()
    return (
        name_lower in {item.lower() for item in RUNTIME_NOISE_FILES}
        or name_lower.startswith("settings.json.")
        or name_lower.startswith("clipboard_history.txt.")
        or name_lower.startswith("fastclip.log.")
        or name_lower.endswith(".log")
        or ".log." in name_lower
        or name_lower.endswith(".bak")
        or name_lower.endswith(".tmp")
    )


def get_missing_release_items(source_dir: Path, exe_name: str) -> list[str]:
    missing: list[str] = []
    for filename in (*REQUIRED_RELEASE_FILES, exe_name):
        if not (source_dir / filename).is_file():
            missing.append(filename)
    for folder in KEEP_FOLDERS:
        if not (source_dir / folder).is_dir():
            missing.append(folder + "/")
    return missing


def prepare_work_dir(source_dir: Path, work_dir: Path) -> None:
    if work_dir.exists():
        shutil.rmtree(work_dir, onerror=remove_readonly)
    shutil.copytree(source_dir, work_dir)

    keep_folders_lower = {folder.lower() for folder in KEEP_FOLDERS}
    runtime_noise_dirs_lower = {folder.lower() for folder in RUNTIME_NOISE_DIRS}
    for item in work_dir.iterdir():
        if item.is_dir():
            item_name = item.name.lower()
            if item_name not in keep_folders_lower or item_name in runtime_noise_dirs_lower:
                shutil.rmtree(item, onerror=remove_readonly)
                print(f"[OK] Removed non-release directory: {item.name}")
        elif item.is_file() and should_remove_runtime_file(item.name):
            item.unlink(missing_ok=True)
            print(f"[OK] Removed runtime file: {item.name}")

    leftover: list[str] = []
    for root, _dirs, files in os.walk(work_dir):
        for filename in files:
            if should_remove_runtime_file(filename):
                Path(root, filename).unlink(missing_ok=True)
                leftover.append(filename)

    remaining_noise = sorted(
        item.name
        for item in work_dir.iterdir()
        if item.is_file() and should_remove_runtime_file(item.name)
    )
    remaining_dirs = sorted(
        item.name
        for item in work_dir.iterdir()
        if item.is_dir() and item.name.lower() not in keep_folders_lower
    )
    if leftover or remaining_noise or remaining_dirs:
        problems = sorted(set(leftover + remaining_noise + remaining_dirs))
        raise RuntimeError(
            "Personal runtime data remains in installer staging: " + ", ".join(problems)
        )


def read_version(project_root: Path) -> str:
    version_path = project_root / "VERSION"
    if version_path.is_file():
        version = version_path.read_text(encoding="utf-8").strip()
        if version:
            return version
    return "0.0.0"


def _escape_iss_path(path: Path | str) -> str:
    return str(path).replace('"', '""')


def build_iss_script(
    *,
    version: str,
    exe_name: str,
    work_dir: Path,
    output_dir: Path,
    setup_icon_file: Path | None,
) -> str:
    setup_icon_line = f'SetupIconFile="{_escape_iss_path(setup_icon_file)}"' if setup_icon_file else ""
    template = r"""; Auto-generated Inno Setup script.

#define MyAppName "__APP_NAME__"
#define MyAppVersion "__VERSION__"
#define MyAppPublisher "__APP_PUBLISHER__"
#define MyAppExeName "__EXE_NAME__"

[Setup]
AppId={{__APP_ID__}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={code:GetDefaultInstallDir}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
UsePreviousAppDir=no
DisableDirPage=no
LanguageDetectionMethod=none
ShowLanguageDialog=no
OutputDir="__OUTPUT_DIR__"
OutputBaseFilename={#MyAppName}_v{#MyAppVersion}_Setup
__ICON_LINE__
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=__PRIVILEGES__
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
VersionInfoVersion={#MyAppVersion}.0
VersionInfoTextVersion={#MyAppVersion}
VersionInfoProductVersion={#MyAppVersion}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} Setup
VersionInfoProductName={#MyAppName}

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать значок на рабочем столе"; GroupDescription: "Дополнительные значки:"; Flags: checkedonce

[Files]
Source: "__WORK_DIR__\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\logo.ico"
Name: "{group}\Удалить {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\logo.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Запустить {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "taskkill"; Parameters: "/F /IM {#MyAppExeName}"; Flags: runhidden; RunOnceId: "KillApp"

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{__APP_ID__}_is1';

function GetDefaultInstallDir(Param: string): string;
var
  Directory: string;
begin
  if RegQueryStringValue(HKLM, UninstallKey, 'InstallLocation', Directory) and
    (Directory <> '') and DirExists(Directory) and
    FileExists(AddBackslash(Directory) + '{#MyAppExeName}') then
  begin
    Result := Directory;
    Exit;
  end;
  if RegQueryStringValue(HKCU, UninstallKey, 'InstallLocation', Directory) and
    (Directory <> '') and DirExists(Directory) and
    FileExists(AddBackslash(Directory) + '{#MyAppExeName}') then
  begin
    Result := Directory;
    Exit;
  end;
  if DirExists('C:\') then
    Result := 'C:\Apps\{#MyAppName}'
  else
    Result := 'D:\Apps\{#MyAppName}';
end;
"""
    return (
        template.replace("__APP_NAME__", APP_NAME)
        .replace("__VERSION__", version)
        .replace("__APP_PUBLISHER__", APP_PUBLISHER)
        .replace("__APP_ID__", APP_ID)
        .replace("__EXE_NAME__", exe_name)
        .replace("__OUTPUT_DIR__", _escape_iss_path(output_dir))
        .replace("__ICON_LINE__", setup_icon_line)
        .replace("__PRIVILEGES__", "admin")
        .replace("__WORK_DIR__", _escape_iss_path(work_dir))
    )


def main() -> int:
    project_root = Path(__file__).resolve().parent
    source_dir = project_root / APP_NAME
    work_dir = Path(tempfile.mkdtemp(prefix=f"{APP_NAME}_installer_"))
    exe_name = f"{APP_NAME}.exe"
    iscc_path = find_iscc_path()

    if not iscc_path:
        print("[ERROR] ISCC.exe not found. Install Inno Setup or set INNO_SETUP_ISCC.")
        shutil.rmtree(work_dir, ignore_errors=True)
        return 1
    if not source_dir.is_dir():
        print(f"[ERROR] Release directory not found: {source_dir}")
        shutil.rmtree(work_dir, ignore_errors=True)
        return 1

    missing = get_missing_release_items(source_dir, exe_name)
    if missing:
        print("[ERROR] Release directory is incomplete:")
        for item in missing:
            print(f"- {item}")
        shutil.rmtree(work_dir, ignore_errors=True)
        return 1

    version = read_version(project_root)
    setup_icon_file = None
    iss_path = Path(tempfile.gettempdir()) / f"{APP_NAME}_installer_temp.iss"
    try:
        prepare_work_dir(source_dir, work_dir)
        icon_candidate = work_dir / "logo.ico"
        if icon_candidate.is_file():
            setup_icon_file = icon_candidate
        iss_content = build_iss_script(
            version=version,
            exe_name=exe_name,
            work_dir=work_dir,
            output_dir=INSTALLER_OUTPUT_DIR,
            setup_icon_file=setup_icon_file,
        )
        iss_path.write_text(iss_content, encoding="utf-8-sig")
        subprocess.run([iscc_path, str(iss_path)], check=True)
    except Exception as exc:
        print(f"[ERROR] Inno Setup failed: {exc}")
        return 1
    finally:
        iss_path.unlink(missing_ok=True)
        if work_dir.exists():
            shutil.rmtree(work_dir, onerror=remove_readonly)

    installer_path = INSTALLER_OUTPUT_DIR / f"{APP_NAME}_v{version}_Setup.exe"
    if not installer_path.is_file():
        print(f"[ERROR] Installer was not created: {installer_path}")
        return 1
    print(f"[OK] Installer ready: {installer_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
