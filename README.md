# llmctl

Gestor CLI en Bash y Python para administrar modelos GGUF, presets del router de `llama-server` y el servicio `systemd --user` en equipos Linux locales (con soporte para GPU NVIDIA vía `nvidia-smi` y memoria del host).

## Requisitos

- `bash`, `python3`, `curl`
- `llama-server` (`llama.cpp`) y archivo de configuración `~/.config/llama.cpp/models.ini`
- `systemd --user` para gestionar el ciclo de vida del servicio (`on`, `off`, `restart`, `status`, `logs`, `free`)
- Opcional: `nvidia-smi` para consultar VRAM y ajustar sugerencias de descarga/carga

## Instalación nativa

### 1. Instalar desde la release `v0.1.0` (RPM en Fedora, sin clonar el repo)

Descarga `llmctl-0.1.0-1.fc44.noarch.rpm` desde la pestaña **Releases** de GitHub (`v0.1.0`) y, desde la carpeta donde se haya descargado (por ejemplo `~/Descargas`), instálalo con `dnf`:

```bash
cd ~/Descargas
sudo dnf install ./llmctl-0.1.0-1.fc44.noarch.rpm
```

Si compilaste el paquete en local desde el repositorio:

```bash
~/llmctl/packaging/build.sh
sudo dnf install ~/llmctl/packaging/dist/llmctl-0.1.0-1.fc44.noarch.rpm
```

### 2. Instalar desde el repositorio con `install.sh`

```bash
git clone [https://github.com/Ana-Alonso/llmctl.git](https://github.com/Ana-Alonso/llmctl.git) ~/llmctl
cd ~/llmctl
./install.sh
```

Opciones de `install.sh`:
- `./install.sh` — Copia binarios a `~/.local/bin`, autocompletado Zsh a `~/.zsh/completions/_llmctl` y crea `~/.config/llama.cpp/models.ini` si no existe.
- `./install.sh --link` — Crea enlaces simbólicos en lugar de copiar archivos.
- `./install.sh --uninstall` — Elimina binarios y autocompletado (conserva `models.ini` y caché).

## Verificación tras instalar

```bash
llmctl --help
llmctl doctor
llmctl status
```

## Comandos principales

- **Modelos:** `llmctl add [repo]`, `llmctl rm [alias] [--purge]`, `llmctl ls`, `llmctl pull <alias>`, `llmctl clean`
- **Pruebas y hardware:** `llmctl test <alias>`, `llmctl gpu`, `llmctl doctor`, `llmctl free`
- **Servicio (`systemd --user`):** `llmctl on`, `llmctl off`, `llmctl restart`, `llmctl status`, `llmctl logs`, `llmctl config`
- **Interactivo y ayuda:** `llmctl -i` / `--interactive`, `llmctl -h` / `--help`

## Uso con Cline

`llmctl` gestiona `llama-server` y los presets de `~/.config/llama.cpp/models.ini`, por lo que puedes conectar **Cline** al endpoint local del servidor:

1. Inicia el servicio y comprueba su estado:

```bash
llmctl on
llmctl status
```

2. En los ajustes de proveedor de **Cline**, selecciona un proveedor compatible con API local/OpenAI (`OpenAI Compatible` o similar según tu versión de Cline) y apunta la **Base URL** a tu instancia de `llama-server` (por ejemplo `http://127.0.0.1:8080/v1`, ajustando host y puerto según tu configuración de `systemd`).
3. Indica el nombre o alias del modelo configurado en `~/.config/llama.cpp/models.ini` (por ejemplo `qwen3-coder-30b` o `qwen3.6-35b-vision`) y prueba la conexión desde el chat de Cline.

## Estructura del repositorio

```text
llmctl/
├── bin/
│   ├── llmctl          # CLI principal y gestión de servicio/VRAM
│   ├── llmctl-hf       # Búsqueda y alta de modelos desde Hugging Face
│   └── llmctl-rm       # Eliminación de presets y limpieza de caché
├── completions/
│   └── _llmctl         # Autocompletado para Zsh
├── systemd/
│   └── llama-server.service
├── packaging/
│   ├── build.sh        # Construcción de artefactos de empaquetado
│   └── rpm/llmctl.spec
└── install.sh
```