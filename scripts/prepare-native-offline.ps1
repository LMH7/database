$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$wheelPath=Join-Path $projectRoot 'offline\wheels'
New-Item -ItemType Directory -Path $wheelPath -Force | Out-Null
& (Join-Path $projectRoot '.venv\Scripts\python.exe') -m pip download --only-binary=:all: --dest $wheelPath -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw '依赖下载失败' }
Write-Host 'Windows依赖已准备；准备机须与目标机使用相同Windows架构、Python大/小版本。'
Write-Host '另从Python和PostgreSQL官方站点准备对应离线安装程序；把本项目与offline目录一起带入内网。'
