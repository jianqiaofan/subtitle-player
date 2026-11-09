# 把 Windows 安装包发布到 https://subtitle.gcsfg.work/releases/
# 不覆盖安卓的 latest.json 和 app.apk。发布脚本不运行 PyInstaller。
param(
    [Parameter(Mandatory = $true)]
    [string]$Zip,
    [Parameter(Mandatory = $true)]
    [int]$VersionCode,
    [Parameter(Mandatory = $true)]
    [string]$VersionName,
    [Parameter(Mandatory = $true)]
    [string]$Notes
)

$ErrorActionPreference = "Stop"
if ($VersionCode -lt 1) {
    throw "VersionCode 必须从 1 开始，并且每次发布都要比上一版大。"
}
if ([string]::IsNullOrWhiteSpace($Notes)) {
    throw "说明不要空。"
}

$repoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$versionPy = Join-Path $repoRoot "subtitle_app\core\app_version.py"
$versionText = [System.IO.File]::ReadAllText($versionPy)
if ($versionText -notmatch '(?m)^VERSION_CODE\s*=\s*(\d+)\s*$') {
    throw "无法读取 VERSION_CODE。"
}
$fileCode = [int]$Matches[1]
if ($versionText -notmatch '(?m)^VERSION_NAME\s*=\s*"([^"]+)"\s*$') {
    throw "无法读取 VERSION_NAME。"
}
$fileName = $Matches[1]
if ($fileCode -ne $VersionCode -or $fileName -ne $VersionName) {
    throw "参数与 subtitle_app/core/app_version.py 不一致（文件里是 $fileCode / $fileName）。"
}

$manifestUrl = "https://subtitle.gcsfg.work/releases/latest-windows.json"
$missing = $false
$resp = $null
try {
    $resp = Invoke-WebRequest -Uri $manifestUrl -UseBasicParsing -MaximumRedirection 0
} catch {
    $response = $_.Exception.Response
    $status = 0
    if ($response) {
        $status = [int]$response.StatusCode
    }
    if ($status -eq 404) {
        $missing = $true
    } else {
        throw "无法读取服务器上的 latest-windows.json。"
    }
}
if (-not $missing) {
    $remote = $resp.Content | ConvertFrom-Json
    $remoteCode = 0
    if ($null -ne $remote.versionCode) {
        $remoteCode = [int]$remote.versionCode
    }
    if ($VersionCode -le $remoteCode) {
        throw "VersionCode $VersionCode 不大于服务器上的 $remoteCode，已取消上传。"
    }
}

$zipPath = (Resolve-Path -LiteralPath $Zip).Path
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::OpenRead($zipPath)
try {
    $names = @()
    foreach ($entry in $archive.Entries) {
        $names += $entry.FullName.Replace("\", "/")
    }
} finally {
    $archive.Dispose()
}
$hasExe = $false
$hasInternal = $false
foreach ($name in $names) {
    $top = $name.Split("/")[0]
    if ($top -eq "models" -or $top -eq "config.json" -or $top -eq "update_state.json") {
        throw "压缩包不能包含 $top。"
    }
    if ($name -eq "字幕播放器.exe") { $hasExe = $true }
    if ($name.StartsWith("_internal/")) { $hasInternal = $true }
}
if (-not $hasExe -or -not $hasInternal) {
    throw "压缩包根目录必须有 字幕播放器.exe 和 _internal。"
}

$hash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
$payload = [ordered]@{
    versionCode = $VersionCode
    versionName = $VersionName
    url          = "https://subtitle.gcsfg.work/releases/subtitle-player-windows.zip"
    sha256       = $hash
    notes        = $Notes
}
$jsonPath = Join-Path ([System.IO.Path]::GetTempPath()) "subtitle-latest-windows.json"
$utf8 = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($jsonPath, (($payload | ConvertTo-Json -Compress) + "`n"), $utf8)

scp -o BatchMode=yes $jsonPath ubuntu@118.25.45.22:/tmp/latest-windows.json
if ($LASTEXITCODE -ne 0) { throw "上传版本说明失败" }
scp -o BatchMode=yes $zipPath ubuntu@118.25.45.22:/tmp/subtitle-player-windows.zip
if ($LASTEXITCODE -ne 0) { throw "上传安装包失败" }

$remoteHashLine = ssh -o BatchMode=yes ubuntu@118.25.45.22 "sudo mkdir -p /var/www/subtitle-releases && sudo mv /tmp/latest-windows.json /var/www/subtitle-releases/latest-windows.json && sudo mv /tmp/subtitle-player-windows.zip /var/www/subtitle-releases/subtitle-player-windows.zip && sudo chmod 644 /var/www/subtitle-releases/latest-windows.json /var/www/subtitle-releases/subtitle-player-windows.zip && sha256sum /var/www/subtitle-releases/subtitle-player-windows.zip"
if ($LASTEXITCODE -ne 0) { throw "服务器保存更新文件失败" }
$remoteHash = ([string]$remoteHashLine).Trim().Split(" ", [System.StringSplitOptions]::RemoveEmptyEntries)[0].ToLowerInvariant()
if ($remoteHash -ne $hash) {
    throw "服务器上的压缩包哈希不符。"
}

$published = Invoke-RestMethod -Uri $manifestUrl
if ([int]$published.versionCode -ne $VersionCode -or [string]$published.sha256 -ne $hash) {
    throw "公开清单与本次发布不一致。"
}

Write-Output "已发布 Windows versionCode=$VersionCode sha256=$hash"
Write-Output $manifestUrl
Write-Output "https://subtitle.gcsfg.work/releases/subtitle-player-windows.zip"
