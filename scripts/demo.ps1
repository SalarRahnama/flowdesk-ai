param(
    [ValidateSet('Start', 'Upgrade', 'Stop', 'Status', 'ShowPassword')]
    [string]$Action = 'Start',
    [ValidateRange(1024, 65535)] [int]$Port = 3000,
    [switch]$Knowledge,
    [switch]$Semantic,
    [string]$SemanticEvidence
)

$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'The demo credential store requires PowerShell on Windows.' }
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$artifact = Join-Path $root '.artifacts'
$checkpoint = if ($Knowledge) { 'cp03d' } else { 'cp02d' }
$statePath = Join-Path $artifact "$checkpoint-demo.dpapi.json"
$composePath = Join-Path $root 'infra/docker/compose.yaml'
$semanticPath = Join-Path $root 'infra/docker/semantic.yaml'
if ($Semantic -and (!$Knowledge -or $Action -notin 'Start','Upgrade')) {
    throw 'Use -Semantic with -Knowledge and Start or Upgrade.'
}
if ($Knowledge -and $Action -in 'Start','Upgrade') {
    $freeMiB = (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1024
    if ($freeMiB -lt 2400) { throw 'At least 2,400 MiB free host RAM is required before starting the knowledge demo.' }
    if (!(Test-Path -LiteralPath (Join-Path $root 'apps/api/.venv/Scripts/python.exe') -PathType Leaf)) {
        throw 'Run scripts/setup.ps1 to prepare the pinned project toolchain.'
    }
}
if ($Semantic) {
    if (!$SemanticEvidence) { throw 'Pass the local qualification directory containing semantic.json.' }
    $resolvedEvidence = (Resolve-Path -LiteralPath $SemanticEvidence).Path
    if (!(Test-Path -LiteralPath (Join-Path $resolvedEvidence 'semantic.json') -PathType Leaf)) {
        throw 'The semantic evidence file is missing.'
    }
    $modelDir = Join-Path $artifact 'model-cache/614241f622f53c4eeff9890bdc4f31cfecc418b3'
    foreach ($modelFile in 'model.onnx','tokenizer.json') {
        if (!(Test-Path -LiteralPath (Join-Path $modelDir $modelFile) -PathType Leaf)) {
            throw 'The pinned model cache is missing. Run scripts/acquire_embedding.py with the project Python.'
        }
    }
}

function Protect-Value([string]$Value) {
    ConvertFrom-SecureString -SecureString (ConvertTo-SecureString -String $Value -AsPlainText -Force)
}

function Get-Secret {
    [Convert]::ToHexString([System.Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLowerInvariant()
}

if (Test-Path -LiteralPath $statePath) {
    $state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json -AsHashtable
} else {
    if ($Action -ne 'Start') { throw 'This FlowDesk demonstration has not been provisioned.' }
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $Port)
    try { $listener.Start() } catch [Net.Sockets.SocketException] {
        $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, 0)
        $listener.Start()
    }
    try { $portInUse = $listener.LocalEndpoint.Port } finally { $listener.Stop() }
    $project = "flowdesk-$checkpoint-demo-" + ([guid]::NewGuid().ToString('N').Substring(0, 8))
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

if ($state.project -notmatch "^flowdesk-$checkpoint-demo-[0-9a-f]{8}$" -or [int]$state.port -notin 1024..65535) {
    throw 'Invalid FlowDesk demo state.'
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
if ($Semantic -or $state.semanticEvidence) {
    $env:FLOWDESK_MODEL_DIR = Join-Path $artifact 'model-cache/614241f622f53c4eeff9890bdc4f31cfecc418b3'
    $env:FLOWDESK_SEMANTIC_EVIDENCE_DIR = if ($Semantic) { $resolvedEvidence } else { $state.semanticEvidence }
    $projectArgs += @('--file',$semanticPath)
}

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
        if ($LASTEXITCODE -or $labels -notin "$expectedRoot|$composePath", "$expectedRoot|$composePath,$semanticPath") {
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
    if ($state.seeded -and $Semantic) { Invoke-Demo up --build --wait --wait-timeout 180 }
    elseif ($state.seeded) { Invoke-Demo up --wait --wait-timeout 180 }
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
if ($Knowledge -and $Action -in 'Start','Upgrade') {
    if ($Semantic) {
        $state.semanticEvidence = $resolvedEvidence
        $state | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding utf8
    }
    if (!$state.knowledgeSeeded -or (($Semantic -or $state.semanticEvidence) -and !$state.knowledgeIndexed)) {
        $python = Join-Path $root 'apps/api/.venv/Scripts/python.exe'
        try {
            $password = ConvertFrom-SecureString -SecureString (ConvertTo-SecureString -String $state.password) -AsPlainText
            $seedArgs = @((Join-Path $root 'scripts/knowledge_demo.py'), $origin)
            if ($Semantic -or $state.semanticEvidence) { $seedArgs += '--semantic' }
            $password | & $python @seedArgs
            if ($LASTEXITCODE) { throw 'Synthetic knowledge seed did not finish. Rerun Start to reconcile.' }
        } finally { Remove-Variable -Name password -ErrorAction SilentlyContinue }
        $state.knowledgeSeeded = $true
        $state.knowledgeIndexed = [bool]($Semantic -or $state.semanticEvidence)
        $state | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding utf8
    }
}
"Project $($state.project)"
"Staff $origin/login"
"Support $origin/support/shop-a"
"System $origin/system/status"
if ($Knowledge) {
    "Library $origin/staff/shop-a/knowledge"
    "Retrieval $origin/staff/shop-a/knowledge/retrieval"
}
Invoke-Demo ps --all --format '{{.Service}} {{.State}} {{.Health}}'
