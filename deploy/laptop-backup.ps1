# Notice board: copy the board's full backup to this laptop once a day, whenever the laptop is on
# and can reach the board. Made by Settings > Backup > "Set up laptop backup" (which fills in the
# three values below), so download it from there rather than using this template.
#
# Install: right-click this file > Run with PowerShell. It asks where to keep the copies (a folder
# inside Google Drive for desktop also puts them in the cloud), adds a Windows scheduled task, and
# makes the first copy. Remove: Task Scheduler > "Notice board backup" > Delete.
# Each copy is a complete board (content, accounts, app); deploy/recover.sh can rebuild from it.
param([switch]$Run, [string]$Folder = "", [int]$Keep = 5)

$Board = '__BOARD__'   # e.g. https://192.168.1.50:8443
$Key = '__KEY__'       # secret: lets this laptop download backups
$Pin = '__PIN__'       # SHA-256 of the board's HTTPS certificate (empty for plain HTTP)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # the progress bar makes large downloads many times slower
$TaskName = 'Notice board backup'

function Write-Log($Dir, $Text) {
    $log = Join-Path $Dir 'backup-log.txt'
    $line = (Get-Date -Format 'yyyy-MM-dd HH:mm') + '  ' + $Text
    $old = @()
    if (Test-Path $log) { $old = @(Get-Content $log -Tail 199) }
    Set-Content -Path $log -Value ($old + $line) -Encoding UTF8
    Write-Host $line
}

function Get-Backup($Dir, $Count) {
    $name = 'notice-board-backup-' + (Get-Date -Format 'yyyy-MM-dd') + '.zip'
    if (Test-Path (Join-Path $Dir $name)) { return }   # one copy a day
    if ($Board.StartsWith('https:')) {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        # The board's certificate is self-signed: trust exactly that certificate and nothing else.
        # In C#, because .NET calls this on a thread where a PowerShell script block cannot run.
        Add-Type -TypeDefinition @'
using System.Net;
using System.Net.Security;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
public static class NoticeBoardPin {
    public static string Pin = "";
    public static bool Bad = false;
    static bool Check(object s, X509Certificate cert, X509Chain chain, SslPolicyErrors errors) {
        using (SHA256 sha = SHA256.Create()) {
            if (System.BitConverter.ToString(sha.ComputeHash(cert.GetRawCertData())).Replace("-", "") == Pin) return true;
        }
        Bad = true;
        return false;
    }
    public static void Use(string pin) {
        Pin = pin;
        ServicePointManager.ServerCertificateValidationCallback = Check;
    }
}
'@
        [NoticeBoardPin]::Use($Pin)
    }
    $tmp = Join-Path $Dir ('.nb-tmp-' + [guid]::NewGuid().ToString('N') + '.zip')
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "$Board/api/backup" -Headers @{ Authorization = "Bearer $Key" } `
            -OutFile $tmp -TimeoutSec 600
        # No Content-Length on this download: a complete zip is the check that nothing was cut off.
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $zip = [IO.Compression.ZipFile]::OpenRead($tmp)
        try { $ok = @($zip.Entries | Where-Object { $_.FullName -eq 'app.db' }).Count -eq 1 }
        finally { $zip.Dispose() }
        if (-not $ok) { throw 'the download is not a notice board backup' }
        Move-Item $tmp (Join-Path $Dir $name)
        # Remove old copies only now that the new one is known to be good.
        Get-ChildItem $Dir -Filter 'notice-board-backup-*.zip' | Sort-Object Name -Descending |
            Select-Object -Skip $Count | Remove-Item
        $mb = [math]::Round((Get-Item (Join-Path $Dir $name)).Length / 1MB)
        Write-Log $Dir "OK  $name ($mb MB)"
    } catch {
        $e = $_.Exception
        $code = 0
        if ($e -is [Net.WebException] -and $e.Response) { $code = [int]$e.Response.StatusCode }
        if ($Board.StartsWith('https:') -and [NoticeBoardPin]::Bad) {
            $why = 'the board''s certificate changed (rebuilt board, or another device at its address). If the board was rebuilt, download a new laptop script from Settings > Backup.'
        } elseif ($code -eq 401) {
            $why = 'the backup key was changed or turned off. Download a new laptop script from Settings > Backup.'
        } elseif ($code -eq 403) {
            $why = 'the board refused this laptop (not in --admin-allow, or the board now needs its https address). Download a new laptop script from Settings > Backup.'
        } elseif ($e -is [Net.WebException] -and -not $e.Response) {
            $why = "board not reachable at $Board (laptop not on the campus network?): " + $e.Message
        } else {
            $why = $e.Message
        }
        Write-Log $Dir "FAILED  $why"
    } finally {
        Remove-Item $tmp -ErrorAction SilentlyContinue
    }
}

if ($Run) {
    if (-not (Test-Path $Folder)) { exit 1 }   # e.g. Google Drive not started yet: try again next time
    Get-Backup $Folder $Keep
    exit 0
}

# ---------- install ----------
Write-Host "Notice board laptop backup for $Board"
$default = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'Notice board backups'
$dir = Read-Host "Folder for the copies [$default]"
if (-not $dir) { $dir = $default }
$dir = $dir.Trim().Trim('"').TrimEnd('\')   # a trailing \ would break the quoting in the task below
if ($dir.EndsWith(':')) { $dir += '\.' }
$n = Read-Host 'How many daily copies to keep [5]'
if (-not $n) { $n = 5 }
New-Item -ItemType Directory -Force -Path $dir | Out-Null

$home2 = Join-Path $env:LOCALAPPDATA 'NoticeBoardBackup'
New-Item -ItemType Directory -Force -Path $home2 | Out-Null
$script = Join-Path $home2 'laptop-backup.ps1'
Copy-Item -LiteralPath $PSCommandPath -Destination $script -Force
Unblock-File $script

$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument (
    "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -Run -Folder `"$dir`" -Keep $n")
# At logon and every 2 hours; only the first successful run of each day downloads anything.
$triggers = @((New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME),
              (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Hours 2)))
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 3)
# Runs as the logged-in user, so a Google Drive folder (only there while you are logged in) works.
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings `
    -Principal $principal -Force | Out-Null

Write-Host "Scheduled task '$TaskName' added. Making the first copy now..."
Get-Backup $dir ([int]$n)
Write-Host "Copies and backup-log.txt are in: $dir"
Write-Host 'You can delete this downloaded file now (an installed copy is kept).'
Read-Host 'Press Enter to close'
