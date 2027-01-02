# Build — FastClip

## Требования

- Windows 10/11 x64
- Python 3.12+
- Git
- Inno Setup 6 (если нужен installer)

## Окружение

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

`requirements-dev.txt` включает runtime-зависимости, PyInstaller, pytest и ruff.

## Сборка

```powershell
.\.venv\Scripts\python.exe -m PyInstaller .\Build_Tools\FastClip.spec --noconfirm --distpath .\Build_Tools\dist --workpath .\Build_Tools\build
.\.venv\Scripts\python.exe .\Build_Tools\post_build.py
```

Результат:

```text
FastClip\FastClip.exe
FastClip\VERSION
```

## Проверка

```powershell
Get-Content .\FastClip\VERSION
Test-Path .\FastClip\FastClip.exe
```

## Installer

```powershell
.\.venv\Scripts\python.exe .\00_CrRel_setup.pyw
```

`post_build.py` и installer не должны включать `settings.json`, историю буфера,
изображения и логи.

## Известные ограничения

- История буфера и изображения — пользовательские данные, не входят в installer.
- Для recovery-сборки licensing/prebuild флаги SpecCompiler не применяются;
  если они нужны для релиза, использовать `Build_Tools\SpecCompiler.pyw`.
