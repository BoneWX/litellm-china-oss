[CmdletBinding()]
param(
    [string]$Version,
    [string]$Platform = "linux/amd64",
    [string]$OutputRoot = "dist/releases",
    [string]$TargetHost = "litellm-ai",
    [string]$RemoteReleaseRoot = "litellm-releases",
    [switch]$Upload,
    [switch]$AllowDirty,
    [switch]$SkipTests,
    [switch]$PlanOnly
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Invoke-External {
    param(
        [Parameter(Mandatory = $true)]
        [string]$FilePath,
        [Parameter(Mandatory = $false)]
        [string[]]$Arguments = @()
    )

    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$FilePath failed with exit code $LASTEXITCODE"
    }
}

function Get-RequiredCommand {
    param([Parameter(Mandatory = $true)][string]$Name)

    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required command '$Name' was not found on PATH"
    }
}

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $repoRoot

Get-RequiredCommand "git"
Get-RequiredCommand "docker"
Get-RequiredCommand "ssh"
Get-RequiredCommand "scp"

& git rev-parse --is-inside-work-tree *> $null
if ($LASTEXITCODE -ne 0) {
    throw "The release script must run inside the Git worktree"
}

$commit = (& git rev-parse HEAD).Trim()
$shortCommit = (& git rev-parse --short=8 HEAD).Trim()
$currentBranch = (& git branch --show-current).Trim()
$statusLines = @(& git status --porcelain)
$isDirty = $statusLines.Count -gt 0

if ($isDirty -and ($Upload -or -not $AllowDirty)) {
    $statusText = $statusLines -join [Environment]::NewLine
    $stopReason = if ($Upload) {
        "A dirty worktree cannot be uploaded as a production release."
    } else {
        "The worktree has uncommitted changes."
    }
    $message = @"
$stopReason

Current branch: $currentBranch

$statusText

Run these commands to inspect and resolve the changes before releasing:
  git status --short
  git diff
  git diff --cached

Commit the intended changes:
  git add -- <files>
  git commit -m "<message>"

Or temporarily set the changes aside:
  git stash push -u -m "release-wip"

If a merge is required, complete the commit or stash above first, then run your merge command.
Use -AllowDirty only for a local test build without -Upload.
"@
    Write-Host $message -ForegroundColor Yellow
    throw "Release aborted because the worktree is not clean."
}

if ([string]::IsNullOrWhiteSpace($Version)) {
    $pyproject = [System.IO.File]::ReadAllText((Join-Path $repoRoot "pyproject.toml"))
    $versionMatch = [regex]::Match($pyproject, '(?m)^version\s*=\s*"([^"]+)"')
    if (-not $versionMatch.Success) {
        throw "Could not read the project version from pyproject.toml"
    }

    $Version = "v$($versionMatch.Groups[1].Value)-$(Get-Date -Format 'yyyyMMddHHmmss')-$shortCommit"
}

if ($isDirty) {
    $Version = "$Version-dirty-$(Get-Date -Format 'yyyyMMddHHmmss')"
}

if ($Version -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]*$') {
    throw "Version '$Version' contains unsupported characters"
}

if (
    [string]::IsNullOrWhiteSpace($RemoteReleaseRoot) -or
    $RemoteReleaseRoot.StartsWith("/") -or
    $RemoteReleaseRoot -notmatch '^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$' -or
    ($RemoteReleaseRoot -split "/" | Where-Object { $_ -in @(".", "..") })
) {
    throw "RemoteReleaseRoot must be a relative path below the SSH user's home directory"
}
$RemoteReleaseRoot = $RemoteReleaseRoot.TrimEnd("/")

$runtimeImage = "litellm-runtime:$Version"
$uiImage = "litellm-ui:$Version"
$migrationsImage = "litellm-migrations:$Version"

$outputRootPath = if ([System.IO.Path]::IsPathRooted($OutputRoot)) {
    $OutputRoot
} else {
    Join-Path $repoRoot $OutputRoot
}
$releaseDir = Join-Path $outputRootPath $Version
$archiveName = "litellm-images-$Version.tar"
$archivePath = Join-Path $releaseDir $archiveName
$checksumPath = "$archivePath.sha256"
$manifestPath = Join-Path $releaseDir "release.json"
$deploymentDir = Join-Path $releaseDir "deployment"
$remoteReleaseDir = "$RemoteReleaseRoot/$Version"
$prepareCommand = "ssh $TargetHost 'bash ~/$remoteReleaseDir/deployment/prepare-production-host.sh $Version'"
$deployCommand = "ssh $TargetHost 'bash ~/$remoteReleaseDir/deployment/deploy-production.sh $Version'"
$firstCutoverCommand = "ssh $TargetHost 'bash ~/$remoteReleaseDir/deployment/first-cutover-production.sh $Version'"

if ($PlanOnly) {
    [ordered]@{
        version = $Version
        commit = $commit
        dirty = $isDirty
        platform = $Platform
        images = @($runtimeImage, $uiImage, $migrationsImage)
        release_dir = $releaseDir
        upload = [bool]$Upload
        remote_dir = if ($Upload) { $remoteReleaseDir } else { $null }
        prepare_command = $prepareCommand
        deploy_command = $deployCommand
        first_cutover_command = $firstCutoverCommand
    } | ConvertTo-Json -Depth 4
    return
}

if (Test-Path $releaseDir) {
    throw "Release directory already exists: $releaseDir"
}

if (-not $SkipTests) {
    $python = Join-Path $repoRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path $python)) {
        throw "Local virtualenv is missing: $python. Install the project dependencies before building"
    }

    Invoke-External "git" @("diff", "--check")
    Invoke-External "docker" @(
        "compose",
        "--env-file", "docker/production/compose.env.example",
        "--env-file", "docker/production/release.env.example",
        "-f", "docker/production/docker-compose.yml",
        "config", "--no-env-resolution", "-q"
    )

    $tempRoot = Join-Path $repoRoot "dist\tmp"
    $testTemp = Join-Path $tempRoot ("release-tests-" + [Guid]::NewGuid().ToString("N"))
    $pytestTemp = Join-Path $testTemp "pytest"
    $pytestCache = Join-Path $testTemp "pytest-cache"
    New-Item -ItemType Directory -Force -Path $pytestTemp | Out-Null
    New-Item -ItemType Directory -Force -Path $pytestCache | Out-Null

    $previousTemp = $env:TEMP
    $previousTmp = $env:TMP
    $previousTmpdir = $env:TMPDIR
    $previousPythonUtf8 = $env:PYTHONUTF8
    try {
        $env:TEMP = $testTemp
        $env:TMP = $testTemp
        $env:TMPDIR = $testTemp
        $env:PYTHONUTF8 = "1"
        Invoke-External $python @(
            "-m", "pytest", "-q",
            "--basetemp", $pytestTemp,
            "-o", "cache_dir=$pytestCache",
            "tests/unit/test_component_entrypoint.py::test_component_images_launch_uvicorn_through_the_entrypoint",
            "tests/unit/test_component_entrypoint.py::test_component_images_make_the_entrypoint_executable"
        )
    } finally {
        $env:TEMP = $previousTemp
        $env:TMP = $previousTmp
        $env:TMPDIR = $previousTmpdir
        $env:PYTHONUTF8 = $previousPythonUtf8
        Remove-Item -LiteralPath $testTemp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Invoke-External "docker" @(
    "buildx", "build",
    "--platform", $Platform,
    "--load",
    "-f", "runtime/Dockerfile",
    "-t", $runtimeImage,
    "."
)
$runtimeProbe = Join-Path $repoRoot "scripts\runtime_ui_disabled_probe.py"
Invoke-External "docker" @(
    "run", "--rm", "--network", "none",
    "--volume", "${runtimeProbe}:/tmp/runtime_ui_disabled_probe.py:ro",
    "--env", "DATABASE_URL=sqlite:///:memory:",
    "--env", "LITELLM_LOCAL_MODEL_COST_MAP=true",
    "--env", "LITELLM_MASTER_KEY=sk-release-ui-disabled-check",
    "--env", "LITELLM_UI_ENABLED=false",
    "--entrypoint", "python",
    $runtimeImage,
    "/tmp/runtime_ui_disabled_probe.py"
)
Invoke-External "docker" @(
    "buildx", "build",
    "--platform", $Platform,
    "--load",
    "-f", "ui/Dockerfile",
    "-t", $uiImage,
    "."
)
Invoke-External "docker" @(
    "buildx", "build",
    "--platform", $Platform,
    "--load",
    "-f", "migrations/Dockerfile",
    "-t", $migrationsImage,
    "."
)

$images = @($runtimeImage, $uiImage, $migrationsImage)
$imageRecords = @()
foreach ($image in $images) {
    $platformOutput = & docker image inspect --format "{{.Os}}/{{.Architecture}}" $image
    if ($LASTEXITCODE -ne 0) {
        throw "Image inspection failed for $image"
    }

    $actualPlatform = ($platformOutput | Out-String).Trim()
    if ($actualPlatform -ne $Platform) {
        throw "Image $image targets $actualPlatform, expected $Platform"
    }

    $imageId = (& docker image inspect --format "{{.Id}}" $image).Trim()
    $imageRecords += [ordered]@{
        image = $image
        id = $imageId
        platform = $actualPlatform
    }
}

New-Item -ItemType Directory -Force -Path $releaseDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $deploymentDir "nginx") | Out-Null

Invoke-External "docker" @(
    "save",
    "--output", $archivePath,
    $runtimeImage,
    $uiImage,
    $migrationsImage
)

$sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $archivePath).Hash.ToLowerInvariant()
$checksumText = "$sha256  $archiveName`n"
[System.IO.File]::WriteAllText($checksumPath, $checksumText, [System.Text.UTF8Encoding]::new($false))

$manifest = [ordered]@{
    schema = 1
    version = $Version
    git_commit = $commit
    git_dirty = $isDirty
    built_at_utc = (Get-Date).ToUniversalTime().ToString("o")
    platform = $Platform
    images = $imageRecords
    archive = [ordered]@{
        file = $archiveName
        bytes = (Get-Item -LiteralPath $archivePath).Length
        sha256 = $sha256
    }
}
[System.IO.File]::WriteAllText(
    $manifestPath,
    ($manifest | ConvertTo-Json -Depth 6) + [Environment]::NewLine,
    [System.Text.UTF8Encoding]::new($false)
)

Copy-Item -LiteralPath "docker/production/docker-compose.yml" -Destination (Join-Path $deploymentDir "docker-compose.yml")
Copy-Item -LiteralPath "docker/production/compose.env.example" -Destination (Join-Path $deploymentDir "compose.env.example")
Copy-Item -LiteralPath "docker/production/release.env.example" -Destination (Join-Path $deploymentDir "release.env.example")
Copy-Item -LiteralPath "scripts/deploy-production.sh" -Destination (Join-Path $deploymentDir "deploy-production.sh")
Copy-Item -LiteralPath "scripts/first-cutover-production.sh" -Destination (Join-Path $deploymentDir "first-cutover-production.sh")
Copy-Item -LiteralPath "scripts/prepare-production-host.sh" -Destination (Join-Path $deploymentDir "prepare-production-host.sh")
Copy-Item -LiteralPath "scripts/production-host-checks.py" -Destination (Join-Path $deploymentDir "production-host-checks.py")
Copy-Item -LiteralPath "scripts/render-production-config.py" -Destination (Join-Path $deploymentDir "render-production-config.py")
Copy-Item -LiteralPath "docker/production/nginx/componentized.conf.example" -Destination (Join-Path $deploymentDir "nginx/componentized.conf.example")
Copy-Item -LiteralPath "docker/production/prometheus.yml.example" -Destination (Join-Path $deploymentDir "prometheus.yml.example")

if ($Upload) {
    Invoke-External "ssh" @(
        $TargetHost,
        "mkdir -p '$remoteReleaseDir/deployment/nginx'"
    )
    Invoke-External "scp" @(
        $archivePath,
        $checksumPath,
        $manifestPath,
        "${TargetHost}:${remoteReleaseDir}/"
    )
    Invoke-External "scp" @(
        "-r",
        (Join-Path $deploymentDir "*"),
        "${TargetHost}:${remoteReleaseDir}/deployment/"
    )
    Invoke-External "ssh" @(
        $TargetHost,
        "chmod -R go-rwx '$remoteReleaseDir'"
    )
}

Write-Host ""
Write-Host "Release: $Version"
Write-Host "Archive: $archivePath"
Write-Host "SHA256:  $sha256"
if ($Upload) {
    Write-Host "Uploaded to: ${TargetHost}:${remoteReleaseDir}"
    Write-Host "Prepare: $prepareCommand"
    Write-Host "Deploy: $deployCommand"
    Write-Host "First cutover: $firstCutoverCommand"
} else {
    Write-Host "Next: scp -r '$releaseDir' ${TargetHost}:$RemoteReleaseRoot/"
    Write-Host "Prepare: $prepareCommand"
}
