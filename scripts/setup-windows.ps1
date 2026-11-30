# Installs the development tools for the "paroles" project on Windows 10/11.
# Usage (PowerShell, normal user):  powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1
# Safe to run several times: already installed tools are skipped.

$ErrorActionPreference = "Continue"

$packages = @(
    @{ Id = "Git.Git";                    Cmd = "git" },
    @{ Id = "Docker.DockerDesktop";       Cmd = "docker" },
    @{ Id = "Microsoft.VisualStudioCode"; Cmd = "code" },
    @{ Id = "astral-sh.uv";               Cmd = "uv" },
    @{ Id = "OpenJS.NodeJS.LTS";          Cmd = "node" },
    @{ Id = "jqlang.jq";                  Cmd = "jq" },
    @{ Id = "ezwinports.make";            Cmd = "make" }
)

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    Write-Host "winget not found. Install 'App Installer' from the Microsoft Store, then rerun." -ForegroundColor Red
    exit 1
}

foreach ($p in $packages) {
    if (Get-Command $p.Cmd -ErrorAction SilentlyContinue) {
        Write-Host "[ok]      $($p.Cmd) already installed" -ForegroundColor Green
    } else {
        Write-Host "[install] $($p.Id) ..." -ForegroundColor Yellow
        winget install --id $p.Id -e --accept-source-agreements --accept-package-agreements
        if ($LASTEXITCODE -ne 0) {
            Write-Host "          could not install $($p.Id). Try: winget search $($p.Cmd)" -ForegroundColor Red
        }
    }
}

# Claude Code (native installer)
if (Get-Command claude -ErrorAction SilentlyContinue) {
    Write-Host "[ok]      claude already installed" -ForegroundColor Green
} else {
    Write-Host "[install] Claude Code ..." -ForegroundColor Yellow
    Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression
}

# Refresh PATH for this session
$env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")

# pnpm via corepack (falls back to npm)
if (-not (Get-Command pnpm -ErrorAction SilentlyContinue)) {
    corepack enable 2>$null
    if (-not (Get-Command pnpm -ErrorAction SilentlyContinue)) { npm install -g pnpm }
}

# Python 3.13 managed by uv
if (Get-Command uv -ErrorAction SilentlyContinue) { uv python install 3.13 }

# Git settings for this project style
if (Get-Command git -ErrorAction SilentlyContinue) {
    git config --global core.autocrlf false
    git config --global core.longpaths true
    git config --global init.defaultBranch main
}

Write-Host ""
Write-Host "Done. CLOSE and REOPEN VS Code / terminals so PATH updates apply." -ForegroundColor Cyan
Write-Host "Then start Docker Desktop once, open the project in VS Code and run in the Git Bash terminal:" -ForegroundColor Cyan
Write-Host "    bash scripts/check-env.sh" -ForegroundColor Cyan
Write-Host "If you have not done it yet: git config --global user.name ""Your Name""; git config --global user.email you@example.com" -ForegroundColor Cyan
