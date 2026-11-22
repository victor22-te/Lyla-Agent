# SKILLS & Comandos de LYLA

Este documento registra todos los comandos interactivos y habilidades (skills) disponibles en el CLI de **LYLA**.

> **Regla de mantenimiento:** Cada vez que se cree o modifique un comando en LYLA, debe agregarse y documentarse en este archivo (`SKILLS.md`).

---

## 1. Comandos del CLI

Todos los comandos cuentan con **autocompletado mediante la tecla `Tab`** en la terminal.

| Comando | Alias soportados | Descripción |
| :--- | :--- | :--- |
| `/comands` | `/commands`, `/comandos`, `/help`, `comands` | Muestra la lista de todos los comandos disponibles en el CLI. |
| `/run <comando>` | `/exec`, `run`, `exec` | Ejecuta comandos directamente en la terminal de Arch Linux y muestra la salida en vivo (comandos interactivos/TUI como `agy`, `nvim` o `htop` se ejecutan en una TTY real o ventana de terminal). |
| `/open <app>` | `/abrir`, `open`, `abrir` | Abre aplicaciones de escritorio en segundo plano (kitty, firefox, spotify, code, nautilus...). |
| `/mkdir <ruta>` | `mkdir` | Crea directorios o carpetas en el sistema (`mkdir -p`). |
| `/model [opción]` | `/modelo`, `model`, `modelo` | Sin argumentos, rota al siguiente proveedor/modelo disponible (Gemini ↔ Groq). Con argumento (`/model groq`, `/model gemini`, `/model 2`, `/model openai/gpt-oss-120b`), selecciona ese modelo directamente. Soporta autocompletado de modelos con `Tab`. |
| `/calendar [acción]` | `/agenda`, `calendar`, `agenda` | Muestra tu agenda próxima. Soporta `/calendar add <título> \| <YYYY-MM-DD HH:MM>`, `/calendar del <id>` y `/calendar auth` (vincular Google Calendar OAuth2). También puedes pedirle a LYLA en lenguaje natural que agende o consulte eventos. |
| `/status` | `/stats`, `status`, `stats` | Muestra el estado de todos los modelos configurados a nivel de tokens consumidos hoy, límite diario, **porcentaje (%) usado / libre**, llamadas y latencia. |
| `/alarm [tiempo] [msg]` | `/alarma`, `alarm`, `alarma` | Lista alarmas activas o programa una alarma con notificación de escritorio + voz (ej. `/alarm 5m Revisar deploy` o `/alarm 18:30 Llamada`). |
| `/sys` | `/system`, `sys`, `system` | Muestra la telemetría en tiempo real de Arch Linux (CPU, RAM, Disco, Batería, Uptime). |
| `/mobile [mensaje]` | `mobile` | Envía un ping o alerta a tu teléfono móvil vinculado mediante KDE Connect. |
| `/wallpaper [filtro]` | `/fondo`, `wallpaper`, `fondo` | Cambia el fondo de pantalla interactuando con Hanabi (fondos animados de vídeo) y fondos estáticos de GNOME. Acepta filtro opcional (`animado`, `estatico` o nombre). |
| `/hud` | `hud` | Abre el Widget Holográfico de Escritorio (GTK4 + Cairo) con chat, micrófono y botón de Status de Modelos. |
| `/voice` | — | Activa o desactiva la síntesis de voz en la nube (Edge-TTS) para las respuestas de LYLA. |
| `/listen` | — | Inicia la grabación de voz por micrófono con PipeWire (`pw-record`), la transcribe en la nube (Groq Whisper / Gemini) y envía el mensaje a LYLA. |
| `/memory` | — | Consulta y muestra los últimos recuerdos almacenados en la Memoria Episódica (SQLite). |
| `/tema [nombre]` | `/theme`, `tema`, `theme` | Lista los temas disponibles o cambia el tema de la UI (HUD, escritorio GNOME, Kitty) y el system prompt / personalidad de LYLA (`spider-man-2099`, `miles-morales`, `symbiote`, `spider-man-classic`, `lyla-default`). |
| `/exit` | `exit`, `salir`, `quit` | Cierra la sesión interactiva de LYLA de forma segura. |

### Atajos de Teclado (Control de Voz en Vivo)

| Atajo | Acción |
| :--- | :--- |
| `Espacio` / `Enter` / `q` / `Esc` / `Ctrl+C` | Corta la voz de LYLA inmediatamente mientras está hablando y te devuelve al prompt `Víctor >` para seguir escribiendo **sin salir del CLI**. |

---

## 2. Habilidades Automáticas (Skills Pasivas)

- **Control Autónomo de Terminal y Sistema (Acciones de Arch Linux):**
  LYLA puede realizar acciones reales en el sistema cuando se lo pides en lenguaje natural (tanto por voz como por texto):
  - **Crear carpetas**: E.g. *"Lyla, crea una carpeta llamada 'scripts' en mi home"*.
  - **Abrir aplicaciones**: E.g. *"Lyla, ábreme Firefox y Kitty"*.
  - **Escribir/editar código**: E.g. *"Lyla, crea un script en Python que..."*.
  - **Ejecutar comandos en la terminal**: E.g. *"Lyla, fíjate cuántos archivos hay en ~/Proyectos"*.
  - **Ejecutar comandos internos en lenguaje natural (`[CMD: /...]`)**: Puedes pedirle por texto o voz que ejecute cualquiera de sus comandos internos sin escribir `/` (ej. *"cambia el fondo de pantalla"*, *"pon un fondo animado"*, *"dime el estado de los modelos"*, *"cámbiate a groq"*, *"manda un ping a mi teléfono"*, *"muestra la telemetría del sistema"*).
- **Memoria Episódica Automática (`Recuerda que...`):**
  Al incluir frases como *"recuerda que..."*, *"anota que..."* o *"no olvides que..."* en cualquier mensaje, LYLA extrae el hecho automáticamente y lo guarda de forma persistente en SQLite (`lyla_memory.db`).
- **Router Multi-Proveedor con Fallback Instantáneo:**
  Opera con **Google Gemini** (`gemini-3.5-flash`) como proveedor principal y hace fallback automático a **Groq** (`openai/gpt-oss-120b`) en caso de saturación o falta de cuota.
- **Monitoreo Proactivo ("Oye Víctor..."):**
  Evalúa el consumo de tokens y latencia por proveedor durante la sesión para sugerir optimizaciones cuando se superan los umbrales configurados.

