param([int]$Port=8000, [string]$BindAddress='127.0.0.1')
$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$pgClient=Join-Path $env:ProgramFiles "PostgreSQL\17\bin"
if (Test-Path -LiteralPath $pgClient) { $env:PATH=$pgClient+";"+$env:PATH }
$pythonPath=Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) { throw '请先按 README 创建 .venv 并安装 requirements.txt。' }
& $pythonPath manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) { throw '数据库初始化失败' }
& $pythonPath manage.py collectstatic --noinput --clear
if ($LASTEXITCODE -ne 0) { throw '静态资源准备失败' }
& $pythonPath serve.py --host $BindAddress --port $Port
