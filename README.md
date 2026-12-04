```markdown
# llmctl

Gestor CLI en Bash y Python para administrar modelos GGUF, presets del router de `llama-server` y el servicio `systemd --user` en equipos Linux locales (con soporte para GPU NVIDIA vía `nvidia-smi` y memoria del host).

## Requisitos

- `bash`, `python3`, `curl`
- `llama-server` (`llama.cpp`) y archivo de configuración `~/.config/llama.cpp/models.ini`
- `systemd --user` para gestionar el ciclo de vida del servicio (`on`, `off`, `restart`, `status`, `logs`, `free`)
- Opcional: `nvidia-smi` para consultar VRAM y ajustar sugerencias de descarga/carga

## Instalación nativa

### Desde el repositorio (`install.sh`)

```bash
git clone [https://github.com/Ana-Alonso/llmctl.git](https://github.com/Ana-Alonso/llmctl.git) ~/llmctl
cd ~/llmctl
./install.sh

```

Opciones de `install.sh`:

* `./install.sh` — Copia binarios a `~/.local/bin`, autocompletado Zsh a `~/.zsh/completions/_llmctl` y crea `~/.config/llama.cpp/models.ini` si no existe.
* `./install.sh --link` — Crea enlaces simbólicos en lugar de copiar archivos.
* `./install.sh --uninstall` — Elimina binarios y autocompletado (conserva `models.ini` y caché).

### Empaquetado (`.rpm` y `.deb`)

Genera los paquetes desde el repositorio con:

```bash
~/llmctl/packaging/build.sh

```

* **Fedora / RPM:** `sudo dnf install ./packaging/dist/llmctl-0.1.0-1.fc44.noarch.rpm`
* **Debian / Ubuntu (`.deb`):** `sudo apt install ./packaging/dist/llmctl_0.1.0_all.deb`

## Comandos principales

* **Modelos:** `llmctl add [repo]`, `llmctl rm [alias] [--purge]`, `llmctl ls`, `llmctl pull <alias>`, `llmctl clean`
* **Pruebas y hardware:** `llmctl test <alias>`, `llmctl gpu`, `llmctl doctor`, `llmctl free`
* **Servicio (`systemd --user`):** `llmctl on`, `llmctl off`, `llmctl restart`, `llmctl status`, `llmctl logs`, `llmctl config`
* **Interactivo y ayuda:** `llmctl -i` / `--interactive`, `llmctl -h` / `--help`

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
│   ├── build.sh        # Construcción de artefactos .rpm y .deb
│   ├── rpm/llmctl.spec
│   └── deb/DEBIAN/control
└── install.sh

```

```

*Verificación:* Puedes escribirlo directamente a `~/llmctl/README.md` pegando el bloque anterior entre delimitadores `EOF` y comprobar con `cat ~/llmctl/README.md`.

<ElicitationsGroup message="¿Qué hacemos a continuación con el repositorio?">
  <Elicitation label="Añadir packaging/dist/ a .gitignore y hacer commit" query="Dame los comandos para ignorar packaging/dist/, añadir README.md y hacer el primer commit en main."/>
  <Elicitation label="Instalar el RPM con dnf y probar llmctl" query="Dame los comandos para instalar el .rpm generado en Fedora con dnf y verificar llmctl."/>
  <Elicitation label="Revisar systemd/llama-server.service" query="Revisa ~/llmctl/systemd/llama-server.service y dime cómo dejarlo listo para systemctl --user."/>
</ElicitationsGroup>

```
