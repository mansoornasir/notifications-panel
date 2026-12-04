# Notice board: copy the board's full backup to this laptop once a day, whenever the laptop is on
# and can reach the board. Also warns on this laptop when the board stops answering (and when it is back). Made by Settings > Backup > "Set up laptop backup" (which fills in the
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
$StateFile = Join-Path $PSScriptRoot 'board-watch.txt'   # installed copy: next to the script, in AppData

function Write-Log($Dir, $Text) {
    $log = Join-Path $Dir 'backup-log.txt'
    $line = (Get-Date -Format 'yyyy-MM-dd HH:mm') + '  ' + $Text
    $old = @()
    if (Test-Path $log) { $old = @(Get-Content $log -Tail 199) }
    Set-Content -Path $log -Value ($old + $line) -Encoding UTF8
    Write-Host $line
}

function Use-Pin {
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
}

# The network this laptop is on: default gateway and its hardware address, so a home router that
# happens to use the campus router's address doesn't count as campus.
function Get-Network {
    try {
        $gw = (Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction Stop | Sort-Object RouteMetric |
            Select-Object -First 1).NextHop
        $mac = (Get-NetNeighbor -IPAddress $gw -ErrorAction SilentlyContinue | Select-Object -First 1).LinkLayerAddress
        return "$gw $mac"
    } catch { return '' }
}

function Show-Alert($Text) {
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $n = New-Object System.Windows.Forms.NotifyIcon
    $n.Icon = [System.Drawing.SystemIcons]::Warning
    $n.Visible = $true
    $n.ShowBalloonTip(30000, 'Notice board', $Text, 'Warning')   # a notification, not a window to click away
    Start-Sleep -Seconds 10   # Windows shows the notification only while its icon exists
    $n.Dispose()
}

# Every run: says once when the board stops answering, and once when it is back. Only on the network
# where the board last answered, and only after two failed checks in a row, so a laptop at home or a
# board rebooting after a power cut raises no alarm.
function Watch-Board($Dir) {
    $s = @{ net = ''; fails = '0'; alerted = '0' }
    if (Test-Path $StateFile) {
        Get-Content $StateFile | ForEach-Object { $k, $v = $_ -split '=', 2; if ($k) { $s[$k] = $v } }
    }
    $net = Get-Network
    $up = $false
    try {
        if ($Board.StartsWith('https:')) { [NoticeBoardPin]::Bad = $false }
        Invoke-WebRequest -UseBasicParsing -Uri "$Board/api/screen" -TimeoutSec 20 | Out-Null
        $up = $true
    } catch {}
    if ($up) {
        if ($s.alerted -eq '1') {
            Show-Alert 'The notice board is answering again.'
            if ($Dir) { Write-Log $Dir 'Board answering again' }
        }
        $s = @{ net = $net; fails = '0'; alerted = '0' }
    } elseif ($net -and $net -eq $s.net) {
        $s.fails = [string]([int]$s.fails + 1)
        if ([int]$s.fails -ge 2 -and $s.alerted -ne '1') {
            $why = "The notice board at $Board is not answering. Its Pi may be off, unplugged from the network or stuck: check the screen, and switch the Pi off and on if needed."
            if ($Board.StartsWith('https:') -and [NoticeBoardPin]::Bad) {
                $why = 'The board''s certificate changed (rebuilt board, or another device at its address). If the board was rebuilt, download a new laptop script from Settings > Backup.'
            }
            Show-Alert $why
            if ($Dir) { Write-Log $Dir "ALERT  $why" }
            $s.alerted = '1'
        }
    }
    Set-Content -Path $StateFile -Value @($s.Keys | ForEach-Object { "$_=$($s[$_])" }) -Encoding ASCII
    return $up
}

function Get-Backup($Dir, $Count) {
    $name = 'notice-board-backup-' + (Get-Date -Format 'yyyy-MM-dd') + '.zip'
    if (Test-Path (Join-Path $Dir $name)) { return }   # one copy a day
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
    Use-Pin
    $dir = $null
    if (Test-Path $Folder) { $dir = $Folder }   # e.g. Google Drive not started yet: no backup this time
    if ((Watch-Board $dir) -and $dir) { Get-Backup $dir $Keep }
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

$psArgs = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -Run -Folder `"$dir`" -Keep $n"
# conhost --headless: no console window flashing up every 15 minutes (Windows 10 1809 and later).
if ([Environment]::OSVersion.Version.Build -ge 17763) {
    $action = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument "--headless powershell.exe $psArgs"
} else {
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $psArgs
}
# At logon and every 15 minutes (the board check); only the first successful run of each day downloads anything.
$triggers = @((New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME),
              (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 15)))
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 3)
# Runs as the logged-in user, so a Google Drive folder (only there while you are logged in) works.
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $triggers -Settings $settings `
    -Principal $principal -Force | Out-Null

Write-Host "Scheduled task '$TaskName' added. Making the first copy now..."
Use-Pin
if (Watch-Board $dir) { Get-Backup $dir ([int]$n) } else { Write-Host "The board did not answer at $Board. The copy will be made when it does." }
Write-Host "Copies and backup-log.txt are in: $dir"
Write-Host 'You can delete this downloaded file now (an installed copy is kept).'
Read-Host 'Press Enter to close'
