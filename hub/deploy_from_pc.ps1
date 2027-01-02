<#
.SYNOPSIS
  跨電腦一鍵部署至 QNAP NAS（Windows PowerShell 版）：
  同步最新 photo_organizer.py 與 hub/*.py 到 NAS，並平滑重啟 nas-photo-line-hub（絕不覆蓋 NAS 上既有的 .env 與資料庫）。

.EXAMPLE
  .\hub\deploy_from_pc.ps1 -NasHost 192.168.1.100 -NasUser admin
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$NasHost,
    [string]$NasUser = "admin",
    [string]$RemoteAppDir = "/share/CACHEDEV1_DATA/Container/nas-photo-line-hub",
    [string]$RemoteOrgDir = "/share/CACHEDEV1_DATA/PhotoOrganizer"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$Target = "${NasUser}@${NasHost}"

Write-Host "🚀 正在部署至 $Target ..." -ForegroundColor Cyan

ssh $Target "mkdir -p '$RemoteAppDir/app/assets' '$RemoteAppDir/data' '$RemoteOrgDir'"

# 1. 同步核心整理腳本
scp (Join-Path $RepoRoot "photo_organizer.py") "${Target}:${RemoteOrgDir}/photo_organizer.py"
scp (Join-Path $RepoRoot "organize_photos.sh") "${Target}:${RemoteOrgDir}/organize_photos.sh"

# 2. 同步 Hub 程式碼、Rich Menu 圖檔與啟動腳本（不覆蓋 NAS 上的 .env 與 data/）
scp (Join-Path $RepoRoot "hub\*.py") "${Target}:${RemoteAppDir}/app/"
if (Test-Path (Join-Path $RepoRoot "hub\assets\rich_menu_ios.jpg")) {
    scp (Join-Path $RepoRoot "hub\assets\rich_menu_ios.jpg") "${Target}:${RemoteAppDir}/app/assets/"
}
scp (Join-Path $RepoRoot "hub\start_hub.sh") (Join-Path $RepoRoot "hub\start_tailscale.sh") (Join-Path $RepoRoot "hub\start_tunnel.sh") "${Target}:${RemoteAppDir}/"

# 3. 修正換行符號、權限並平滑重啟服務
ssh $Target "sed -i 's/\r$//' '$RemoteOrgDir/organize_photos.sh' '$RemoteAppDir/start_hub.sh' '$RemoteAppDir/start_tailscale.sh' '$RemoteAppDir/start_tunnel.sh'; chmod +x '$RemoteOrgDir/photo_organizer.py' '$RemoteOrgDir/organize_photos.sh' '$RemoteAppDir/start_hub.sh' '$RemoteAppDir/start_tailscale.sh' '$RemoteAppDir/start_tunnel.sh'; if [ -f '$RemoteAppDir/.env' ]; then sh '$RemoteAppDir/start_hub.sh'; else echo '⚠️ 尚未建立 $RemoteAppDir/.env，請依 hub/.env.example 建立後再執行 start_hub.sh'; fi"

Write-Host "✅ 部署完成！" -ForegroundColor Green
