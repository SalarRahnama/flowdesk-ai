param(
    [ValidateSet('Start', 'Upgrade', 'Stop', 'Status', 'ShowPassword')]
    [string]$Action = 'Start',
    [ValidateRange(1024, 65535)] [int]$Port = 3000
)

$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'The demo credential store requires PowerShell on Windows.' }
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$artifact = Join-Path $root '.artifacts'
$statePath = Join-Path $artifact 'cp02d-demo.dpapi.json'
$composePath = Join-Path $root 'infra/docker/compose.yaml'

function Protect-Value([string]$Value) {
    ConvertFrom-SecureString -SecureString (ConvertTo-SecureString -String $Value -AsPlainText -Force)
}

function Get-Secret {
    [Convert]::ToHexString([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
}

if (Test-Path -LiteralPath $statePath) {
    $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json -AsHashtable
} else {
    if ($Action -ne 'Start') { throw 'No CP02-D demonstration has been provisioned.' }
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
    try { $listener.Start() } catch [Net.Sockets.SocketException] {
        $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
        $listener.Start()
    }
    try { $portInUse = $listener.LocalEndpoint.Port } finally { $listener.Stop() }
    $project = 'flowdesk-cp02d-demo-' + ([guid]::NewGuid().ToString('N').Substring(0, 8))
    $alreadyExists = & docker ps -a -q --filter "label=com.docker.compose.project=$project"
    if ($LASTEXITCODE -or $alreadyExists) { throw 'Could not verify an unused demo project.' }
    $state = @{
        project = $project; port = $portInUse; seeded = $false
        password = (Protect-Value (Get-Secret))
        env = @{
            POSTGRES_PASSWORD = (Protect-Value (Get-Secret))
            FLOWDESK_DATABASE_PASSWORD = (Protect-Value (Get-Secret))
            FLOWDESK_MIGRATION_PASSWORD = (Protect-Value (Get-Secret))
            FLOWDESK_CSRF_KEY = (Protect-Value (Get-Secret))
        }
    }
    [IO.Directory]::CreateDirectory($artifact) | Out-Null
    $state | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding utf8
}

if ($state.project -notmatch '^flowdesk-cp02d-demo-[0-9a-f]{8}$' -or [int]$state.port -notin 1024..65535) {
    throw 'Invalid CP02-D demo state.'
}
if ($Action -eq 'ShowPassword') {
    ConvertFrom-SecureString -SecureString (ConvertTo-SecureString -String $state.password) -AsPlainText
    exit 0
}

$required = @('POSTGRES_PASSWORD','FLOWDESK_DATABASE_PASSWORD','FLOWDESK_MIGRATION_PASSWORD','FLOWDESK_CSRF_KEY')
if ($Action -in 'Start','Upgrade') {
    foreach ($key in 'FLOWDESK_WORKER_PASSWORD','FLOWDESK_SCHEDULER_PASSWORD') {
        if (-not $state.env.ContainsKey($key)) { $state.env[$key] = Protect-Value (Get-Secret) }
        $required += $key
    }
    $state | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding utf8
}
foreach ($key in $required) {
    [Environment]::SetEnvironmentVariable($key,
        (ConvertFrom-SecureString -SecureString (ConvertTo-SecureString -String $state.env[$key]) -AsPlainText), 'Process')
}
$env:FLOWDESK_AUTH_MODE = 'test'
$env:FLOWDESK_WEB_HOST_PORT = [string]$state.port
$projectArgs = @('compose','--project-name',$state.project,'--file',$composePath)

function Invoke-Demo {
    & docker @projectArgs @args
    if ($LASTEXITCODE) { throw "Docker Compose returned exit $LASTEXITCODE." }
}

if ($Action -in 'Start','Upgrade','Stop') {
    $ids = @(& docker ps -aq --filter "label=com.docker.compose.project=$($state.project)")
    if ($LASTEXITCODE) { throw 'Could not verify existing demonstration containers.' }
    $expectedRoot = Split-Path -Parent $composePath
    foreach ($id in $ids) {
        $labels = & docker inspect --format '{{index .Config.Labels "com.docker.compose.project.working_dir"}}|{{index .Config.Labels "com.docker.compose.project.config_files"}}' $id
        if ($LASTEXITCODE -or $labels -ne "$expectedRoot|$composePath") {
            throw 'The demo project has containers from a different checkout or Compose file.'
        }
    }
}

if ($Action -eq 'Stop') {
    Invoke-Demo stop
    exit 0
}
if ($Action -eq 'Upgrade') {
    if (-not $state.seeded) { throw 'Start the synthetic demonstration before upgrading it.' }
    Invoke-Demo up --build --wait --wait-timeout 180
}
if ($Action -eq 'Start') {
    if ($state.seeded) { Invoke-Demo up --wait --wait-timeout 180 }
    else {
        Invoke-Demo up --build --wait --wait-timeout 180
        try {
            $password = ConvertFrom-SecureString -SecureString (ConvertTo-SecureString -String $state.password) -AsPlainText
            $password | & docker @projectArgs run --rm --no-deps -T migrate python -m flowdesk.staff_operator seed --test-password-stdin
            if ($LASTEXITCODE) { throw 'Synthetic staff seed failed.' }
        } finally { Remove-Variable -Name password -ErrorAction SilentlyContinue }
        Invoke-Demo run --rm --no-deps -T migrate python -m flowdesk.support_fixtures seed
        Invoke-Demo run --rm --no-deps -T migrate python -m flowdesk.staff_operator intake shop-a enable
        $state.seeded = $true
        $state | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding utf8
    }
}
$origin = "http://127.0.0.1:$($state.port)"
"Project $($state.project)"
"Staff $origin/login"
"Support $origin/support/shop-a"
"System $origin/system/status"
Invoke-Demo ps --all --format '{{.Service}} {{.State}} {{.Health}}'
