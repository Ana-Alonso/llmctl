# One-command Windows installer for llmctl (PowerShell)
# Usage:
#   irm https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.ps1 | iex
#   .\install.ps1 -Uninstall

param(
    [switch]$Uninstall,
    [string]$RepoUrl = "https://github.com/Ana-Alonso/llmctl.git"
)

$ErrorActionPreference = "Stop"

if ($Uninstall) {
    Write-Host "Desinstalando llmctl..."
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        uv tool uninstall llmctl-cli 2>$null
        uv tool uninstall llmctl 2>$null
    }
    if (Get-Command pipx -ErrorAction SilentlyContinue) {
        pipx uninstall llmctl-cli 2>$null
        pipx uninstall llmctl 2>$null
    }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        py -3 -m pip uninstall -y llmctl-cli llmctl 2>$null
    } elseif (Get-Command python -ErrorAction SilentlyContinue) {
        python -m pip uninstall -y llmctl-cli llmctl 2>$null
    }
    Write-Host "llmctl desinstalado (models.ini, config.toml y cache intactos)."
    exit 0
}

$Target = "llmctl-cli"
if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "pyproject.toml"))) {
    $Target = $PSScriptRoot
}

Write-Host "Instalando llmctl desde $Target..."

if (Get-Command uv -ErrorAction SilentlyContinue) {
    uv tool install --force $Target
} elseif (Get-Command pipx -ErrorAction SilentlyContinue) {
    pipx install --force $Target
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    py -3 -m pip install --user --upgrade $Target
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    python -m pip install --user --upgrade $Target
} else {
    Write-Error "Se requiere 'uv', 'pipx' o Python >= 3.11 instalado. Instala uv con: irm https://astral.sh/uv/install.ps1 | iex"
    exit 1
}

Write-Host ""
Write-Host "Instalacion completada."
if (Get-Command llmctl -ErrorAction SilentlyContinue) {
    llmctl --version
    llmctl doctor
    Write-Host ""
    Write-Host "Activa el autocompletado en PowerShell anadiendo a tu `$PROFILE:"
    Write-Host "  llmctl completion powershell | Out-String | Invoke-Expression"
} else {
    Write-Host "Reinicia tu terminal PowerShell para cargar PATH y ejecuta: llmctl doctor"
}
