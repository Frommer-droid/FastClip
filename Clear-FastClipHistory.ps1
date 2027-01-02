#requires -Version 5.1
<#
.SYNOPSIS
Clears all cells in FastClip's Buffer and Photo tabs, preserving user tabs.
.DESCRIPTION
Gracefully exits the selected running FastClip, backs up clipboard_history.txt,
clears only the two system tabs, and restarts the same application. settings.json
and image files are never modified by this script. FastClip prunes unused images
on its next start, retaining images referenced by user tabs.
.EXAMPLE
.\Clear-FastClipHistory.ps1 -AppDirectory '.\FastClip'
.EXAMPLE
.\Clear-FastClipHistory.ps1 -AppDirectory '.\FastClip' -WhatIf
#>
[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string] $AppDirectory,
    [string] $PythonExecutable,
    [ValidateRange(1, 60)]
    [int] $TimeoutSeconds = 15
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Get-FastClipProcesses {
    $candidates = @(Get-CimInstance Win32_Process -Filter "Name = 'FastClip.exe' OR Name = 'pythonw.exe' OR Name = 'python.exe'" |
        Where-Object {
            if ($_.Name -ieq 'FastClip.exe') {
                if (-not $_.ExecutablePath) {
                    throw 'Cannot read FastClip process path. Run PowerShell as administrator.'
                }
                return $_.ExecutablePath -ieq $script:exePath
            }
            return $_.CommandLine -and (
                $_.CommandLine.IndexOf($script:entryPath, [StringComparison]::OrdinalIgnoreCase) -ge 0 -or
                ($_.ExecutablePath -ieq $script:runtimePath -and
                    $_.CommandLine -match '(?i)(?:^|\s)"?(?:\.[\\/])?fastclip\.pyw"?(?:\s|$)')
            )
        })
    # Windows venv pythonw is a redirector: both it and its child carry the
    # same command line. Only the leaf process owns the Qt event loop.
    $parentIds = @($candidates | ForEach-Object { $_.ParentProcessId })
    @($candidates | Where-Object { $_.ProcessId -notin $parentIds })
}

function Read-ClearedHistory {
    $content = [IO.File]::ReadAllText($script:historyPath)
    if ([string]::IsNullOrWhiteSpace($content)) { return $null }
    try { $state = ConvertFrom-Json -InputObject $content }
    catch { throw 'History is not valid JSON; no data was changed. This script requires structured FastClip history.' }
    if ($state -isnot [pscustomobject] -or
        -not $state.PSObject.Properties['tabs'] -or $state.tabs -isnot [array]) {
        throw 'Unsupported history structure; no data was changed.'
    }
    $changed = $false
    # Character codes keep this script compatible with Windows PowerShell 5.1
    # even if an editor saves the .ps1 as UTF-8 without a BOM.
    $bufferName = -join ([char[]](0x411, 0x443, 0x444, 0x435, 0x440))
    $photoName = -join ([char[]](0x424, 0x43E, 0x442, 0x43E))
    foreach ($tab in $state.tabs) {
        if ($tab -isnot [pscustomobject] -or -not $tab.PSObject.Properties['name'] -or
            $tab.name -isnot [string] -or -not $tab.PSObject.Properties['items'] -or
            $tab.items -isnot [array]) {
            throw 'Invalid tab structure; no data was changed.'
        }
        if ($tab.name.Trim() -ieq $bufferName -or $tab.name.Trim() -ieq $photoName) {
            if ($tab.items.Count -gt 0) { $changed = $true }
            $tab.items = @()
        }
    }
    if (-not $changed) { return $null }
    ConvertTo-Json -InputObject $state -Depth 100 -WarningAction Stop
}

function Remove-OldHistoryBackups {
    param(
        [Parameter(Mandatory)]
        [string] $Directory,
        [string] $KeepPath
    )

    $backups = @(
        Get-ChildItem -LiteralPath $Directory -File -Force -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -like 'clipboard_history.txt.*.bak' }
    )

    if ($backups.Count -le 1) { return }

    if (-not $KeepPath) {
        $KeepPath = (
            $backups |
                Sort-Object LastWriteTime -Descending |
                Select-Object -First 1
        ).FullName
    }

    foreach ($backup in $backups) {
        if ($backup.FullName -ne $KeepPath) {
            Remove-Item -LiteralPath $backup.FullName -Force -ErrorAction SilentlyContinue
        }
    }
}

if (-not $AppDirectory) {
    $running = @(Get-CimInstance Win32_Process -Filter "Name = 'FastClip.exe'")
    if ($running.Count -gt 1) { throw 'Multiple FastClip processes found. Specify -AppDirectory.' }
    if ($running.Count -eq 1) {
        if (-not $running[0].ExecutablePath) {
            throw 'Cannot read FastClip process path. Run PowerShell as administrator or specify -AppDirectory.'
        }
        $AppDirectory = Split-Path -Parent $running[0].ExecutablePath
    }
    else { $AppDirectory = $PSScriptRoot }
}
$root = (Resolve-Path -LiteralPath $AppDirectory).ProviderPath
if (-not (Test-Path -LiteralPath $root -PathType Container)) { throw 'AppDirectory must be a directory.' }
$script:exePath = Join-Path $root 'FastClip.exe'
$script:entryPath = Join-Path $root 'fastclip.pyw'
$script:historyPath = Join-Path $root 'clipboard_history.txt'
$script:runtimePath = Join-Path $root '.venv\Scripts\pythonw.exe'
if ($PythonExecutable) { $script:runtimePath = (Resolve-Path -LiteralPath $PythonExecutable).ProviderPath }
if (Test-Path -LiteralPath $script:exePath -PathType Leaf) {
    $launchPath = $script:exePath
    $launchArguments = @()
}
elseif ((Test-Path -LiteralPath $script:entryPath -PathType Leaf) -and
        (Test-Path -LiteralPath $script:runtimePath -PathType Leaf)) {
    $launchPath = $script:runtimePath
    $launchArguments = @('"' + $script:entryPath + '"')
}
else { throw 'FastClip.exe or fastclip.pyw with its Python environment was not found in AppDirectory.' }
if (-not (Test-Path -LiteralPath $script:historyPath -PathType Leaf)) {
    Write-Output 'No history file: nothing to clear.'
    return
}
# Validate before stopping a running app. Read it again after shutdown, because
# aboutToQuit saves the latest in-memory state, including any edited notes.
$null = Read-ClearedHistory
$processes = @(Get-FastClipProcesses)
if ($processes.Count -gt 1) { throw 'Multiple instances use this directory. Exit the extra instances first.' }
if (-not $PSCmdlet.ShouldProcess($root, 'Gracefully restart FastClip and clear Buffer/Photo (including pinned cells)')) { return }

if ($processes.Count -gt 0 -and -not ('FastClipHistory.Native' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
namespace FastClipHistory {
    public static class Native {
        private delegate bool EnumProc(IntPtr window, IntPtr parameter);
        [DllImport("user32.dll")] private static extern bool EnumWindows(EnumProc callback, IntPtr parameter);
        [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint process);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetClassName(IntPtr window, StringBuilder name, int size);
        [DllImport("user32.dll", SetLastError = true)] private static extern bool PostThreadMessage(uint thread, uint message, UIntPtr wparam, IntPtr lparam);
        public static void Quit(uint process) {
            var threads = new HashSet<uint>();
            EnumProc callback = delegate(IntPtr window, IntPtr parameter) {
                uint owner;
                uint thread = GetWindowThreadProcessId(window, out owner);
                if (owner == process) {
                    var name = new StringBuilder(256);
                    GetClassName(window, name, name.Capacity);
                    if (name.ToString().StartsWith("Qt", StringComparison.Ordinal)) threads.Add(thread);
                }
                return true;
            };
            EnumWindows(callback, IntPtr.Zero);
            if (threads.Count != 1) throw new InvalidOperationException("Cannot identify the FastClip GUI thread. No quit message sent.");
            foreach (uint thread in threads) {
                // Qt translates WM_QUIT into QCoreApplication.quit(), emitting
                // aboutToQuit so FastClip persists user tabs before exiting.
                if (!PostThreadMessage(thread, 0x0012, UIntPtr.Zero, IntPtr.Zero))
                    throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            }
        }
    }
}
'@
}

$stopped = $false
$tempPath = $null
try {
    if ($processes.Count -eq 1) {
        $process = Get-Process -Id $processes[0].ProcessId
        [FastClipHistory.Native]::Quit([uint32]$process.Id)
        if (-not $process.WaitForExit($TimeoutSeconds * 1000)) {
            throw 'FastClip did not exit in time. History was not changed; no forced termination was used.'
        }
        $stopped = $true
    }
    if (@(Get-FastClipProcesses).Count -gt 0) { throw 'FastClip is still running. History was not changed.' }
    $newHistory = Read-ClearedHistory
    if ($null -eq $newHistory) {
        Write-Output 'Buffer and Photo are already empty.'
        Remove-OldHistoryBackups -Directory $root
    }
    else {
        $suffix = [guid]::NewGuid().ToString('N')
        $backupPath = $script:historyPath + '.' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.' + $suffix + '.bak'
        $tempPath = Join-Path $root ('.fastclip-clear-' + $suffix + '.tmp')
        [IO.File]::WriteAllText($tempPath, $newHistory, (New-Object Text.UTF8Encoding($false)))
        # Atomic replacement also creates an exact copy of the original file.
        [IO.File]::Replace($tempPath, $script:historyPath, $backupPath)
        $tempPath = $null
        Remove-OldHistoryBackups -Directory $root -KeepPath $backupPath
        Write-Output ('Buffer and Photo cleared. Backup: ' + $backupPath)
    }
}
finally {
    if ($tempPath -and (Test-Path -LiteralPath $tempPath)) { Remove-Item -LiteralPath $tempPath -Force }
    if ($stopped) {
        $startOptions = @{ FilePath = $launchPath; WorkingDirectory = $root; WindowStyle = 'Hidden'; PassThru = $true }
        if ($launchArguments.Count -gt 0) { $startOptions.ArgumentList = $launchArguments }
        $restarted = Start-Process @startOptions
        if ($restarted.WaitForExit(2000)) { throw ('FastClip exited immediately after restart (code ' + $restarted.ExitCode + ').') }
        Write-Output 'FastClip restarted.'
    }
}
