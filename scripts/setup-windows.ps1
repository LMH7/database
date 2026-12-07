param([int]$DbPort=5432, [string]$ServerAddress='127.0.0.1')
$ErrorActionPreference='Stop'
$projectRoot=Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$pythonPath=Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw '请先安装Python 3.12或3.13，并勾选加入PATH。' }
}
$wheelPath=Join-Path $projectRoot 'offline\wheels'
if (Test-Path -LiteralPath $wheelPath) { & $pythonPath -m pip install --no-index --find-links $wheelPath -r requirements.txt }
else { & $pythonPath -m pip install -r requirements.txt }
if ($LASTEXITCODE -ne 0) { throw '依赖准备失败；纯内网请先准备offline/wheels。' }
if (-not (Test-Path -LiteralPath (Join-Path $projectRoot '.env'))) {
    Write-Host '首次初始化：PostgreSQL 17应已安装并启动。现有同名数据库和账号不会被覆盖。'
    $adminSecret=Read-Host '请输入本机PostgreSQL安装时设置的postgres密码' -AsSecureString
    $credential=New-Object System.Management.Automation.PSCredential('postgres',$adminSecret)
    $env:VILLAGE_SETUP_ADMIN_PASSWORD=$credential.GetNetworkCredential().Password
    $env:VILLAGE_SETUP_DB_PORT=[string]$DbPort
    $env:VILLAGE_SETUP_SERVER_ADDRESS=$ServerAddress
    try { & $pythonPath scripts/bootstrap_database.py }
    finally { Remove-Item Env:VILLAGE_SETUP_ADMIN_PASSWORD -ErrorAction SilentlyContinue }
    if ($LASTEXITCODE -ne 0) { throw '数据库初始化失败；未覆盖已有库。检查PostgreSQL服务、端口或现有.env。' }
}
& $pythonPath manage.py migrate --noinput
if ($LASTEXITCODE -ne 0) { throw '数据库结构升级失败，请保留原始数据与备份。' }
& $pythonPath manage.py collectstatic --noinput --clear
if ($LASTEXITCODE -ne 0) { throw '静态资源准备失败' }
Write-Host '运行环境已准备。接下来设置书记初始密码，创建正式空库账号，不灌入演示村民。'
& $pythonPath manage.py initialize_admin
if ($LASTEXITCODE -ne 0) { throw '书记账号初始化未完成' }
Write-Host '部署完成。运行scripts/start.ps1 -BindAddress 0.0.0.0；其他电脑用服务器IP:8000访问。'
