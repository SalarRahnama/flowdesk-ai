$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $root
if ((git -C $root rev-parse --show-toplevel) -ne $root.Replace('\', '/')) {
    throw 'Run setup from the FlowDesk repository.'
}
$toolDir = Join-Path $root '.toolchain'
New-Item -ItemType Directory -Force -Path $toolDir | Out-Null
$env:UV_PYTHON_INSTALL_DIR = Join-Path $toolDir 'python'
$env:UV_CACHE_DIR = Join-Path $toolDir 'uv-cache'
$env:NEXT_TELEMETRY_DISABLED = '1'
$ProgressPreference = 'SilentlyContinue'

function Get-VerifiedArchive($Url, $Name, $Sha) {
    $target = Join-Path $toolDir $Name
    if (-not (Test-Path -LiteralPath $target)) {
        Invoke-WebRequest $Url -OutFile $target -TimeoutSec 180
    }
    if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne $Sha) {
        throw "Checksum mismatch for $Name. Inspect the artifact before retrying."
    }
    return $target
}

$nodeDir = Join-Path $toolDir 'node-v24.23.0-win-x64'
$node = Join-Path $nodeDir 'node.exe'
if (-not (Test-Path -LiteralPath $node)) {
    $nodeArchive = Get-VerifiedArchive 'https://nodejs.org/dist/v24.23.0/node-v24.23.0-win-x64.zip' 'node-v24.23.0-win-x64.zip' '7f8cb5585b380e593928948c25f94dedea987f5f5a8d51fbbf3b2a1511cc8772'
    Expand-Archive -LiteralPath $nodeArchive -DestinationPath $toolDir
}

$pnpm = Join-Path $toolDir 'pnpm.exe'
if (-not (Test-Path -LiteralPath $pnpm)) {
    $pnpmArchive = Get-VerifiedArchive 'https://github.com/pnpm/pnpm/releases/download/v12.4.0/pnpm-win32-x64.zip' 'pnpm-win32-x64.zip' '0c25c9921d61171c1551ed38cf6bc5240bcd3acaff81431a4edb5fe33c720674'
    $destination = Join-Path $toolDir 'pnpm-v12.4.0'
    Expand-Archive -LiteralPath $pnpmArchive -DestinationPath $destination
    $binary = Get-ChildItem -LiteralPath $destination -Filter pnpm.exe -Recurse | Select-Object -First 1
    Copy-Item -LiteralPath $binary.FullName -Destination $pnpm
}

$uv = Join-Path $toolDir 'uv.exe'
$systemUv = Get-Command uv -ErrorAction SilentlyContinue
if (-not (Test-Path -LiteralPath $uv) -and $systemUv -and (& $systemUv.Source --version) -match '^uv 0\.13\.7\b') {
    $uv = $systemUv.Source
} elseif (-not (Test-Path -LiteralPath $uv)) {
    $release = Invoke-RestMethod 'https://api.github.com/repos/astral-sh/uv/releases/tags/0.13.7' -Headers @{'User-Agent'='FlowDesk-CP01'} -TimeoutSec 20
    $asset = $release.assets | Where-Object name -eq 'uv-x86_64-pc-windows-msvc.zip'
    if ($asset.digest -notmatch '^sha256:[a-f0-9]{64}$') { throw 'Official uv asset digest unavailable.' }
    $uvArchive = Get-VerifiedArchive $asset.browser_download_url $asset.name $asset.digest.Substring(7)
    $destination = Join-Path $toolDir 'uv-v0.13.7'
    Expand-Archive -LiteralPath $uvArchive -DestinationPath $destination
    $binary = Get-ChildItem -LiteralPath $destination -Filter uv.exe -Recurse | Select-Object -First 1
    Copy-Item -LiteralPath $binary.FullName -Destination $uv
}

if ((& $node --version) -ne 'v24.23.0' -or (& $pnpm --version) -ne '12.4.0' -or (& $uv --version) -notmatch '^uv 0\.13\.7\b') {
    throw 'Unexpected executable version.'
}
$env:PATH = "$nodeDir;$toolDir;$env:PATH"
& $uv python install 3.12.16 --no-bin
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $uv sync --project apps/api --python 3.12.16 --managed-python --no-python-downloads --locked
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $pnpm --dir apps/web install --frozen-lockfile --store-dir (Join-Path $toolDir 'pnpm-store')
if ($LASTEXITCODE) { exit $LASTEXITCODE }

$envFile = Join-Path $root '.env'
if (-not (Test-Path -LiteralPath $envFile)) {
    $bootstrap = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24)).ToLowerInvariant()
    $runtime = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(24)).ToLowerInvariant()
    @("POSTGRES_PASSWORD=$bootstrap", "FLOWDESK_DATABASE_PASSWORD=$runtime", 'FLOWDESK_WEB_HOST_PORT=3000') |
        Set-Content -LiteralPath $envFile -Encoding utf8NoBOM
}
foreach ($key in 'FLOWDESK_MIGRATION_PASSWORD', 'FLOWDESK_CSRF_KEY', 'FLOWDESK_WORKER_PASSWORD', 'FLOWDESK_SCHEDULER_PASSWORD') {
    if (-not (Select-String -Quiet -LiteralPath $envFile -Pattern "^$key=")) {
        $value = [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
        Add-Content -LiteralPath $envFile -Value "$key=$value" -Encoding utf8NoBOM
    }
}
Write-Output 'FlowDesk toolchain, frozen dependencies, and local .env are ready.'
