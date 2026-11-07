param(
    [Parameter(Mandatory)][string]$Server,
    [Parameter(Mandatory)][string]$IdentityFile,
    [string]$User = 'ubuntu',
    [string]$EnvFile
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($Server -notmatch '^[A-Za-z0-9.:-]+$' -or $User -notmatch '^[a-z_][a-z0-9_-]*$') {
    throw '服务器或用户名格式不合法'
}
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$key = (Resolve-Path -LiteralPath $IdentityFile).Path
$taskId = [Guid]::NewGuid().ToString('N')
$scratch = Join-Path $repo 'work'
New-Item -ItemType Directory -Path $scratch -Force | Out-Null
$archive = Join-Path $scratch "deploy-$taskId.tar.gz"
$remoteStage = "/tmp/modal-video-studio-$taskId"
$remoteArchive = "$remoteStage/source.tar.gz"
$remoteEnv = "$remoteStage/server.env"
$destination = "$User@$Server"
$sshOptions = @('-i', $key, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'ConnectTimeout=20')

& tar -czf $archive --exclude=.git --exclude=.venv --exclude='*/.venv' --exclude='*/node_modules' --exclude='*/__pycache__' --exclude=.pytest_cache --exclude=work --exclude=data --exclude=backups --exclude=.env --exclude='.env.*' --exclude='*.pem' --exclude='*.key' --exclude='.modal.toml' --exclude='*/dist' -C $repo .
if ($LASTEXITCODE -ne 0) { throw '打包失败' }
# 配置上传期间也必须受保护，不能先在共享 /tmp 中创建可读的 .env。
& ssh @sshOptions $destination "mkdir -m 700 $remoteStage"
if ($LASTEXITCODE -ne 0) { throw '创建私有上传目录失败' }
try {
& scp @sshOptions $archive "${destination}:$remoteArchive"
if ($LASTEXITCODE -ne 0) { throw '上传源码失败' }
$applyEnvironment = 'false'
if ($EnvFile) {
    $config = (Resolve-Path -LiteralPath $EnvFile).Path
    & scp @sshOptions $config "${destination}:$remoteEnv"
    if ($LASTEXITCODE -ne 0) { throw '上传配置失败' }
    $applyEnvironment = 'true'
}

$remoteScript = @'
set -eu
trap 'rm -f __ARCHIVE__ __ENV__; rmdir __STAGE__ 2>/dev/null || true' EXIT
target=/opt/modal-video-studio
test "$(realpath -m "$target")" = /opt/modal-video-studio
sudo -n install -d -m 0755 "$target"
sudo -n tar -xzf __ARCHIVE__ -C "$target" --no-same-owner
if __APPLY_ENV__; then
  sudo -n install -m 0600 __ENV__ "$target/.env"
  rm -f __ENV__
fi
rm -f __ARCHIVE__
test -f "$target/.env"
sudo -n install -d -o 10001 -g 10001 -m 0750 "$target/data"
cd "$target"
sudo -n docker compose build app
sudo -n docker compose up -d app
for attempt in $(seq 1 30); do
  if curl -fsS --max-time 3 http://127.0.0.1:8328/api/health; then
    printf '\nService ready: http://127.0.0.1:8328\n'
    exit 0
  fi
  sleep 2
done
sudo -n docker compose logs --tail 50 app
exit 1
'@
$remoteScript = $remoteScript.Replace('__ARCHIVE__', $remoteArchive).Replace('__ENV__', $remoteEnv).Replace('__STAGE__', $remoteStage).Replace('__APPLY_ENV__', $applyEnvironment)
# PowerShell 管道采用 CRLF，远端仅对脚本文本移除 CR；不会操作二进制文件。
$remoteScript | & ssh @sshOptions $destination "tr -d '\r' | bash -s"
if ($LASTEXITCODE -ne 0) { throw '服务器部署或健康检查失败' }
} finally {
    # 覆盖远端脚本运行前的 scp/配置解析失败，仅清理本次上传目录中的固定文件。
    & ssh @sshOptions $destination "rm -f $remoteArchive $remoteEnv; rmdir $remoteStage 2>/dev/null || true" | Out-Null
    if ($LASTEXITCODE -ne 0) { Write-Warning "未能清理本次私有上传目录：$remoteStage" }
}
