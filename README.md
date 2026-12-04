# llmctl

CLI en Bash y Python para gestionar `llama-server` (modo router), probar capacidades de modelos en lote o por flag, centralizar *skills* (`SKILL.md`) y desplegar el CLI en contenedores/servidores sin colisiones con otros servicios.

## Características

* **Pruebas de modelos por capacidad (`llmctl test`)**:
* Modo automático (`llmctl test <alias>`): consulta metadatos y árbol de archivos en Hugging Face para detectar qué pruebas corresponden al modelo (`embed`, `text`/razonamiento, `vision` con `mmproj`, `tools`) y las ejecuta en lote con resumen de tiempos, `tok/s` y VRAM.
* Ejecución selectiva o completa: `--text`, `--vision`, `--tools`, `--embed`, `--fim` o `--all`.


* **Almacén centralizado de skills (`llmctl skill`)**:
* Centraliza las *skills* en `~/.config/llmctl/skills` (montable por volumen en contenedores).
* `llmctl skill import`: busca *skills* locales existentes (sin fallar si no existen directorios opcionales) y las importa en `~/.config/llmctl/skills`, o avisa si no hay ninguna para descargarla.
* `llmctl skill add <repo>`: descarga vía `npx skills` e importa al almacén centralizado.
* `llmctl skill list`: lista las *skills* disponibles en el almacén centralizado.
* `llmctl skill run <skill> <alias> [--prompt "..."] [--file ruta]`: inyecta el `SKILL.md` y ejecuta contra el endpoint configurado (`127.0.0.1:8080` por defecto).


* **Diagnóstico consciente del entorno (`llmctl doctor`)**: detecta si se ejecuta en el host local o dentro de un contenedor (Docker/Podman), omitiendo comprobaciones del host que no aplican en contenedor.
* **Autocompletado en Zsh**: sugiere subcomandos, flags de `test`, alias de `models.ini` y *skills* centralizadas.
* **Listo para servidor con Docker / Podman**: incluye `Containerfile` y `docker-compose.yml` con `restart: always`, `init: true`, sin puertos expuestos y volúmenes para *skills* y configuración.

## Instalación en local

```bash
cd ~/llmctl
./install.sh --link

```

Si usas Zsh, asegúrate de tener cargado el directorio de completions (`~/llmctl/completions`) y recarga la sesión:

```bash
exec zsh

```

## Uso rápido

### Modelos y pruebas

```bash
llmctl ls
llmctl add -i
llmctl pull <alias>
llmctl test <alias>
llmctl test <alias> --vision --tools
llmctl gpu
llmctl free

```

### Skills centralizadas

```bash
llmctl skill import
llmctl skill list
llmctl skill add <owner/repo>
llmctl skill run code-review <alias> --file bin/llmctl --prompt "Revisa este archivo"

```

### Servicio systemd (en host local)

```bash
llmctl on | off | restart | status | logs
llmctl config
llmctl doctor

```

## Despliegue en servidor (Docker Compose)

En tu portátil de desarrollo no necesitas contenedor para trabajar contra `127.0.0.1:8080`, pero en un servidor puedes dejar `llmctl` activo, aislado y con reinicio automático tras apagado/encendido:

1. Copia el proyecto al servidor y levanta el servicio:

```bash
cd ~/llmctl
sudo systemctl enable --now docker
docker compose up -d --build

```

2. Añade esta función a `~/.zshrc` (o `~/.bashrc`) en el servidor para ejecutar `llmctl` directamente sin escribir `docker compose exec` cada vez:

```bash
llmctl() {
  if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx 'llmctl-cli'; then
    if [ -t 0 ] && [ -t 1 ]; then
      docker exec -it llmctl-cli llmctl "$@"
    else
      docker exec -i llmctl-cli llmctl "$@"
    fi
  else
    command llmctl "$@"
  fi
}

```

### Variables de entorno

* `LLM_API_URL`: endpoint de chat completions (por defecto `[http://127.0.0.1:8080/v1/chat/completions](http://127.0.0.1:8080/v1/chat/completions)` en local o `[http://host.docker.internal:8080/v1/chat/completions](http://host.docker.internal:8080/v1/chat/completions)` en Compose).
* `LLM_INI_PATH`: ruta a `models.ini` (por defecto `~/.config/llama.cpp/models.ini`).
* `HF_TOKEN`: token de Hugging Face opcional para evitar límites de tasa o acceder a repositorios privados.
