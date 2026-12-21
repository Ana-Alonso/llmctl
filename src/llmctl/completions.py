"""Shell completion generators for Bash, Zsh, Fish, and PowerShell."""

from __future__ import annotations

SUBCOMMANDS: list[tuple[str, str]] = [
    ("get", "Todo en uno: inspect + ajuste hardware + add + tune + pull"),
    ("add", "Añadir o buscar modelos GGUF en Hugging Face"),
    ("set", "Modificar o quitar opciones de un preset en models.ini"),
    ("show", "Ver todas las opciones y archivo GGUF de un preset"),
    ("clone", "Duplicar un preset en models.ini con overrides opcionales"),
    ("inspect", "Leer metadatos GGUF y estimar VRAM + KV cache real"),
    ("tune", "Calcular y aplicar ajustes óptimos para tu GPU/RAM"),
    ("validate", "Auditar models.ini (flags de router, typos, rutas y OOM)"),
    ("cmd", "Generar comando de shell en lenguaje natural"),
    ("history", "Consultar historial local SQLite de chats y benchmarks"),
    ("rm", "Eliminar un preset y opcionalmente su caché"),
    ("ls", "Listar presets configurados y tamaño de caché"),
    ("ps", "Ver modelos cargados y disponibles en el router"),
    ("load", "Cargar un modelo concreto en VRAM"),
    ("unload", "Descargar un modelo concreto (o todos con --all) de la VRAM"),
    ("pull", "Pre-descargar y cargar un modelo vía llama-server"),
    ("clean", "Detectar y limpiar modelos huérfanos en caché"),
    ("chat", "Chatear en terminal con streaming SSE y soporte de pipes"),
    ("code", "Agente CLI de workspace sobre archivos y comandos locales"),
    ("research", "Deep Research multimodal con baremo académico y export .md/.docx"),
    ("web", "Abrir Web UI local estilo Gemini para Chat y Deep Research"),
    ("bench", "Comparar rendimiento (TTFT y tok/s) entre modelos"),
    ("test", "Probar capacidades y velocidad de un modelo"),
    ("gpu", "Mostrar uso de VRAM/Metal/Vulkan, CPU y RAM"),
    ("top", "Panel en vivo de VRAM, RAM, CPU y modelos cargados"),
    ("import", "Importar modelos GGUF sin duplicar espacio (ej: ollama)"),
    ("scan", "Escanear una carpeta local buscando modelos .gguf"),
    ("doctor", "Comprobar dependencias, hardware, perfil y servicio"),
    ("free", "Descargar modelo activo de la VRAM"),
    ("on", "Iniciar llama-server"),
    ("off", "Detener llama-server"),
    ("restart", "Reiniciar llama-server"),
    ("status", "Ver estado del servicio y del endpoint"),
    ("logs", "Mostrar logs de llama-server"),
    ("config", "Abrir o inspeccionar models.ini / config.toml (--set-homelab)"),
    ("tunnel", "Abrir túnel SSH seguro hacia el servidor homelab"),
    ("ssh", "Ver conexiones y túneles SSH abiertos y cerrarlos por PID o destino"),
    ("node", "Modo híbrido: gestionar nodos de inferencia o abrir puente SSH"),
    ("push", "Comprobar hardware remoto y enviar un modelo .gguf al servidor"),
    ("data", "Control total de tus datos: info, exportar ZIP, importar o purgar"),
    ("learn", "Guardar un recuerdo en tu memoria personal"),
    ("memory", "Gestionar memoria del usuario (ls, add, rm, clear, on, off)"),
    ("rag", "Gestionar índice RAG híbrido local (stats, reindex, search)"),
    ("project", "Gestionar proyectos aislados (ls, create, show, edit, rm)"),
    ("mcp", "Gestionar conectores MCP (ls, catalog, add, connect, on, off, rm)"),
    ("schedule", "Gestionar tareas programadas (ls, add, run, runs, on, off, rm)"),
    ("user", "Gestionar usuarios locales, cambio activo, renombrado y compartición"),
    ("slash", "Gestionar comandos personalizados / para Chat y Web UI"),
    ("notify", "Configurar y probar avisos por Telegram o Discord"),
    ("profile", "Gestionar perfiles locales y remotos (con API key)"),
    ("server", "Instalar o actualizar binarios oficiales de llama.cpp"),
    ("service", "Instalar, desinstalar o inspeccionar el backend de servicio"),
    ("skill", "Gestionar, importar y ejecutar skills centralizadas"),
    ("update", "Comprobar o instalar actualizaciones de llmctl (local y nodos SSH)"),
    ("uninstall", "Desinstalar llmctl y opcionalmente purgar datos locales"),
    ("env", "Exportar variables OPENAI_BASE_URL / OPENAI_API_KEY para tu shell"),
    ("integrate", "Generar config para opencode, continue, cline, aider, zed, claude-code"),
    ("init", "Asistente interactivo de configuración inicial"),
    ("completion", "Generar autocompletado para bash, zsh, fish o powershell"),
    ("help", "Mostrar ayuda agrupada de comandos"),
]

TEST_FLAGS = ["--text", "--vision", "--tools", "--embed", "--fim", "--all"]
SKILL_SUBCOMMANDS = ["add", "import", "list", "rm", "run"]
SERVICE_SUBCOMMANDS = ["install", "uninstall", "info"]
PROFILE_SUBCOMMANDS = ["list", "set", "use", "rm"]
SERVER_SUBCOMMANDS = ["install", "update", "info"]
USER_SUBCOMMANDS = [
    "ls",
    "whoami",
    "add",
    "use",
    "switch",
    "rename",
    "edit",
    "sharing",
    "space",
    "rm",
]
NODE_SUBCOMMANDS = [
    "ls",
    "add",
    "edit",
    "test",
    "connect",
    "on",
    "off",
    "rm",
    "bridge",
    "invite",
    "connect-info",
    "pair",
    "status",
    "central",
    "info",
    "link",
    "unlink",
    "transfer-data",
]
MEMORY_SUBCOMMANDS = ["ls", "add", "rm", "clear", "on", "off"]
PROJECT_SUBCOMMANDS = ["ls", "create", "show", "edit", "rm"]
MCP_SUBCOMMANDS = ["ls", "catalog", "add", "add-path", "connect", "on", "off", "rm"]
SCHEDULE_SUBCOMMANDS = ["ls", "add", "edit", "run", "runs", "clear-runs", "on", "off", "rm"]
RAG_SUBCOMMANDS = ["stats", "reindex", "search"]
DATA_SUBCOMMANDS = ["info", "export", "import", "purge"]
SSH_SUBCOMMANDS = ["ls", "close"]
SLASH_SUBCOMMANDS = ["ls", "add", "rm"]
SHELLS = ["bash", "zsh", "fish", "powershell"]


def generate_bash() -> str:
    cmds = " ".join(name for name, _ in SUBCOMMANDS)
    test_flags = " ".join(TEST_FLAGS)
    skill_cmds = " ".join(SKILL_SUBCOMMANDS)
    service_cmds = " ".join(SERVICE_SUBCOMMANDS)
    profile_cmds = " ".join(PROFILE_SUBCOMMANDS)
    server_cmds = " ".join(SERVER_SUBCOMMANDS)
    user_cmds = " ".join(USER_SUBCOMMANDS)
    node_cmds = " ".join(NODE_SUBCOMMANDS)
    memory_cmds = " ".join(MEMORY_SUBCOMMANDS)
    project_cmds = " ".join(PROJECT_SUBCOMMANDS)
    mcp_cmds = " ".join(MCP_SUBCOMMANDS)
    schedule_cmds = " ".join(SCHEDULE_SUBCOMMANDS)
    rag_cmds = " ".join(RAG_SUBCOMMANDS)
    data_cmds = " ".join(DATA_SUBCOMMANDS)
    ssh_cmds = " ".join(SSH_SUBCOMMANDS)
    slash_cmds = " ".join(SLASH_SUBCOMMANDS)
    shells = " ".join(SHELLS)
    return f"""# Bash completion for llmctl
_llmctl_aliases() {{
    llmctl ls --names-only 2>/dev/null
}}

_llmctl_skills() {{
    llmctl skill list --names-only 2>/dev/null
}}

_llmctl_complete() {{
    local cur prev cmd
    COMPREPLY=()
    cur="${{COMP_WORDS[COMP_CWORD]}}"
    prev="${{COMP_WORDS[COMP_CWORD-1]}}"
    cmd="${{COMP_WORDS[1]}}"

    if [[ $COMP_CWORD -eq 1 ]]; then
        COMPREPLY=( $(compgen -W "{cmds} --help --version --interactive --json" -- "$cur") )
        return 0
    fi

    case "$cmd" in
        rm|borrar|pull|load|set|show|clone|inspect|tune|chat|code|research|bench)
            COMPREPLY=( $(compgen -W "$(_llmctl_aliases)" -- "$cur") )
            ;;
        unload)
            COMPREPLY=( $(compgen -W "$(_llmctl_aliases) --all" -- "$cur") )
            ;;
        test)
            if [[ $COMP_CWORD -eq 2 ]]; then
                COMPREPLY=( $(compgen -W "$(_llmctl_aliases)" -- "$cur") )
            else
                COMPREPLY=( $(compgen -W "{test_flags}" -- "$cur") )
            fi
            ;;
        skill)
            if [[ $COMP_CWORD -eq 2 ]]; then
                COMPREPLY=( $(compgen -W "{skill_cmds}" -- "$cur") )
            elif [[ $COMP_CWORD -eq 3 && ( "${{COMP_WORDS[2]}}" == "run" || "${{COMP_WORDS[2]}}" == "rm" ) ]]; then
                COMPREPLY=( $(compgen -W "$(_llmctl_skills)" -- "$cur") )
            elif [[ $COMP_CWORD -eq 4 && "${{COMP_WORDS[2]}}" == "run" ]]; then
                COMPREPLY=( $(compgen -W "$(_llmctl_aliases)" -- "$cur") )
            fi
            ;;
        service)
            COMPREPLY=( $(compgen -W "{service_cmds}" -- "$cur") )
            ;;
        profile)
            COMPREPLY=( $(compgen -W "{profile_cmds}" -- "$cur") )
            ;;
        server)
            COMPREPLY=( $(compgen -W "{server_cmds}" -- "$cur") )
            ;;
        user)
            COMPREPLY=( $(compgen -W "{user_cmds}" -- "$cur") )
            ;;
        node)
            COMPREPLY=( $(compgen -W "{node_cmds}" -- "$cur") )
            ;;
        memory)
            COMPREPLY=( $(compgen -W "{memory_cmds}" -- "$cur") )
            ;;
        project)
            COMPREPLY=( $(compgen -W "{project_cmds}" -- "$cur") )
            ;;
        mcp)
            COMPREPLY=( $(compgen -W "{mcp_cmds}" -- "$cur") )
            ;;
        schedule)
            COMPREPLY=( $(compgen -W "{schedule_cmds}" -- "$cur") )
            ;;
        rag)
            COMPREPLY=( $(compgen -W "{rag_cmds}" -- "$cur") )
            ;;
        data)
            COMPREPLY=( $(compgen -W "{data_cmds}" -- "$cur") )
            ;;
        ssh)
            COMPREPLY=( $(compgen -W "{ssh_cmds}" -- "$cur") )
            ;;
        slash)
            COMPREPLY=( $(compgen -W "{slash_cmds}" -- "$cur") )
            ;;
        completion)
            COMPREPLY=( $(compgen -W "{shells}" -- "$cur") )
            ;;
    esac
}}

complete -F _llmctl_complete llmctl
"""


def generate_zsh() -> str:
    entries = "\n".join(f"        '{name}:{desc}'" for name, desc in SUBCOMMANDS)
    return f"""#compdef llmctl

_llmctl_aliases() {{
  local -a aliases
  aliases=(${{(f)"$(llmctl ls --names-only 2>/dev/null)"}})
  (( ${{#aliases}} )) && _describe 'modelo' aliases
}}

_llmctl_skills() {{
  local -a skills
  skills=(${{(f)"$(llmctl skill list --names-only 2>/dev/null)"}})
  (( ${{#skills}} )) && _describe 'skill' skills
}}

_llmctl() {{
  local curcontext="$curcontext" state line
  typeset -A opt_args

  _arguments -C \\
    '1:comando:->cmds' \\
    '*::arg:->args'

  case "$state" in
    cmds)
      local -a subcmds
      subcmds=(
{entries}
      )
      _describe 'subcomando' subcmds
      ;;
    args)
      case "$line[1]" in
        rm|borrar|pull|load|unload|set|show|clone|inspect|tune|chat|code|research|bench)
          (( CURRENT == 2 )) && _llmctl_aliases
          ;;
        test)
          if (( CURRENT == 2 )); then
            _llmctl_aliases
          else
            local -a flags
            flags=(
              '--text:Probar generación de texto o razonamiento'
              '--vision:Probar visión con imagen y mmproj'
              '--tools:Probar tool calling / function calling'
              '--embed:Probar embeddings en /v1/embeddings'
              '--fim:Probar autocompletado en /infill'
              '--all:Ejecutar toda la batería de tests'
            )
            _describe 'flag' flags
          fi
          ;;
        skill)
          if (( CURRENT == 2 )); then
            local -a s_cmds
            s_cmds=(
              'add:Instalar skill desde GitHub o ruta local'
              'import:Importar skills locales al almacén central'
              'list:Listar skills instaladas'
              'rm:Eliminar una skill instalada'
              'run:Ejecutar una skill contra el servidor LLM'
            )
            _describe 'acción' s_cmds
          elif (( CURRENT == 3 )) && [[ "$line[2]" == "run" || "$line[2]" == "rm" ]]; then
            _llmctl_skills
          elif (( CURRENT == 4 )) && [[ "$line[2]" == "run" ]]; then
            _llmctl_aliases
          fi
          ;;
        service)
          local -a svc_cmds
          svc_cmds=(
            'install:Instalar definición de servicio del SO'
            'uninstall:Eliminar definición de servicio del SO'
            'info:Mostrar detalles del backend activo'
          )
          _describe 'servicio' svc_cmds
          ;;
        profile)
          local -a prof_cmds
          prof_cmds=(
            'list:Listar perfiles configurados'
            'set:Crear o actualizar un perfil'
            'use:Activar un perfil'
            'rm:Eliminar un perfil'
          )
          _describe 'perfil' prof_cmds
          ;;
        server)
          local -a srv_cmds
          srv_cmds=(
            'install:Descargar e instalar binario oficial de llama.cpp'
            'update:Actualizar llama-server a la última release'
            'info:Ver binario detectado y gestionado'
          )
          _describe 'servidor' srv_cmds
          ;;
        user)
          local -a user_cmds
          user_cmds=({" ".join(f"'{c}'" for c in USER_SUBCOMMANDS)})
          _describe 'usuario' user_cmds
          ;;
        node)
          local -a node_cmds
          node_cmds=({" ".join(f"'{c}'" for c in NODE_SUBCOMMANDS)})
          _describe 'nodo' node_cmds
          ;;
        memory)
          local -a mem_cmds
          mem_cmds=({" ".join(f"'{c}'" for c in MEMORY_SUBCOMMANDS)})
          _describe 'memoria' mem_cmds
          ;;
        project)
          local -a proj_cmds
          proj_cmds=({" ".join(f"'{c}'" for c in PROJECT_SUBCOMMANDS)})
          _describe 'proyecto' proj_cmds
          ;;
        mcp)
          local -a mcp_cmds
          mcp_cmds=({" ".join(f"'{c}'" for c in MCP_SUBCOMMANDS)})
          _describe 'mcp' mcp_cmds
          ;;
        schedule)
          local -a sched_cmds
          sched_cmds=({" ".join(f"'{c}'" for c in SCHEDULE_SUBCOMMANDS)})
          _describe 'tarea' sched_cmds
          ;;
        rag)
          local -a rag_cmds
          rag_cmds=({" ".join(f"'{c}'" for c in RAG_SUBCOMMANDS)})
          _describe 'rag' rag_cmds
          ;;
        data)
          local -a data_cmds
          data_cmds=({" ".join(f"'{c}'" for c in DATA_SUBCOMMANDS)})
          _describe 'datos' data_cmds
          ;;
        ssh)
          local -a ssh_cmds
          ssh_cmds=({" ".join(f"'{c}'" for c in SSH_SUBCOMMANDS)})
          _describe 'ssh' ssh_cmds
          ;;
        slash)
          local -a slash_cmds
          slash_cmds=({" ".join(f"'{c}'" for c in SLASH_SUBCOMMANDS)})
          _describe 'slash' slash_cmds
          ;;
        completion)
          local -a shells
          shells=('bash' 'zsh' 'fish' 'powershell')
          _describe 'shell' shells
          ;;
      esac
      ;;
  esac
}}

_llmctl "$@"
"""


def generate_fish() -> str:
    lines = ["# Fish completion for llmctl"]
    for name, desc in SUBCOMMANDS:
        escaped = desc.replace("'", "\\'")
        lines.append(f"complete -c llmctl -n '__fish_use_subcommand' -a '{name}' -d '{escaped}'")
    lines.extend(
        [
            "complete -c llmctl -n '__fish_seen_subcommand_from rm pull load unload test set chat code research bench' -a '(llmctl ls --names-only 2>/dev/null)'",
            "complete -c llmctl -n '__fish_seen_subcommand_from unload' -l all -d 'Descargar todos los modelos de VRAM'",
            "complete -c llmctl -n '__fish_seen_subcommand_from test' -l text -d 'Test de texto'",
            "complete -c llmctl -n '__fish_seen_subcommand_from test' -l vision -d 'Test de visión'",
            "complete -c llmctl -n '__fish_seen_subcommand_from test' -l tools -d 'Test de tools'",
            "complete -c llmctl -n '__fish_seen_subcommand_from test' -l embed -d 'Test de embeddings'",
            "complete -c llmctl -n '__fish_seen_subcommand_from test' -l fim -d 'Test FIM /infill'",
            "complete -c llmctl -n '__fish_seen_subcommand_from test' -l all -d 'Todos los tests'",
            "complete -c llmctl -n '__fish_seen_subcommand_from skill' -a 'add import list rm run'",
            "complete -c llmctl -n '__fish_seen_subcommand_from service' -a 'install uninstall info'",
            "complete -c llmctl -n '__fish_seen_subcommand_from profile' -a 'list set use rm'",
            "complete -c llmctl -n '__fish_seen_subcommand_from server' -a 'install update info'",
            f"complete -c llmctl -n '__fish_seen_subcommand_from user' -a '{' '.join(USER_SUBCOMMANDS)}'",
            f"complete -c llmctl -n '__fish_seen_subcommand_from node' -a '{' '.join(NODE_SUBCOMMANDS)}'",
            f"complete -c llmctl -n '__fish_seen_subcommand_from memory' -a '{' '.join(MEMORY_SUBCOMMANDS)}'",
            f"complete -c llmctl -n '__fish_seen_subcommand_from project' -a '{' '.join(PROJECT_SUBCOMMANDS)}'",
            f"complete -c llmctl -n '__fish_seen_subcommand_from mcp' -a '{' '.join(MCP_SUBCOMMANDS)}'",
            f"complete -c llmctl -n '__fish_seen_subcommand_from schedule' -a '{' '.join(SCHEDULE_SUBCOMMANDS)}'",
            f"complete -c llmctl -n '__fish_seen_subcommand_from rag' -a '{' '.join(RAG_SUBCOMMANDS)}'",
            f"complete -c llmctl -n '__fish_seen_subcommand_from data' -a '{' '.join(DATA_SUBCOMMANDS)}'",
            f"complete -c llmctl -n '__fish_seen_subcommand_from ssh' -a '{' '.join(SSH_SUBCOMMANDS)}'",
            f"complete -c llmctl -n '__fish_seen_subcommand_from slash' -a '{' '.join(SLASH_SUBCOMMANDS)}'",
            "complete -c llmctl -n '__fish_seen_subcommand_from completion' -a 'bash zsh fish powershell'",
        ]
    )
    return "\n".join(lines) + "\n"


def generate_powershell() -> str:
    cmds_ps = ", ".join(f"'{name}'" for name, _ in SUBCOMMANDS)
    test_flags_ps = ", ".join(f"'{flag}'" for flag in TEST_FLAGS)
    skill_ps = ", ".join(f"'{c}'" for c in SKILL_SUBCOMMANDS)
    service_ps = ", ".join(f"'{c}'" for c in SERVICE_SUBCOMMANDS)
    profile_ps = ", ".join(f"'{c}'" for c in PROFILE_SUBCOMMANDS)
    server_ps = ", ".join(f"'{c}'" for c in SERVER_SUBCOMMANDS)
    user_ps = ", ".join(f"'{c}'" for c in USER_SUBCOMMANDS)
    node_ps = ", ".join(f"'{c}'" for c in NODE_SUBCOMMANDS)
    memory_ps = ", ".join(f"'{c}'" for c in MEMORY_SUBCOMMANDS)
    project_ps = ", ".join(f"'{c}'" for c in PROJECT_SUBCOMMANDS)
    mcp_ps = ", ".join(f"'{c}'" for c in MCP_SUBCOMMANDS)
    schedule_ps = ", ".join(f"'{c}'" for c in SCHEDULE_SUBCOMMANDS)
    rag_ps = ", ".join(f"'{c}'" for c in RAG_SUBCOMMANDS)
    data_ps = ", ".join(f"'{c}'" for c in DATA_SUBCOMMANDS)
    ssh_ps = ", ".join(f"'{c}'" for c in SSH_SUBCOMMANDS)
    slash_ps = ", ".join(f"'{c}'" for c in SLASH_SUBCOMMANDS)
    shells_ps = ", ".join(f"'{s}'" for s in SHELLS)
    return f"""# PowerShell completion for llmctl
Register-ArgumentCompleter -Native -CommandName llmctl -ScriptBlock {{
    param($wordToComplete, $commandAst, $cursorPosition)
    $tokens = $commandAst.CommandElements | ForEach-Object {{ $_.ToString() }}
    $count = $tokens.Count

    $commands = @({cmds_ps})
    if ($count -le 2 -and ($count -eq 1 -or $wordToComplete -ne '')) {{
        $commands | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
            [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
        }}
        return
    }}

    $cmd = $tokens[1]
    switch ($cmd) {{
        {{ $_ -in 'rm', 'pull', 'load', 'unload', 'test', 'set', 'chat', 'code', 'research', 'bench' }} {{
            if ($count -le 3) {{
                $aliases = @(llmctl ls --names-only 2>$null)
                $aliases | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                    [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
                }}
            }} elseif ($cmd -eq 'test') {{
                @({test_flags_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                    [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
                }}
            }}
        }}
        'skill' {{
            @({skill_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'service' {{
            @({service_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'profile' {{
            @({profile_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'server' {{
            @({server_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'user' {{
            @({user_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'node' {{
            @({node_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'memory' {{
            @({memory_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'project' {{
            @({project_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'mcp' {{
            @({mcp_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'schedule' {{
            @({schedule_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'rag' {{
            @({rag_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'data' {{
            @({data_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'ssh' {{
            @({ssh_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'slash' {{
            @({slash_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
        'completion' {{
            @({shells_ps}) | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
                [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
            }}
        }}
    }}
}}
"""


def generate_completion(shell: str) -> str:
    """Return completion script text for the requested shell."""
    normalized = shell.strip().lower()
    if normalized == "bash":
        return generate_bash()
    if normalized == "zsh":
        return generate_zsh()
    if normalized == "fish":
        return generate_fish()
    if normalized in {"powershell", "pwsh"}:
        return generate_powershell()
    raise ValueError(f"Shell no soportada: {shell!r}. Usa bash, zsh, fish o powershell.")
