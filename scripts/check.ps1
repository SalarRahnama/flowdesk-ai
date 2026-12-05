param([switch]$Smoke)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $root
$toolDir = Join-Path $root '.toolchain'
$node = Join-Path $toolDir 'node-v24.23.0-win-x64/node.exe'
$pnpm = Join-Path $toolDir 'pnpm.exe'
$python = Join-Path $root 'apps/api/.venv/Scripts/python.exe'
if ((& $node --version) -ne 'v24.23.0' -or (& $pnpm --version) -ne '12.4.0' -or (& $python --version) -ne 'Python 3.12.16') {
    throw 'Run scripts/setup.ps1 to prepare the pinned project toolchain.'
}
$env:PATH = "$(Split-Path -Parent $node);$toolDir;$env:PATH"
$env:NEXT_TELEMETRY_DISABLED = '1'
& $python -m ruff check --config apps/api/pyproject.toml apps/api scripts
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $python -m ruff format --config apps/api/pyproject.toml --check apps/api scripts
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $python -m pytest -q apps/api/tests
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $pnpm --dir apps/web contract:test
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $pnpm --dir apps/web support:test
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $python scripts/verify_contract.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
foreach ($step in 'lint','typecheck','build') {
    & $pnpm --dir apps/web $step
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
}
if ($Smoke) {
    $env:FLOWDESK_NODE = $node
    if (-not $env:FLOWDESK_BROWSER_PATH) {
        $chrome = Join-Path $env:ProgramFiles 'Google/Chrome/Application/chrome.exe'
        $edge = Join-Path ${env:ProgramFiles(x86)} 'Microsoft/Edge/Application/msedge.exe'
        $env:FLOWDESK_BROWSER_PATH = @($chrome, $edge) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    }
    if (-not $env:FLOWDESK_BROWSER_PATH) {
        throw 'Set FLOWDESK_BROWSER_PATH to a local Chrome or Edge executable.'
    }
    & $python scripts/smoke.py
    exit $LASTEXITCODE
}
