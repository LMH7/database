$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$offlinePath=Join-Path $projectRoot 'offline'
New-Item -ItemType Directory -Path $offlinePath -Force | Out-Null
docker compose build
if ($LASTEXITCODE -ne 0) { throw '镜像构建失败' }
docker pull postgres:17-alpine
if ($LASTEXITCODE -ne 0) { throw '数据库镜像下载失败' }
$archivePath=Join-Path $offlinePath 'village-images.tar'
docker save --output $archivePath zhaoxing-village:1.0 postgres:17-alpine
if ($LASTEXITCODE -ne 0) { throw '镜像导出失败' }
Write-Output "离线镜像已保存：$archivePath"
Write-Output '复制整个项目和离线镜像到目标机器；docker load -i offline/village-images.tar，然后 docker compose up -d --no-build。'
