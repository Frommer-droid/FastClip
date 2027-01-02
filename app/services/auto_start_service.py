from __future__ import annotations

import ctypes
import json
import logging
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from ctypes import wintypes
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

logger = logging.getLogger(__name__)

SW_HIDE = 0
SW_SHOWNORMAL = 1
SEE_MASK_NOCLOSEPROCESS = 0x00000040
INFINITE = 0xFFFFFFFF
WAIT_OBJECT_0 = 0x00000000
ERROR_CANCELLED = 1223
ELEVATED_COMMAND_TIMEOUT_MS = 60_000


class ElevationCancelledError(RuntimeError):
    """Raised when the user cancels a Windows UAC elevation prompt."""


class _SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


class AutoStartService:
    def __init__(self, app_name: str = "FastClip") -> None:
        appdata = os.getenv("APPDATA", "")
        if not appdata:
            appdata = str(Path.home() / "AppData" / "Roaming")
        self._app_name = app_name
        self._task_name = app_name
        default_startup_dir = (
            Path(appdata)
            / "Microsoft"
            / "Windows"
            / "Start Menu"
            / "Programs"
            / "Startup"
        )
        self._startup_dir = self._resolve_startup_dir() or default_startup_dir
        self._legacy_startup_dir = default_startup_dir
        self._shortcut_path = self._startup_dir / f"{self._app_name}.lnk"
        self._legacy_shortcut_path = (
            self._legacy_startup_dir / f"{self._app_name}.lnk"
        )

    @staticmethod
    def is_running_as_admin() -> bool:
        if sys.platform != "win32":
            return False
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False

    def relaunch_as_admin(self) -> bool:
        if sys.platform != "win32":
            raise RuntimeError("Повышение прав поддерживается только на Windows.")
        target_path, arguments, working_directory, _ = self._resolve_shortcut_fields()
        self._shell_execute_runas(
            executable=target_path,
            parameters=arguments,
            working_directory=working_directory,
            show_cmd=SW_SHOWNORMAL,
            wait=False,
        )
        logger.info(
            "relaunch_as_admin started target=%s arguments=%s",
            target_path,
            arguments,
        )
        return True

    def is_enabled(self) -> bool:
        return self.is_elevated_enabled() or self.is_shortcut_enabled()

    def is_shortcut_enabled(self) -> bool:
        if not self._shortcut_path.exists():
            return False
        return self._is_shortcut_valid(self._read_shortcut())

    def is_elevated_enabled(self) -> bool:
        if sys.platform != "win32":
            return False
        return self._is_scheduled_task_valid(self._read_scheduled_task())

    def repair_if_stale(self) -> bool:
        task_fields = self._read_scheduled_task() if sys.platform == "win32" else None
        if task_fields is not None:
            if self._is_scheduled_task_valid(task_fields):
                if self._shortcut_path.exists() or self._legacy_shortcut_path.exists():
                    self._remove_shortcut()
                    logger.info(
                        "removed duplicate startup shortcut while elevated task is active task=%s",
                        self._task_name,
                    )
                    return True
                return False

            if self.is_running_as_admin():
                self._create_scheduled_task()
                self._remove_shortcut()
                logger.info("autostart elevated task repaired task=%s", self._task_name)
                return True

            logger.warning(
                "autostart elevated task is stale but current process is not elevated; skipping background repair task=%s",
                self._task_name,
            )
            return False

        if not self._shortcut_path.exists():
            if self._has_legacy_shortcut():
                self._create_shortcut()
                self._legacy_shortcut_path.unlink(missing_ok=True)
                logger.info(
                    "autostart shortcut migrated from %s to %s",
                    self._legacy_shortcut_path,
                    self._shortcut_path,
                )
                return True
            return False
        if self.is_shortcut_enabled():
            return False
        self._create_shortcut()
        logger.info("autostart shortcut repaired path=%s", self._shortcut_path)
        return True

    def set_enabled(self, enabled: bool, *, elevated: bool | None = None) -> None:
        if sys.platform != "win32":
            raise RuntimeError("Автозапуск поддерживается только на Windows.")
        if not enabled:
            if self._read_scheduled_task() is not None:
                self._remove_scheduled_task()
            self._remove_shortcut()
            return

        use_elevated = (
            self.is_elevated_enabled() if elevated is None else bool(elevated)
        )
        if use_elevated:
            self._create_scheduled_task()
            self._remove_shortcut()
            return

        if self._read_scheduled_task() is not None:
            self._remove_scheduled_task()
        self._create_shortcut()

    def set_elevated_enabled(self, enabled: bool) -> None:
        self.set_enabled(True, elevated=bool(enabled))

    def _create_scheduled_task(self) -> None:
        target_path, arguments, working_directory, _ = self._resolve_shortcut_fields()
        user_id = self._current_windows_user()
        xml_content = self._build_scheduled_task_xml(
            user_id=user_id,
            target_path=target_path,
            arguments=arguments,
            working_directory=working_directory,
        )

        xml_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                prefix=f"{self._task_name}_task_",
                suffix=".xml",
                delete=False,
            ) as handle:
                handle.write(xml_content.encode("utf-16"))
                xml_path = Path(handle.name)

            self._run_schtasks_elevated(
                ["/Create", "/TN", self._task_name, "/XML", str(xml_path), "/F"]
            )
        finally:
            if xml_path is not None:
                xml_path.unlink(missing_ok=True)

        task_fields = self._read_scheduled_task()
        if not self._is_scheduled_task_valid(task_fields):
            raise RuntimeError(
                "Задача автозапуска в Планировщике задач Windows не создана."
            )

    def _remove_scheduled_task(self) -> None:
        if self._read_scheduled_task() is None:
            return
        self._run_schtasks_elevated(["/Delete", "/TN", self._task_name, "/F"])
        if self._read_scheduled_task() is not None:
            raise RuntimeError(
                "Не удалось удалить задачу автозапуска из Планировщика задач Windows."
            )

    def _read_scheduled_task(self) -> dict[str, str] | None:
        if sys.platform != "win32":
            return None
        result = subprocess.run(
            ["schtasks.exe", "/Query", "/TN", self._task_name, "/XML"],
            capture_output=True,
            check=False,
            startupinfo=self._hidden_startup_info(),
            creationflags=self._no_window_creation_flags(),
        )
        if result.returncode != 0 or not result.stdout:
            return None
        xml_text = self._decode_schtasks_output(result.stdout)
        return self._parse_scheduled_task_xml(xml_text)

    @staticmethod
    def _decode_schtasks_output(raw_bytes: bytes) -> str:
        if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
            return raw_bytes.decode("utf-16", errors="replace")
        try:
            return raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            return raw_bytes.decode("oem", errors="replace")

    @classmethod
    def _parse_scheduled_task_xml(cls, xml_text: str) -> dict[str, str] | None:
        cleaned = xml_text.lstrip("\ufeff").strip()
        if not cleaned:
            return None
        try:
            root = ET.fromstring(cleaned)
        except ET.ParseError:
            return None

        enabled_text = cls._find_xml_text(root, ("Settings", "Enabled"))
        run_level = cls._find_xml_text(root, ("Principals", "Principal", "RunLevel"))
        execute = cls._find_xml_text(root, ("Actions", "Exec", "Command"))
        arguments = cls._find_xml_text(root, ("Actions", "Exec", "Arguments"))
        working_directory = cls._find_xml_text(
            root, ("Actions", "Exec", "WorkingDirectory")
        )
        return {
            "Enabled": (enabled_text or "true").strip(),
            "RunLevel": (run_level or "").strip(),
            "Execute": (execute or "").strip(),
            "Arguments": (arguments or "").strip(),
            "WorkingDirectory": (working_directory or "").strip(),
        }

    @staticmethod
    def _find_xml_text(root: ET.Element, tag_path: tuple[str, ...]) -> str:
        current: ET.Element | None = root
        for wanted in tag_path:
            if current is None:
                return ""
            next_element: ET.Element | None = None
            for child in current:
                local_name = child.tag.rsplit("}", 1)[-1]
                if local_name == wanted:
                    next_element = child
                    break
            current = next_element
        if current is None or current.text is None:
            return ""
        return current.text

    def _is_scheduled_task_valid(self, fields: dict[str, str] | None) -> bool:
        if not fields:
            return False
        if fields.get("Enabled", "true").casefold() == "false":
            return False
        if fields.get("RunLevel", "").casefold() not in {"highestavailable", "highest"}:
            return False
        return self._is_target_valid(
            target_path=fields.get("Execute", ""),
            arguments=fields.get("Arguments", ""),
            working_directory=fields.get("WorkingDirectory", ""),
        )

    def _build_scheduled_task_xml(
        self,
        *,
        user_id: str,
        target_path: str,
        arguments: str,
        working_directory: str,
    ) -> str:
        escaped_user = xml_escape(user_id)
        escaped_target = xml_escape(target_path)
        escaped_args = xml_escape(arguments)
        escaped_work_dir = xml_escape(working_directory)

        arguments_tag = (
            f"\n      <Arguments>{escaped_args}</Arguments>" if arguments else ""
        )
        working_dir_tag = (
            f"\n      <WorkingDirectory>{escaped_work_dir}</WorkingDirectory>"
            if working_directory
            else ""
        )
        user_trigger_tag = (
            f"\n      <UserId>{escaped_user}</UserId>" if user_id else ""
        )
        user_principal_tag = (
            f"\n      <UserId>{escaped_user}</UserId>" if user_id else ""
        )

        return (
            '<?xml version="1.0" encoding="UTF-16"?>\n'
            '<Task version="1.3" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
            "  <RegistrationInfo>\n"
            f"    <Description>{xml_escape(self._app_name)} elevated autostart</Description>\n"
            "  </RegistrationInfo>\n"
            "  <Triggers>\n"
            "    <LogonTrigger>\n"
            "      <Enabled>true</Enabled>"
            f"{user_trigger_tag}\n"
            "    </LogonTrigger>\n"
            "  </Triggers>\n"
            "  <Principals>\n"
            '    <Principal id="Author">'
            f"{user_principal_tag}\n"
            "      <LogonType>InteractiveToken</LogonType>\n"
            "      <RunLevel>HighestAvailable</RunLevel>\n"
            "    </Principal>\n"
            "  </Principals>\n"
            "  <Settings>\n"
            "    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n"
            "    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n"
            "    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n"
            "    <AllowHardTerminate>true</AllowHardTerminate>\n"
            "    <StartWhenAvailable>false</StartWhenAvailable>\n"
            "    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\n"
            "    <IdleSettings>\n"
            "      <StopOnIdleEnd>false</StopOnIdleEnd>\n"
            "      <RestartOnIdle>false</RestartOnIdle>\n"
            "    </IdleSettings>\n"
            "    <AllowStartOnDemand>true</AllowStartOnDemand>\n"
            "    <Enabled>true</Enabled>\n"
            "    <Hidden>false</Hidden>\n"
            "    <RunOnlyIfIdle>false</RunOnlyIfIdle>\n"
            "    <WakeToRun>false</WakeToRun>\n"
            "    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>\n"
            "    <Priority>7</Priority>\n"
            "  </Settings>\n"
            '  <Actions Context="Author">\n'
            "    <Exec>\n"
            f"      <Command>{escaped_target}</Command>"
            f"{arguments_tag}"
            f"{working_dir_tag}\n"
            "    </Exec>\n"
            "  </Actions>\n"
            "</Task>\n"
        )

    def _run_schtasks_elevated(self, args: list[str]) -> None:
        if self.is_running_as_admin():
            result = subprocess.run(
                ["schtasks.exe", *args],
                capture_output=True,
                check=False,
                startupinfo=self._hidden_startup_info(),
                creationflags=self._no_window_creation_flags(),
            )
            if result.returncode == 0:
                return
            stderr = self._decode_schtasks_output(result.stderr or b"").strip()
            stdout = self._decode_schtasks_output(result.stdout or b"").strip()
            details = stderr or stdout or f"Код ошибки schtasks: {result.returncode}"
            raise RuntimeError(details)

        parameters = subprocess.list2cmdline(args)
        exit_code = self._shell_execute_runas(
            executable="schtasks.exe",
            parameters=parameters,
            working_directory="",
            show_cmd=SW_HIDE,
            wait=True,
        )
        if exit_code != 0:
            raise RuntimeError(
                f"Не удалось обновить задачу в Планировщике задач Windows (код {exit_code})."
            )

    @staticmethod
    def _shell_execute_runas(
        *,
        executable: str,
        parameters: str,
        working_directory: str,
        show_cmd: int,
        wait: bool,
    ) -> int:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        shell_execute_ex = shell32.ShellExecuteExW
        shell_execute_ex.argtypes = (ctypes.POINTER(_SHELLEXECUTEINFOW),)
        shell_execute_ex.restype = wintypes.BOOL

        wait_for_single_object = kernel32.WaitForSingleObject
        wait_for_single_object.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        wait_for_single_object.restype = wintypes.DWORD

        get_exit_code_process = kernel32.GetExitCodeProcess
        get_exit_code_process.argtypes = (
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.DWORD),
        )
        get_exit_code_process.restype = wintypes.BOOL

        close_handle = kernel32.CloseHandle
        close_handle.argtypes = (wintypes.HANDLE,)
        close_handle.restype = wintypes.BOOL

        sei = _SHELLEXECUTEINFOW()
        sei.cbSize = ctypes.sizeof(_SHELLEXECUTEINFOW)
        sei.fMask = SEE_MASK_NOCLOSEPROCESS
        sei.hwnd = None
        sei.lpVerb = "runas"
        sei.lpFile = executable
        sei.lpParameters = parameters or None
        sei.lpDirectory = working_directory or None
        sei.nShow = show_cmd

        if not shell_execute_ex(ctypes.byref(sei)):
            error = ctypes.get_last_error()
            if error == ERROR_CANCELLED:
                raise ElevationCancelledError(
                    "Запрос прав администратора отменён пользователем."
                )
            raise RuntimeError(
                f"Не удалось выполнить действие с правами администратора (код {error})."
            )

        handle = sei.hProcess
        if not handle:
            return 0

        try:
            if not wait:
                return 0
            wait_result = wait_for_single_object(handle, ELEVATED_COMMAND_TIMEOUT_MS)
            if wait_result != WAIT_OBJECT_0:
                raise RuntimeError(
                    "Истекло время ожидания операции Планировщика задач Windows."
                )
            exit_code = wintypes.DWORD(0)
            if not get_exit_code_process(handle, ctypes.byref(exit_code)):
                raise RuntimeError("Не удалось получить код завершения операции.")
            return int(exit_code.value)
        finally:
            close_handle(handle)

    @staticmethod
    def _current_windows_user() -> str:
        username = os.getenv("USERNAME", "").strip()
        domain = os.getenv("USERDOMAIN", "").strip()
        if domain and username:
            return f"{domain}\\{username}"
        return username

    def _create_shortcut(self) -> None:
        self._startup_dir.mkdir(parents=True, exist_ok=True)
        target_path, arguments, working_directory, icon_location = (
            self._resolve_shortcut_fields()
        )

        command = self._build_shortcut_command(
            shortcut_path=str(self._shortcut_path),
            target_path=target_path,
            arguments=arguments,
            working_directory=working_directory,
            icon_location=icon_location,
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
            startupinfo=self._hidden_startup_info(),
            creationflags=self._no_window_creation_flags(),
        )
        if result.returncode == 0:
            if not self._shortcut_path.exists():
                raise RuntimeError("Ярлык автозапуска не создан.")
            return

        details = (result.stderr or result.stdout or "Неизвестная ошибка").strip()
        raise RuntimeError(details)

    def _read_shortcut(self) -> dict[str, str]:
        command = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "$shell = New-Object -ComObject WScript.Shell; "
            f"$shortcut = $shell.CreateShortcut({self._quote_ps(str(self._shortcut_path))}); "
            "[pscustomobject]@{"
            "TargetPath=$shortcut.TargetPath;"
            "Arguments=$shortcut.Arguments;"
            "WorkingDirectory=$shortcut.WorkingDirectory"
            "} | ConvertTo-Json -Compress"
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
            encoding="utf-8",
            errors="replace",
            check=False,
            startupinfo=self._hidden_startup_info(),
            creationflags=self._no_window_creation_flags(),
        )
        if result.returncode != 0:
            details = (result.stderr or result.stdout or "Неизвестная ошибка").strip()
            raise RuntimeError(details)
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise RuntimeError("Не удалось прочитать ярлык автозапуска.") from error
        if not isinstance(payload, dict):
            raise RuntimeError("Не удалось прочитать ярлык автозапуска.")
        return {
            "TargetPath": str(payload.get("TargetPath") or ""),
            "Arguments": str(payload.get("Arguments") or ""),
            "WorkingDirectory": str(payload.get("WorkingDirectory") or ""),
        }

    def _is_shortcut_valid(self, fields: dict[str, str]) -> bool:
        return self._is_target_valid(
            target_path=fields.get("TargetPath", ""),
            arguments=fields.get("Arguments", ""),
            working_directory=fields.get("WorkingDirectory", ""),
        )

    def _is_target_valid(
        self,
        *,
        target_path: str,
        arguments: str,
        working_directory: str,
    ) -> bool:
        prepared_target = target_path.strip().strip('"')
        if not prepared_target:
            return False
        target = Path(prepared_target).resolve()
        if not target.is_file():
            return False
        prepared_work_dir = working_directory.strip().strip('"')
        if prepared_work_dir and not Path(prepared_work_dir).is_dir():
            return False
        if target.name.casefold() == "fastclip.exe":
            return True
        if target.name.casefold() not in {"python.exe", "pythonw.exe"}:
            return False
        script = self._argument_script_path(arguments)
        return (
            script is not None
            and script.name.casefold() == "fastclip.pyw"
            and script.is_file()
        )

    @staticmethod
    def _argument_script_path(arguments: str) -> Path | None:
        text = arguments.strip()
        if not text:
            return None
        if text.startswith('"'):
            end = text.find('"', 1)
            if end == -1:
                return None
            return Path(text[1:end])
        first = text.split(maxsplit=1)[0]
        return Path(first) if first else None

    def _remove_shortcut(self) -> None:
        for path in {self._shortcut_path, self._legacy_shortcut_path}:
            if path.exists():
                path.unlink()

    def _has_legacy_shortcut(self) -> bool:
        if self._legacy_shortcut_path == self._shortcut_path:
            return False
        return self._legacy_shortcut_path.exists()

    @staticmethod
    def _resolve_startup_dir() -> Path | None:
        if sys.platform != "win32":
            return None
        try:
            import winreg
        except ImportError:
            return None
        locations = (
            (
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ),
            (
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
            ),
        )
        for hive, key_path in locations:
            try:
                with winreg.OpenKey(hive, key_path) as key:
                    value, _ = winreg.QueryValueEx(key, "Startup")
            except OSError:
                continue
            expanded = os.path.expandvars(str(value)).strip()
            if expanded and "%" not in expanded:
                return Path(expanded)
        return None

    def _resolve_shortcut_fields(self) -> tuple[str, str, str, str]:
        icon_location = self._resolve_icon_location()
        if getattr(sys, "frozen", False):
            executable = Path(sys.executable).resolve()
            return (
                str(executable),
                "",
                str(executable.parent),
                icon_location,
            )

        project_root = Path(__file__).resolve().parents[2]
        entry_script = project_root / "fastclip.pyw"
        python_executable = self._resolve_dev_python_executable()
        return (
            str(python_executable),
            f'"{entry_script}"',
            str(project_root),
            icon_location,
        )

    def _resolve_icon_location(self) -> str:
        if getattr(sys, "frozen", False):
            root_dir = Path(sys.executable).resolve().parent
        else:
            root_dir = Path(__file__).resolve().parents[2]
        icon_path = root_dir / "logo.ico"
        if icon_path.exists():
            return str(icon_path)
        return str(Path(sys.executable).resolve())

    def _build_shortcut_command(
        self,
        shortcut_path: str,
        target_path: str,
        arguments: str,
        working_directory: str,
        icon_location: str,
    ) -> str:
        quoted_shortcut = self._quote_ps(shortcut_path)
        quoted_target = self._quote_ps(target_path)
        quoted_arguments = self._quote_ps(arguments)
        quoted_working_dir = self._quote_ps(working_directory)
        quoted_icon = self._quote_ps(icon_location)

        return (
            "$shell = New-Object -ComObject WScript.Shell; "
            f"$shortcut = $shell.CreateShortcut({quoted_shortcut}); "
            f"$shortcut.TargetPath = {quoted_target}; "
            f"$shortcut.Arguments = {quoted_arguments}; "
            f"$shortcut.WorkingDirectory = {quoted_working_dir}; "
            f"$shortcut.IconLocation = {quoted_icon}; "
            "$shortcut.Save();"
        )

    @staticmethod
    def _quote_ps(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"

    @staticmethod
    def _hidden_startup_info() -> subprocess.STARTUPINFO | None:
        if sys.platform != "win32":
            return None
        startup_info = subprocess.STARTUPINFO()
        startup_info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup_info.wShowWindow = 0
        return startup_info

    @staticmethod
    def _no_window_creation_flags() -> int:
        if sys.platform != "win32":
            return 0
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))

    @staticmethod
    def _resolve_dev_python_executable() -> Path:
        python_executable = Path(sys.executable).resolve()
        if sys.platform != "win32":
            return python_executable
        if python_executable.name.lower() != "python.exe":
            return python_executable

        pythonw_executable = python_executable.with_name("pythonw.exe")
        if pythonw_executable.exists():
            return pythonw_executable
        return python_executable
