import getpass
import re
import threading
from pathlib import Path
from typing import Optional
from .config import Config
from .themes import ThemeManager
from .tracker import ResourceTracker
from ..memory.embeddings import GeminiEmbedder
from ..memory.manager import MemoryManager
from ..providers.router import LLMRouter
from ..audio.tts import CloudTTS
from ..audio.stt import CloudSTT
from ..audio.capture import AudioCapture
from ..tools.calendar import CalendarManager
from ..tools.system import SystemTools
from ..tools.terminal import TerminalTools

class LylaAgent:
    """
    LYLA Engine (Spider-Man 2099 Asistente Holográfico Autónomo).
    Coordina memoria sólida híbrida, llamadas cloud a LLMs, síntesis/captura de audio y proactividad.
    """
    def __init__(self):
        self.config = Config()
        self.tracker = ResourceTracker(db_path=self.config.episodic_db_path)
        self.embedder = GeminiEmbedder(api_key=self.config.gemini_api_key)
        self.themes = ThemeManager(
            themes_dir=self.config.themes_dir,
            settings_file=self.config.settings_file,
            default_id=self.config.theme_id,
        )
        self.memory = MemoryManager(
            config_dir=self.config.declarative_path,
            db_path=self.config.episodic_db_path,
            max_turns=self.config.max_session_history,
            embedder=self.embedder,
        )
        self.router = LLMRouter(self.config, self.tracker)
        self.tts = CloudTTS(voice=self.config.tts_voice, output_dir=self.config.temp_audio_dir)
        self.stt = CloudSTT(self.config)
        self.capture = AudioCapture(self.config.temp_audio_dir)
        self.calendar = CalendarManager(
            config_dir=self.config.declarative_path,
            db_path=self.config.episodic_db_path
        )
        self.system = SystemTools(on_alarm_trigger=self.speak_reply)
        self.terminal = TerminalTools()
        self._last_prompt_theme_id: str = self.themes.active_id

    @staticmethod
    def _detect_desktop_dir(home: Path) -> Path:
        """Detecta el directorio real de Escritorio (XDG_DESKTOP_DIR o Desktop/Escritorio)."""
        user_dirs = home / ".config" / "user-dirs.dirs"
        if user_dirs.exists():
            try:
                for line in user_dirs.read_text(encoding="utf-8", errors="ignore").splitlines():
                    line = line.strip()
                    if line.startswith("XDG_DESKTOP_DIR="):
                        val = line.split("=", 1)[1].strip().strip('"').strip("'")
                        val = val.replace("$HOME", str(home))
                        candidate = Path(val).expanduser()
                        if candidate.exists():
                            return candidate
                        break
            except Exception:
                pass
        for name in ("Escritorio", "Desktop"):
            cand = home / name
            if cand.exists():
                return cand
        return home / "Escritorio"

    def _build_runtime_context(self, active_theme=None) -> str:
        """Inyecta el estado real en vivo (tema UI activo, modelo, rutas reales, tokens, sistema y agenda) en el prompt."""
        active_theme = active_theme or self.themes.active
        active_provider, active_model = self.router.get_active_model()
        stats = self.tracker.get_summary()
        avail = ", ".join(f"{o['provider']}:{o['model']}" for o in self.router.get_available_models())
        themes_avail = ", ".join(f"{t.id} ({t.name})" for t in self.themes.list_themes())
        cal_ctx = self.calendar.get_prompt_context()
        sys_stat = self.system.get_system_status()
        home_dir = Path.home()
        linux_user = getpass.getuser()
        desktop_dir = self._detect_desktop_dir(home_dir)
        return (
            "\n\n---\n\n"
            "### Estado en Tiempo Real del Sistema (Runtime Actual — Usa SIEMPRE estos datos reales si Víctor pregunta):\n"
            f"- Modo / Tema UI ACTIVO en este instante: **{active_theme.name}** (`{active_theme.id}`, animación: `{active_theme.animation}`)\n"
            f"- Temas UI disponibles: {themes_avail}\n"
            f"- Entorno Linux REAL: usuario `{linux_user}`, HOME `{home_dir}`, Escritorio `{desktop_dir}`, CWD `{self.terminal.default_cwd}`\n"
            f"- Proveedor y Modelo LLM ACTIVO en este instante: **{active_provider} ({active_model})**\n"
            f"- Modelos disponibles para cambiar con `/model`: {avail}\n"
            f"- Tokens reales consumidos en esta sesión: {stats['total_tokens_in']} entrada / {stats['total_tokens_out']} salida ({stats['total_tokens']} totales)\n"
            f"- Llamadas reales por proveedor en esta sesión: {stats['calls_by_provider']}\n"
            f"- Tiempo de sesión activa: {stats['uptime_seconds']}s\n"
            f"- Telemetría Arch Linux de Víctor: CPU {sys_stat['cpu']} | RAM {sys_stat['ram']} | Disco {sys_stat['disk']} | Batería {sys_stat['battery']}\n\n"
            f"{cal_ctx}\n"
            "- Si Víctor te pide agendar/crear un evento en su calendario durante la conversación, incluye al final de tu respuesta la etiqueta exacta: "
            "`[CALENDAR_ADD: Título del evento | YYYY-MM-DD HH:MM]`.\n"
            "- Si Víctor te pide programar una alarma o temporizador (ej. 'pon una alarma en 5m para...'), incluye al final de tu respuesta la etiqueta exacta: "
            "`[ALARM_ADD: 5m | Mensaje de la alarma]`.\n\n"
            "### Control Autónomo de Terminal, Sistema Arch Linux y Comandos Internos de LYLA:\n"
            f"Tienes control sobre el sistema Arch Linux de Víctor (`{home_dir}`) y sobre todos tus comandos internos de LYLA. "
            f"IMPORTANTE: Usa SIEMPRE rutas reales bajo `{home_dir}` (ej. `{desktop_dir}/...` o `~/...`); NUNCA inventes rutas como `/home/victor/...`. "
            "Cuando Víctor te pida realizar acciones en su sistema o usar funciones de LYLA en lenguaje natural, incluye SIEMPRE una respuesta breve con tu personalidad MÁS estas etiquetas exactas:\n"
            " • Ejecutar comandos internos de LYLA (NUNCA digas que no existen; úsalos con `[CMD: ...]`, NO en bash):\n"
            "   - Cambiar fondo de pantalla (siguiente, animado/video o estático/imagen): `[CMD: /wallpaper]`, `[CMD: /wallpaper animado]`, `[CMD: /wallpaper estatico]`\n"
            "   - Cambiar de modelo IA o ver estado/tokens de modelos: `[CMD: /model groq]` (o `gemini`, `lite`, o `/model` para rotar), `[CMD: /status]`\n"
            "   - Cambiar tu tema UI y personalidad: `[CMD: /tema symbiote]` (o `2099`, `miles`, `clasico`, `lyla`)\n"
            "   - Telemetría Arch Linux (CPU, RAM, disco, batería): `[CMD: /sys]`\n"
            "   - Enviar ping/notificación al teléfono (KDE Connect): `[CMD: /mobile mensaje]`\n"
            "   - Memoria episódica SQLite (ver, guardar u olvidar): `[CMD: /memory]`, `[CMD: /recordar dato]`, `[CMD: /olvidar texto_o_id]`\n"
            "   - Calendario y alarmas: `[CMD: /calendar]`, `[CMD: /alarm 5m mensaje]`, `[CMD: /alarm]`\n"
            "   - Control de voz (silenciar o alternar voz): `[CMD: /stop]`, `[CMD: /voice]`\n"
            "   - Listar todos tus comandos: `[CMD: /comands]`\n"
            " • Abrir aplicaciones de escritorio (kitty, firefox, code, spotify, nautilus, discord, etc.): `[OPEN_APP: nombre_app]`\n"
            " • Crear carpetas o directorios: `[MKDIR: /ruta/carpeta]`\n"
            " • Escribir o editar archivos de código o scripts: `[WRITE_FILE: /ruta/archivo.py <<EOF\ncontenido\nEOF]`\n"
            " • Leer archivos existentes: `[READ_FILE: /ruta/archivo]`\n"
            " • Ejecutar comandos en la terminal de Linux (inspeccionar archivos, git, paquetes, etc.): `[EXEC: comando_bash]`\n"
            "   (Para herramientas interactivas/TUI que necesitan TTY como `agy`, `nvim` o `htop`, usa `[CMD: /run comando]` o `[OPEN_APP: comando]` para abrirlas en una terminal real.)\n"
            " • Buscar noticias o información actual en internet (ÚSALA SIEMPRE para buscar en internet/noticias en lugar de curl): `[WEB_SEARCH: consulta]`\n"
            " • Leer el contenido de una página o feed RSS específico: `[FETCH_URL: https://...]`\n"
            " • Cambiar tu tema UI y personalidad (SOLO si Víctor lo pide explícitamente): `[THEME_SET: id_o_nombre]`\n"
            "Siempre responde de forma conversacional con la personalidad del modo UI activo y añade las etiquetas necesarias para ejecutar las acciones en el sistema. "
            "Cuando confirmes creación de archivos o carpetas, menciona solo el nombre y la ubicación en lenguaje natural (ej. 'en Escritorio, dentro de clasificación'), sin escribir rutas largas con barras."
        )

    def build_system_prompt(self, user_text: str = "") -> str:
        """Construye el system prompt completo sincronizando el tema UI activo desde disco."""
        active_theme = self.themes.sync_from_disk()
        mode_changed = bool(self._last_prompt_theme_id and active_theme.id != self._last_prompt_theme_id)
        return (
            self.memory.build_system_prompt(user_text)
            + self._build_runtime_context(active_theme)
            + self.themes.persona_prompt(active_theme, mode_changed=mode_changed)
        )

    def process_message(self, user_text: str, voice_reply: bool = False) -> str:
        """
        Procesa el mensaje de Víctor:
        1. Sincroniza el tema UI activo e inyecta memoria + runtime + personalidad activa en el prompt.
        2. Obtiene respuesta del router LLM.
        3. Verifica si hay sugerencias proactivas ("Oye Víctor...").
        4. Registra en memoria de sesión y detecta si hay que guardar un recuerdo o evento.
        5. Reproduce respuesta por voz si voice_reply está activo.
        """
        system_prompt = self.build_system_prompt(user_text)
        self._last_prompt_theme_id = self.themes.active_id
        history = self.memory.session.get_history()

        # Generar respuesta con LLM
        reply_text, provider_used = self.router.generate(
            system_prompt=system_prompt,
            history=history,
            user_message=user_text
        )

        # Detectar si LYLA emitió una etiqueta [CALENDAR_ADD: titulo | fecha_hora]
        reply_text = self._handle_calendar_tags(reply_text)

        # Detectar y ejecutar acciones de terminal, archivos, búsqueda web y aplicaciones
        reply_text, info_observations = self._execute_system_actions(reply_text)

        # Si se ejecutaron herramientas de consulta (búsqueda web, lectura de archivo o terminal),
        # dar una vuelta de síntesis para que LYLA responda con los datos reales.
        if info_observations:
            obs_block = "\n\n".join(info_observations)
            synth_msg = (
                f"Petición original de Víctor: {user_text}\n\n"
                f"Resultados reales obtenidos de tus herramientas:\n{obs_block}\n\n"
                "Responde ahora directamente a Víctor usando estos datos reales con la personalidad de tu modo UI activo, "
                "en lenguaje natural claro para leer y escuchar por voz (no repitas rutas con barras, URLs ni etiquetas de herramientas)."
            )
            synth_reply, _ = self.router.generate(
                system_prompt=system_prompt,
                history=history,
                user_message=synth_msg,
            )
            if synth_reply and synth_reply.strip():
                reply_text = synth_reply.strip()

        # Evaluar proactividad ("Oye Víctor...")
        proactive_advice = self.tracker.check_proactive_advice()
        if proactive_advice:
            advice_str = "\n\n  " + "\n  ".join(proactive_advice)
            reply_text += advice_str

        # Registrar en memoria de sesión
        self.memory.record_interaction(user_text, reply_text)

        # Detectar si Víctor compartió un hecho importante para guardarlo en Capa 2 (SQLite)
        self._auto_detect_memory(user_text, reply_text)

        # Consolidación automática cada N turnos (extrae hechos duraderos con el
        # LLM en segundo plano, sin retrasar la respuesta).
        if self.memory.needs_consolidation():
            threading.Thread(target=self._consolidate_session_safe, daemon=True).start()

        # Reproducir voz si está habilitado
        if voice_reply and self.config.audio_enabled:
            self.speak_reply(reply_text)

        return reply_text

    def _consolidate_session_safe(self):
        """Consolidación automática en segundo plano (nunca rompe la conversación)."""
        try:
            self.memory.consolidate_session(generate_fn=self._extract_memories_with_llm)
        except Exception as e:
            print(f"[Memoria] Consolidación automática falló (se reintenta luego): {e}")

    def _extract_memories_with_llm(self, system_prompt: str, transcript: str) -> str:
        """Llama al LLM para extraer recuerdos de una transcripción. Devuelve el JSON."""
        reply_text, _provider = self.router.generate(
            system_prompt=system_prompt,
            history=[],
            user_message=transcript,
        )
        return reply_text

    @staticmethod
    def format_speech_text(reply_text: str) -> str:
        """Prepara la respuesta para TTS: omite logs técnicos, código y barras de rutas."""
        if not reply_text:
            return ""
        text = reply_text
        # Eliminar bloques de código ```...```
        text = re.sub(r"```[\s\S]*?```", "", text)

        # Filtrar líneas de log técnico agregadas por _execute_system_actions
        tech_tag_re = re.compile(
            r"^\s*(?:[\ue000-\uf8ff\U000f0000-\U000ffffd]\s*)*"
            r"\[(?:Directorio|Código|App|Archivo(?::[^\]]*)?|Terminal:[^\]]*|Tema[^\]]*|Web|URL|"
            r"Comando|Fondo|Móvil|Modelo|Memoria|Calendario|Alarma|Sistema)\]"
        )
        kept_lines = []
        had_action_ok = False
        had_action_err = False
        for line in text.splitlines():
            if tech_tag_re.match(line):
                if "" in line or "Error" in line:
                    had_action_err = True
                else:
                    had_action_ok = True
                continue
            kept_lines.append(line)
        text = "\n".join(kept_lines)

        # Eliminar URLs largas
        text = re.sub(r"https?://\S+", "", text)
        # Simplificar rutas tipo ~/a/b o /home/usuario/a/b a 'a, b' (sin 'barra diagonal')
        text = re.sub(r"(?:~/|/home/[^/\s]+/)([^\s,;:\"')`]+)", lambda m: m.group(1).replace("/", ", "), text)
        # Otras rutas absolutas (/tmp/foo/bar -> foo, bar)
        text = re.sub(r"(?<!\w)/([a-zA-Z0-9._-]+(?:/[a-zA-Z0-9._-]+)+)", lambda m: m.group(1).replace("/", ", "), text)

        # Limpiar Markdown, iconos Nerd Font y espacios sobrantes
        text = text.replace("_", " ")
        text = re.sub(r"[*#`~|═╔╗╚╝─│]", "", text)
        text = re.sub(r"[\ue000-\uf8ff\U000f0000-\U000ffffd]", "", text)
        text = re.sub(r"\s+", " ", text).strip()

        if not text:
            if had_action_err:
                return "Hubo un problema al ejecutar la acción."
            if had_action_ok:
                return "Listo, acción completada."
        return text

    def speak_reply(self, reply_text: str, interactive_cli: bool = True, force: bool = False):
        """Limpia Markdown/iconos/rutas y reproduce la respuesta por voz si el audio está habilitado."""
        if force or self.config.audio_enabled:
            clean_speech = self.format_speech_text(reply_text)
            if clean_speech:
                self.tts.speak(clean_speech, play_audio=True, interactive_cli=interactive_cli)

    def _handle_calendar_tags(self, reply_text: str) -> str:
        """Detecta y ejecuta etiquetas [CALENDAR_ADD: ...] y [ALARM_ADD: ...] generadas por LYLA."""
        cal_pattern = r"\[CALENDAR_ADD:\s*([^|\]]+?)\s*\|\s*([^\]]+?)\s*\]"
        for title, dt_str in re.findall(cal_pattern, reply_text):
            ev = self.calendar.add_event(title=title.strip(), start_time=dt_str.strip())
            print(f"\n  [Calendario] Evento agendado: '{ev['title']}' → {ev['start_time']} ({ev['source']})")
        reply_text = re.sub(cal_pattern, "", reply_text)

        alarm_pattern = r"\[ALARM_ADD:\s*([^|\]]+?)\s*\|\s*([^\]]+?)\s*\]"
        for t_spec, msg in re.findall(alarm_pattern, reply_text):
            try:
                al = self.system.add_alarm(time_spec=t_spec.strip(), message=msg.strip())
                print(f"\n  [Alarma] Programada para las {al['target_time']}: '{al['message']}'")
            except Exception as e:
                print(f"\n  [Alarma] No se pudo programar: {e}")
        return re.sub(alarm_pattern, "", reply_text).strip()

    @staticmethod
    def _extract_bracket_tags(text: str, tag_name: str):
        """Extrae `[TAG_NAME: contenido]` respetando corchetes anidados (p. ej. [:7]) y comillas."""
        prefix = f"[{tag_name}:"
        results = []
        out_parts = []
        i = 0
        n = len(text)
        while i < n:
            idx = text.find(prefix, i)
            if idx == -1:
                out_parts.append(text[i:])
                break
            out_parts.append(text[i:idx])
            j = idx + len(prefix)
            depth = 1
            in_quote = None
            escaped = False
            while j < n and depth > 0:
                ch = text[j]
                if escaped:
                    escaped = False
                elif ch == "\\" and in_quote != "'":
                    escaped = True
                elif in_quote is not None:
                    if ch == in_quote:
                        in_quote = None
                else:
                    if ch in ("'", '"'):
                        in_quote = ch
                    elif ch == "[":
                        depth += 1
                    elif ch == "]":
                        depth -= 1
                j += 1
            if depth == 0:
                results.append(text[idx + len(prefix) : j - 1].strip())
                i = j
            else:
                out_parts.append(prefix)
                i = idx + len(prefix)
        return results, "".join(out_parts)

    def _execute_system_actions(self, reply_text: str):
        """Ejecuta acciones del sistema y devuelve `(texto_limpio, observaciones_informativas)`."""
        action_results = []
        info_observations = []

        # 1. OPEN_APP: [OPEN_APP: nombre_app]
        apps, reply_text = self._extract_bracket_tags(reply_text, "OPEN_APP")
        for app in apps:
            res = self.terminal.open_app(app)
            icon = "" if res["success"] else ""
            action_results.append(f"{icon}  [App] {res['message']}")

        # 2. MKDIR: [MKDIR: ruta]
        dirs, reply_text = self._extract_bracket_tags(reply_text, "MKDIR")
        for p_str in dirs:
            res = self.terminal.create_directory(p_str)
            icon = "" if res["success"] else ""
            action_results.append(f"{icon}  [Directorio] {res['message']}")

        # 3. WRITE_FILE: [WRITE_FILE: ruta <<EOF\ncontenido\nEOF]
        wf_pattern = r"\[WRITE_FILE:\s*([^\n<]+?)\s*<<\s*['\"]?EOF['\"]?\s*\r?\n([\s\S]*?)\r?\nEOF\s*\]"
        for f_path, content in re.findall(wf_pattern, reply_text):
            clean_path = f_path.strip().strip('"').strip("'")
            res = self.terminal.write_file(clean_path, content)
            icon = "" if res["success"] else ""
            action_results.append(f"{icon}  [Código] {res['message']}")
        reply_text = re.sub(wf_pattern, "", reply_text)

        # 4. READ_FILE: [READ_FILE: ruta]
        read_paths, reply_text = self._extract_bracket_tags(reply_text, "READ_FILE")
        for f_path in read_paths:
            res = self.terminal.read_file(f_path)
            if res["success"]:
                action_results.append(f"  [Archivo: {res['path']}]\n```\n{res['content']}\n```")
                info_observations.append(f"[Contenido de {res['path']}]\n{res['content']}")
            else:
                action_results.append(f"  [Archivo] {res['message']}")
                info_observations.append(f"[Error leyendo {f_path}]: {res['message']}")

        # 5. EXEC: [EXEC: comando]
        exec_cmds, reply_text = self._extract_bracket_tags(reply_text, "EXEC")
        for cmd in exec_cmds:
            first_tok = cmd.strip().split(maxsplit=1)[0].lower() if cmd.strip() else ""
            if first_tok.startswith("/") and first_tok in self._INTERNAL_COMMAND_ALIASES:
                self._run_internal_command(cmd, action_results, info_observations)
                continue
            res = self.terminal.run_command(cmd)
            icon = "" if res["success"] else ""
            out_preview = res["output"]
            if len(out_preview.splitlines()) > 10:
                lines = out_preview.splitlines()
                out_preview = "\n".join(lines[:10]) + f"\n... ({len(lines)-10} líneas más)"
            action_results.append(f"{icon}  [Terminal: `{cmd}`]\n{out_preview}")
            info_observations.append(f"[Salida de `{cmd}` (ok={res['success']})]\n{res['output'][:3500]}")

        # 6. WEB_SEARCH: [WEB_SEARCH: consulta]
        web_queries, reply_text = self._extract_bracket_tags(reply_text, "WEB_SEARCH")
        for query in web_queries:
            res = self.terminal.web_search(query)
            icon = "" if res["success"] else ""
            action_results.append(f"{icon}  [Web] Búsqueda: {query}\n{res['output']}")
            info_observations.append(f"[Resultados web para '{query}']\n{res['output']}")

        # 7. FETCH_URL: [FETCH_URL: url]
        urls, reply_text = self._extract_bracket_tags(reply_text, "FETCH_URL")
        for url in urls:
            res = self.terminal.fetch_url(url)
            icon = "" if res["success"] else ""
            action_results.append(f"{icon}  [URL] {url}\n{res['output'][:800]}")
            info_observations.append(f"[Contenido de {url}]\n{res['output']}")

        # 8. THEME_SET: [THEME_SET: id_o_nombre]
        theme_queries, reply_text = self._extract_bracket_tags(reply_text, "THEME_SET")
        for query in theme_queries:
            found = self.themes.find(query)
            if found is not None:
                self.set_theme(found.id)
                action_results.append(f"  [Tema UI y System Prompt] Cambiado a: {found.name} ({found.id})")
            else:
                action_results.append(f"  [Tema] No se encontró el tema '{query}'")

        # 9. CMD: [CMD: /comando argumentos]
        internal_cmds, reply_text = self._extract_bracket_tags(reply_text, "CMD")
        for icmd in internal_cmds:
            self._run_internal_command(icmd, action_results, info_observations)

        cleaned = reply_text.strip()
        if action_results:
            actions_block = "\n".join(action_results)
            cleaned = f"{cleaned}\n\n{actions_block}" if cleaned else actions_block
        return cleaned, info_observations

    def _handle_system_actions(self, reply_text: str) -> str:
        """Detecta y ejecuta acciones del sistema, terminal, archivos y aplicaciones generadas por LYLA."""
        cleaned, _ = self._execute_system_actions(reply_text)
        return cleaned

    def get_models_status_report(self):
        """Devuelve el reporte de uso de tokens y porcentajes por modelo."""
        _, active_model = self.router.get_active_model()
        return self.tracker.get_models_status_report(
            self.router.get_available_models(),
            active_model=active_model
        )

    def format_models_status_text(self) -> str:
        """Devuelve un texto formateado con los tokens y porcentajes de cada modelo (para HUD/CLI)."""
        stats = self.tracker.get_summary()
        report = self.get_models_status_report()
        lines = ["󰐷  STATUS DE MODELOS CLOUD (TOKENS & PORCENTAJES HOY):"]
        for item in report:
            mark = "● [ACTIVO]" if item["active"] else "○"
            lines.append(
                f" {mark} {item['provider'].upper()} → {item['model']}\n"
                f"    Tokens hoy: {item['tokens_total']:,} / {item['daily_limit']:,} "
                f"({item['used_pct']:.2f}% usado | {item['remaining_pct']:.2f}% libre) • "
                f"Llamadas: {item['calls']} • Lat: {item['last_latency']:.2f}s"
            )
        lines.append(
            f"\n  Sesión actual: {stats['total_tokens_in']} in / {stats['total_tokens_out']} out "
            f"({stats['total_tokens']} total) • Uptime: {stats['uptime_seconds']}s"
        )
        return "\n".join(lines)

    _INTERNAL_COMMAND_ALIASES = {
        "/comands": "comands", "comands": "comands", "/commands": "comands", "commands": "comands",
        "/comandos": "comands", "comandos": "comands", "/help": "comands", "help": "comands", "/ayuda": "comands",
        "/run": "run", "run": "run", "/exec": "run", "exec": "run",
        "/open": "open", "open": "open", "/abrir": "open", "abrir": "open",
        "/mkdir": "mkdir", "mkdir": "mkdir",
        "/stop": "stop", "stop": "stop", "/shh": "stop", "shh": "stop", "/calla": "stop",
        "/voice": "voice", "voice": "voice",
        "/status": "status", "status": "status", "/stats": "status", "stats": "status",
        "/model": "model", "model": "model", "/modelo": "model", "modelo": "model",
        "/tema": "tema", "tema": "tema", "/theme": "tema", "theme": "tema",
        "/recordar": "recordar", "recordar": "recordar", "/remember": "recordar", "remember": "recordar",
        "/olvidar": "olvidar", "olvidar": "olvidar", "/forget": "olvidar", "forget": "olvidar",
        "/memory": "memory", "memory": "memory",
        "/calendar": "calendar", "calendar": "calendar", "/agenda": "calendar", "agenda": "calendar",
        "/alarm": "alarm", "alarm": "alarm", "/alarma": "alarm", "alarma": "alarm",
        "/sys": "sys", "sys": "sys", "/system": "sys", "system": "sys",
        "/mobile": "mobile", "mobile": "mobile",
        "/wallpaper": "wallpaper", "wallpaper": "wallpaper", "/fondo": "wallpaper", "fondo": "wallpaper",
    }

    def _stop_tts_safe(self):
        if self.tts and getattr(self.tts, "player", None):
            self.tts.player.stop()

    def _execute_internal_command(self, canon: str, cmd_arg: Optional[str], voice_enabled: bool = True) -> dict:
        """Ejecuta un comando interno validado (usado tanto por el HUD/CLI como por etiquetas [CMD: ...])."""
        if canon == "comands":
            txt = (
                "  COMANDOS DISPONIBLES EN LYLA (HUD & CLI):\n"
                " • /run | /exec <comando>    : Ejecuta comando en la terminal Arch Linux\n"
                " • /open <aplicación>        : Abre una aplicación (kitty, firefox, spotify...)\n"
                " • /mkdir <ruta>             : Crea una carpeta o directorio\n"
                " • /model | /modelo [opción] : Rota al siguiente modelo o elige uno (/model groq, /model 1)\n"
                " • /status | /stats          : Muestra tokens y % de cuota de cada modelo\n"
                " • /calendar | /agenda       : Ver/agregar eventos (/calendar add Junta | 2026-11-08 16:00)\n"
                " • /alarm | /alarma <t> <m>  : Programa alarma (/alarm 5m Revisar deploy)\n"
                " • /sys | /system            : Telemetría Arch Linux (CPU, RAM, Disco, Batería)\n"
                " • /mobile [mensaje]         : Ping al teléfono vía KDE Connect\n"
                " • /wallpaper | /fondo       : Cambia entre fondos animados (Hanabi) y estáticos\n"
                " • /memory                   : Ver recuerdos guardados en SQLite\n"
                " • /recordar <hecho>         : Guarda un hecho en memoria episódica\n"
                " • /olvidar <id o texto>     : Borra recuerdos que coincidan\n"
                " • /tema [nombre]            : Ver/cambiar tema del HUD y personalidad de LYLA\n"
                " • /voice                    : Activa/desactiva respuestas por voz\n"
                " • /stop | /shh              : Silencia la voz de LYLA inmediatamente"
            )
            return {"text": txt, "voice_enabled": voice_enabled, "is_info": True, "tag": "Comando", "success": True}

        if canon == "run":
            if not cmd_arg:
                return {"text": "  Uso: /run <comando de bash> (ej. /run ls -la ~/Proyectos)", "voice_enabled": voice_enabled, "is_info": False, "tag": "Terminal", "success": False}
            res = self.terminal.run_command(cmd_arg, launch_interactive_in_terminal=True)
            icon = "" if res["success"] else ""
            return {"text": f"{icon}  [Terminal: `{cmd_arg}`]\n{res['output']}", "voice_enabled": voice_enabled, "is_info": True, "tag": "Terminal", "success": res["success"]}

        if canon == "open":
            if not cmd_arg:
                return {"text": "  Uso: /open <aplicación> (ej. /open firefox, /open kitty, /open spotify)", "voice_enabled": voice_enabled, "is_info": False, "tag": "App", "success": False}
            res = self.terminal.open_app(cmd_arg)
            icon = "" if res["success"] else ""
            return {"text": f"{icon}  {res['message']}", "voice_enabled": voice_enabled, "is_info": False, "tag": "App", "success": res["success"]}

        if canon == "mkdir":
            if not cmd_arg:
                return {"text": "  Uso: /mkdir <ruta> (ej. /mkdir ~/proyectos-2099)", "voice_enabled": voice_enabled, "is_info": False, "tag": "Directorio", "success": False}
            res = self.terminal.create_directory(cmd_arg)
            icon = "" if res["success"] else ""
            return {"text": f"{icon}  {res['message']}", "voice_enabled": voice_enabled, "is_info": False, "tag": "Directorio", "success": res["success"]}

        if canon == "stop":
            self._stop_tts_safe()
            return {"text": "  Voz de LYLA silenciada.", "voice_enabled": voice_enabled, "is_info": False, "tag": "Comando", "success": True}

        if canon == "voice":
            voice_enabled = not voice_enabled
            state_str = "ACTIVADA " if voice_enabled else "DESACTIVADA "
            if not voice_enabled:
                self._stop_tts_safe()
            return {"text": f"Voz de LYLA: {state_str}", "voice_enabled": voice_enabled, "is_info": False, "tag": "Comando", "success": True}

        if canon == "status":
            return {"text": self.format_models_status_text(), "voice_enabled": voice_enabled, "is_info": True, "tag": "Sistema", "success": True}

        if canon == "model":
            ok = True
            try:
                new_prov, new_mod = self.router.switch_model(cmd_arg)
                header = f"  Modelo cambiado a: {new_prov} ({new_mod})\n\n"
            except ValueError as err:
                ok = False
                header = f"  {err}\n\n"
            active_prov, active_mod = self.router.get_active_model()
            lines = [header + "󰯊  Modelos Disponibles:"]
            for idx, opt in enumerate(self.router.get_available_models(), start=1):
                is_act = (opt["provider"] == active_prov and opt["model"] == active_mod)
                mark = "●" if is_act else " "
                tag = " (ACTIVO)" if is_act else ""
                lines.append(f"  {mark} [{idx}] {opt['provider']} → {opt['model']}{tag}")
            return {"text": "\n".join(lines), "voice_enabled": voice_enabled, "is_info": False, "tag": "Modelo", "success": ok}

        if canon == "tema":
            if not cmd_arg:
                lines = ["Temas de LYLA:"]
                for t in self.themes.list_themes():
                    mark = "●" if t.id == self.themes.active_id else " "
                    lines.append(f"  {mark} [{t.id}] {t.name}")
                lines.append("\nUsa: /tema <id o nombre> (ej. /tema miles)")
                return {"text": "\n".join(lines), "voice_enabled": voice_enabled, "is_info": True, "tag": "Tema", "success": True}
            theme = self.themes.find(cmd_arg)
            if theme is None:
                return {"text": f"No encontré el tema '{cmd_arg}'. Usa /tema para ver la lista.", "voice_enabled": voice_enabled, "is_info": False, "tag": "Tema", "success": False}
            self.set_theme(theme.id)
            return {"text": f"Tema cambiado a: {theme.name} ({theme.id})", "voice_enabled": voice_enabled, "is_info": False, "tag": "Tema", "success": True}

        if canon == "recordar":
            if not cmd_arg:
                return {"text": "󰍛  Uso: /recordar <hecho> (ej. /recordar mi café favorito es el americano)", "voice_enabled": voice_enabled, "is_info": False, "tag": "Memoria", "success": False}
            mem_id = self.memory.consolidate_memory(
                category="fact",
                summary=cmd_arg,
                details=f"Guardado explícito con /recordar: {cmd_arg}",
                tags="recuerdo",
                importance=4,
            )
            return {"text": f"󰍛  Guardado en memoria episódica (#{mem_id}): '{cmd_arg}'", "voice_enabled": voice_enabled, "is_info": False, "tag": "Memoria", "success": True}

        if canon == "olvidar":
            if not cmd_arg:
                return {"text": "󰍛  Uso: /olvidar <id o texto> (ej. /olvidar 12 o /olvidar café)", "voice_enabled": voice_enabled, "is_info": False, "tag": "Memoria", "success": False}
            deleted = []
            if cmd_arg.strip().isdigit():
                if self.memory.episodic.delete_memory(int(cmd_arg.strip())):
                    deleted = [int(cmd_arg.strip())]
            else:
                deleted = self.memory.episodic.delete_by_query(cmd_arg, limit=5)
            if not deleted:
                return {"text": f"󰍛  No encontré recuerdos con '{cmd_arg}' para olvidar.", "voice_enabled": voice_enabled, "is_info": False, "tag": "Memoria", "success": False}
            return {"text": f"󰍛  Olvidado(s) {len(deleted)} recuerdo(s): #{', #'.join(str(d) for d in deleted)}", "voice_enabled": voice_enabled, "is_info": False, "tag": "Memoria", "success": True}

        if canon == "memory":
            memories = self.memory.episodic.get_recent_memories(limit=8)
            if not memories:
                return {"text": "󰍛  Sin recuerdos en SQLite aún. Dile: 'Recuerda que...'", "voice_enabled": voice_enabled, "is_info": True, "tag": "Memoria", "success": True}
            lines = ["󰍛  Recuerdos en Memoria Episódica (SQLite):"]
            for m in memories:
                lines.append(f" • [{m['created_at'][:16]}] [{m['category'].upper()}] {m['summary']}")
            return {"text": "\n".join(lines), "voice_enabled": voice_enabled, "is_info": True, "tag": "Memoria", "success": True}

        if canon == "calendar":
            if not cmd_arg or cmd_arg.strip().lower() in ("list", "lista", "ver"):
                events = self.calendar.list_upcoming_events(limit=8)
                lines = [f"  Próximos Eventos ({self.calendar.get_status_label()}):"]
                if not events:
                    lines.append(" • (Sin eventos próximos. Usa '/calendar add Título | YYYY-MM-DD HH:MM')")
                else:
                    for ev in events:
                        lines.append(f" • [{ev['start_time']}] {ev['title']} (ID: {ev['id']}, {ev['source']})")
                return {"text": "\n".join(lines), "voice_enabled": voice_enabled, "is_info": True, "tag": "Calendario", "success": True}
            elif cmd_arg.lower().startswith("add "):
                raw_ev = cmd_arg[4:].strip()
                title_p, time_p = raw_ev.split("|", 1) if "|" in raw_ev else (raw_ev, "Hoy")
                ev = self.calendar.add_event(title_p.strip(), time_p.strip())
                return {"text": f"  Evento agendado: '{ev['title']}' → {ev['start_time']} ({ev['source']})", "voice_enabled": voice_enabled, "is_info": False, "tag": "Calendario", "success": True}
            elif cmd_arg.lower().startswith(("del ", "delete ", "rm ")):
                ev_id = cmd_arg.split(maxsplit=1)[1].strip()
                ok = self.calendar.delete_event(ev_id)
                return {"text": f"  Evento #{ev_id} eliminado." if ok else f"  No se encontró evento #{ev_id}.", "voice_enabled": voice_enabled, "is_info": False, "tag": "Calendario", "success": ok}
            return {"text": "  Uso: /calendar | /calendar add Título | YYYY-MM-DD HH:MM | /calendar del ID", "voice_enabled": voice_enabled, "is_info": False, "tag": "Calendario", "success": False}

        if canon == "alarm":
            if not cmd_arg or cmd_arg.strip().lower() in ("list", "lista", "ver"):
                alarms = self.system.list_active_alarms()
                if not alarms:
                    return {"text": "  Sin alarmas activas. Usa '/alarm 5m Revisar deploy' o '/alarm 18:30 Junta'", "voice_enabled": voice_enabled, "is_info": True, "tag": "Alarma", "success": True}
                lines = ["  Alarmas Activas:"]
                for al in alarms:
                    lines.append(f" • [#{al['id']}] {al['target_time']} → {al['message']}")
                return {"text": "\n".join(lines), "voice_enabled": voice_enabled, "is_info": True, "tag": "Alarma", "success": True}
            p_al = cmd_arg.split(maxsplit=1)
            t_spec = p_al[0]
            msg_al = p_al[1] if len(p_al) > 1 else "Alarma LYLA 2099"
            try:
                al = self.system.add_alarm(t_spec, msg_al)
                return {"text": f"  Alarma #{al['id']} programada para las {al['target_time']}: '{al['message']}'", "voice_enabled": voice_enabled, "is_info": False, "tag": "Alarma", "success": True}
            except ValueError as err:
                return {"text": f"  {err}", "voice_enabled": voice_enabled, "is_info": False, "tag": "Alarma", "success": False}

        if canon == "sys":
            st = self.system.get_system_status()
            txt = (
                "󰣇  TELEMETRÍA ARCH LINUX (2099):\n"
                f" •   CPU      : {st['cpu']}\n"
                f" • 󰍛  Memoria  : {st['ram']}\n"
                f" • 󰋊  Matriz   : {st['disk']}\n"
                f" •   Batería  : {st['battery']}\n"
                f" •   En línea : {st['uptime']}"
            )
            return {"text": txt, "voice_enabled": voice_enabled, "is_info": True, "tag": "Sistema", "success": True}

        if canon == "mobile":
            res_mob = self.system.ping_mobile(cmd_arg or "Ping desde LYLA 2099 HUD")
            ok = not ("error" in res_mob.lower() or "no encontrado" in res_mob.lower())
            return {"text": f"  {res_mob}", "voice_enabled": voice_enabled, "is_info": False, "tag": "Móvil", "success": ok}

        if canon == "wallpaper":
            res_wall = self.system.cycle_wallpaper(target_filter=cmd_arg)
            ok = bool(res_wall.get("success", True))
            return {"text": res_wall["message"], "voice_enabled": voice_enabled, "is_info": False, "tag": "Fondo", "success": ok}

        return {"text": f"Comando no implementado: {canon}", "voice_enabled": voice_enabled, "is_info": False, "tag": "Comando", "success": False}

    def _run_internal_command(self, raw_cmd: str, action_results: list, info_observations: list):
        """Ejecuta una invocación [CMD: /comando args] dentro de _execute_system_actions."""
        raw_clean = raw_cmd.strip()
        if not raw_clean:
            return
        parts = raw_clean.split(maxsplit=1)
        tok = parts[0].lower()
        cmd_arg = parts[1].strip() if len(parts) > 1 else None
        canon = self._INTERNAL_COMMAND_ALIASES.get(tok) or self._INTERNAL_COMMAND_ALIASES.get(f"/{tok}")
        if canon is None:
            action_results.append(f"  [Comando] Comando interno desconocido: '{parts[0]}'")
            return

        current_voice = getattr(self, "_voice_enabled", True)
        res = self._execute_internal_command(canon, cmd_arg, voice_enabled=current_voice)
        self._voice_enabled = res["voice_enabled"]
        icon = "" if res["success"] else ""
        if res["tag"] == "Terminal" and "[Terminal:" in res["text"]:
            action_results.append(res["text"])
        else:
            action_results.append(f"{icon}  [{res['tag']}] {res['text']}")
        if res["is_info"]:
            info_observations.append(f"[Resultado de {raw_clean}]\n{res['text']}")

    def handle_hud_input(self, user_input: str, voice_enabled: bool = True) -> dict:
        """
        Procesa cualquier entrada desde la barra de texto del HUD.
        Soporta exactamente los mismos comandos del CLI (/model, /status, /comands, /calendar, /alarm, /memory, /sys, /voice, etc.)
        y mensajes conversacionales normales.
        """
        self._voice_enabled = voice_enabled
        user_input = user_input.strip()
        if not user_input:
            return {"text": "", "speak": False, "voice_enabled": voice_enabled}

        parts = user_input.split(maxsplit=1)
        cmd = parts[0].lower()
        cmd_arg = parts[1].strip() if len(parts) > 1 else None
        canon = self._INTERNAL_COMMAND_ALIASES.get(cmd)
        if canon and (cmd.startswith("/") or canon not in {"voice", "memory"}):
            res = self._execute_internal_command(canon, cmd_arg, voice_enabled=voice_enabled)
            self._voice_enabled = res["voice_enabled"]
            return {"text": res["text"], "speak": False, "voice_enabled": res["voice_enabled"]}

        # Mensaje normal de conversación con LYLA
        reply = self.process_message(user_input, voice_reply=False)
        effective_voice = getattr(self, "_voice_enabled", voice_enabled)
        prov, mod = self.router.get_active_model()
        return {
            "text": f"LYLA [{prov}:{mod}] > {reply}",
            "raw_reply": reply,
            "speak": effective_voice,
            "voice_enabled": effective_voice,
        }

    def set_theme(self, theme_id: str):
        """Cambia el tema activo de LYLA (colores del HUD + personalidad)."""
        return self.themes.set_active(theme_id)

    # Patrones que disparan un guardado inmediato en memoria episódica.
    # (prefijos, categoría, importancia, recortar_el_prefijo)
    _MEMORY_PATTERNS = [
        (["recuerda que", "anota que", "no olvides que", "guarda que", "apunta que", "ten en cuenta que"], "fact", 4, True),
        (["prefiero", "me gusta", "me encanta", "no me gusta", "odio"], "preference", 3, False),
        (["mi proyecto es", "mi proyecto se llama", "estoy trabajando en"], "project", 3, False),
        (["mi cumpleaños es", "mi cumple es", "nací el"], "fact", 5, False),
        (["trabajo en", "estudio en", "vivo en"], "fact", 3, False),
        (["decidí", "decidimos", "quedamos en", "acordamos"], "decision", 3, False),
    ]

    def _auto_detect_memory(self, user_text: str, reply_text: str):
        """
        Detecta patrones clave para consolidar en memoria episódica automáticamente.
        Antes solo reaccionaba a 'recuerda que / anota que / no olvides que';
        ahora también detecta preferencias, proyectos, decisiones y datos personales.
        La consolidación profunda (todo lo demás) la hace el LLM cada N turnos.
        """
        user_lower = user_text.lower()
        for prefixes, category, importance, strip_prefix in self._MEMORY_PATTERNS:
            for prefix in prefixes:
                if prefix in user_lower:
                    fact = user_text
                    if strip_prefix:
                        idx = user_lower.find(prefix) + len(prefix)
                        fact = user_text[idx:].strip()
                    if not fact:
                        return
                    self.memory.consolidate_memory(
                        category=category,
                        summary=fact,
                        details=f"Petición directa de Víctor: {user_text}",
                        tags="recuerdo,preferencia" if category in ("fact", "preference") else "recuerdo",
                        importance=importance,
                    )
                    print(f"\n󰍛  [Memoria Sólida] Se ha guardado en SQLite: '{fact}'")
                    return

    def remember(self, category: str, summary: str, details: str = "", tags: str = "", importance: int = 1):
        """Método explícito para almacenar un hecho en la memoria episódica."""
        return self.memory.consolidate_memory(category, summary, details, tags, importance)
