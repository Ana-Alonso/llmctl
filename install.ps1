# One-command Windows installer for llmctl (PowerShell)
# Usage:
#   irm https://raw.githubusercontent.com/Ana-Alonso/llmctl/main/install.ps1 | iex
#   .\install.ps1 -Uninstall

param(
    [switch]$Uninstall,
    [switch]$KeepOllama,
    [switch]$StopOllama,
    [switch]$NoServer,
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

function Add-UserPathDir([string]$DirPath) {
    $env:Path = "$DirPath;$env:Path"
    try {
        $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
        if (-not $userPath) { $userPath = "" }
        $entries = $userPath -split ";" | Where-Object { $_ -and $_.Trim() -ne "" }
        if ($entries -notcontains $DirPath) {
            $newPath = if ($userPath) { "$DirPath;$userPath" } else { $DirPath }
            [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
        }
    } catch {
        # Best-effort persistence for restricted shells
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
    Add-UserPathDir (Join-Path $VenvDir "Scripts")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    python -m venv $VenvDir
    & (Join-Path $VenvDir "Scripts\pip.exe") install --upgrade $Target
    Add-UserPathDir (Join-Path $VenvDir "Scripts")
} else {
    Write-Error "Se requiere 'uv', 'pipx' o Python >= 3.11 instalado. Instala uv con: irm https://astral.sh/uv/install.ps1 | iex"
    exit 1
}

Write-Host ""
Write-Host "Instalacion completada."
if (Get-Command llmctl -ErrorAction SilentlyContinue) {
    llmctl --version
    if (($StopOllama -or $env:LLMCTL_STOP_OLLAMA -eq "1") -and -not $KeepOllama) {
        $ollamaSvc = Get-Service -Name "Ollama*" -ErrorAction SilentlyContinue
        if ($ollamaSvc) {
            Write-Host "Ollama detectado. Deteniendo y deshabilitando para evitar conflictos con llama-server..."
            try {
                Stop-Service -Name $ollamaSvc.Name -Force -ErrorAction SilentlyContinue
                Set-Service -Name $ollamaSvc.Name -StartupType Disabled -ErrorAction SilentlyContinue
            } catch {}
        }
        $ollamaProc = Get-Process -Name "ollama*" -ErrorAction SilentlyContinue
        if ($ollamaProc) {
            Write-Host "Deteniendo proceso activo de Ollama..."
            Stop-Process -Name "ollama*" -Force -ErrorAction SilentlyContinue
        }
    }
    if (-not $NoServer -and $env:LLMCTL_SKIP_SERVER -ne "1") {
        $StateBin = Join-Path ($env:LOCALAPPDATA) "llmctl\bin\llama.cpp\current\llama-server.exe"
        if (-not (Get-Command llama-server -ErrorAction SilentlyContinue) -and -not (Test-Path $StateBin)) {
            Write-Host "Instalando binario oficial de llama-server (ggml-org/llama.cpp) adaptado a tu hardware..."
            try { llmctl server install } catch { Write-Warning "No se pudo instalar llama-server; ejecuta: llmctl server install" }
        }
        try { llmctl on } catch { Write-Warning "No se pudo arrancar llama-server; revisa con: llmctl doctor" }
    }
    llmctl doctor
    Write-Host ""
    Write-Host "Desinstalar en cualquier momento con: llmctl uninstall"
    Write-Host "Activa el autocompletado en PowerShell anadiendo a tu `$PROFILE:"
    Write-Host "  llmctl completion powershell | Out-String | Invoke-Expression"
} else {
    Write-Host "Reinicia tu terminal PowerShell para cargar PATH y ejecuta: llmctl server install && llmctl on"
}
