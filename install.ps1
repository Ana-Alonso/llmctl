# One-command Windows installer for llmctl (PowerShell)
# Usage:
#   irm https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.ps1 | iex
#   .\install.ps1 -Uninstall

param(
    [switch]$Uninstall,
    [string]$RepoUrl = "https://github.com/Ana-Alonso/llmctl.git"
)

$ErrorActionPreference = "Stop"

$LocalBin = Join-Path $HOME ".local\bin"
$CargoBin = Join-Path $HOME ".cargo\bin"
$VenvDir = Join-Path ($env:LOCALAPPDATA) "llmctl\venv"
$env:Path = "$LocalBin;$CargoBin;$env:Path"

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
    if (Test-Path $VenvDir) {
        Remove-Item -Recurse -Force $VenvDir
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

function Try-BootstrapUv {
    if ($env:LLMCTL_NO_AUTO_UV -eq "1") {
        return $false
    }
    Write-Host "No se encontro 'uv' ni 'pipx'. Instalando 'uv' automaticamente..."
    try {
        irm https://astral.sh/uv/install.ps1 | iex
        $env:Path = "$LocalBin;$CargoBin;$env:Path"
        return [bool](Get-Command uv -ErrorAction SilentlyContinue)
    } catch {
        return $false
    }
}

Write-Host "Instalando llmctl desde $Target..."

if (Get-Command uv -ErrorAction SilentlyContinue) {
    uv tool install --force $Target
} elseif (Get-Command pipx -ErrorAction SilentlyContinue) {
    pipx install --force $Target
} elseif (Try-BootstrapUv) {
    uv tool install --force $Target
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    py -3 -m venv $VenvDir
    & (Join-Path $VenvDir "Scripts\pip.exe") install --upgrade $Target
    $env:Path = "$(Join-Path $VenvDir 'Scripts');$env:Path"
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    python -m venv $VenvDir
    & (Join-Path $VenvDir "Scripts\pip.exe") install --upgrade $Target
    $env:Path = "$(Join-Path $VenvDir 'Scripts');$env:Path"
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
