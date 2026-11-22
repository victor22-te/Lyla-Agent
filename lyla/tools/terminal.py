import html as _html
import os
import re
import shlex
import shutil
import subprocess
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple


class TerminalTools:
    """
    Control de Terminal, Sistema de Archivos y Lanzamiento de Aplicaciones para LYLA 2099.
    Permite al agente ejecutar comandos en Arch Linux, gestionar carpetas/archivos y abrir apps.
    """

    _DANGEROUS_PATTERNS = (
        r"\brm\s+-[rfR]*\s+/\s*$",
        r"\brm\s+-[rfR]*\s+/\*",
        r"\bmkfs\b",
        r":\(\)\s*\{\s*:\|:&\s*\};:",
        r"\bdd\s+if=.*of=/dev/sd",
    )

    _ALWAYS_TUI_COMMANDS = frozenset({
        "vim", "nvim", "vi", "nano", "micro", "hx", "helix", "kak", "pico", "joe",
        "htop", "btop", "atop", "nvtop", "glances", "iotop", "iftop", "bandwhich",
        "btm", "bottom", "lazygit", "lazydocker", "gitui", "tig", "yazi", "ranger",
        "lf", "nnn", "mc", "ncdu", "k9s", "alsamixer", "pulsemixer", "nmtui",
        "cmatrix", "cbonsai", "tmux", "screen", "zellij", "spider-hud", "fzf",
        "less", "more", "most", "man",
    })

    _AI_TUI_COMMANDS = frozenset({"agy", "claude", "opencode", "codex"})
    _AI_TUI_NON_INTERACTIVE_SUBCMDS = frozenset({
        "acp", "agent", "agents", "changelog", "help", "install", "mcp",
        "mic-serve", "models", "plugin", "plugins", "remote-control", "update",
    })
    _AI_TUI_NON_INTERACTIVE_FLAGS = frozenset({
        "-p", "--print", "--prompt", "--output-format", "--input-format",
    })

    _SHELL_COMMANDS = frozenset({"bash", "zsh", "fish", "sh"})
    _REPL_COMMANDS = frozenset({
        "python", "python3", "ipython", "node", "irb", "lua", "sqlite3", "psql", "mysql",
    })

    _TTY_ERROR_SIGNATURES = (
        "open /dev/tty",
        "could not open tty",
        "error opening tty",
        "failed to open tty",
        "failed to open /dev/tty",
        "can't open /dev/tty",
        "not a tty",
        "not a terminal",
        "inappropriate ioctl for device",
        "stdin is not a terminal",
        "a terminal is required",
        "error opening terminal",
        "must be run in a terminal",
        "requires a tty",
        "requires a terminal",
        "tcgetattr",
    )

    _TUI_APP_BINARIES = frozenset({
        "agy", "claude", "opencode", "codex", "vim", "nvim", "vi", "nano",
        "micro", "hx", "helix", "htop", "btop", "top", "lazygit", "lazydocker",
        "yazi", "ranger", "lf", "mc", "ncdu", "k9s", "tig", "alsamixer",
        "pulsemixer", "nmtui", "tmux", "spider-hud",
    })

    def __init__(self, default_cwd: Optional[str] = None):
        self.default_cwd = Path(default_cwd or os.path.expanduser("~")).resolve()

    def _build_env(self) -> Dict[str, str]:
        """Construye el entorno de ejecución asegurando ~/.local/bin en PATH."""
        env = os.environ.copy()
        local_bin = str(Path.home() / ".local" / "bin")
        current_path = env.get("PATH", "")
        path_parts = current_path.split(os.pathsep) if current_path else []
        if Path(local_bin).is_dir() and local_bin not in path_parts:
            env["PATH"] = f"{local_bin}{os.pathsep}{current_path}" if current_path else local_bin
        return env

    @classmethod
    def _is_dangerous_command(cls, cmd_clean: str) -> bool:
        return any(re.search(pat, cmd_clean) for pat in cls._DANGEROUS_PATTERNS)

    def _resolve_cwd(self, cwd: Optional[str]) -> Path:
        target_cwd = Path(cwd).expanduser().resolve() if cwd else self.default_cwd
        if not target_cwd.exists():
            target_cwd = Path(os.path.expanduser("~"))
        return target_cwd

    @staticmethod
    def has_interactive_tty() -> bool:
        """Indica si stdin y stdout están conectados a una terminal interactiva real."""
        try:
            return bool(sys.stdin and sys.stdout and sys.stdin.isatty() and sys.stdout.isatty())
        except Exception:
            return False

    @classmethod
    def has_tty_error(cls, output: str) -> bool:
        """Detecta en la salida si un comando falló por ausencia de TTY/terminal."""
        low = (output or "").lower()
        if any(sig in low for sig in cls._TTY_ERROR_SIGNATURES):
            return True
        return ("tty" in low or "/dev/tty" in low) and "no such device or address" in low

    @staticmethod
    def _split_shell_segments(cmd: str) -> List[Tuple[str, bool, bool]]:
        """Divide un comando compuesto respetando comillas y devuelve (segmento, stdin_piped, backgrounded)."""
        segments: List[Tuple[str, bool, bool]] = []
        buf: List[str] = []
        quote: Optional[str] = None
        escaped = False
        stdin_piped = False
        i = 0
        n = len(cmd)

        while i < n:
            ch = cmd[i]
            if escaped:
                buf.append(ch)
                escaped = False
                i += 1
                continue
            if ch == "\\" and quote != "'":
                buf.append(ch)
                escaped = True
                i += 1
                continue
            if quote is not None:
                buf.append(ch)
                if ch == quote:
                    quote = None
                i += 1
                continue
            if ch in ("'", '"'):
                quote = ch
                buf.append(ch)
                i += 1
                continue

            if ch in (";", "\n"):
                seg = "".join(buf).strip()
                if seg:
                    segments.append((seg, stdin_piped, False))
                buf.clear()
                stdin_piped = False
                i += 1
                continue
            if ch == "&":
                if i + 1 < n and cmd[i + 1] == "&":
                    seg = "".join(buf).strip()
                    if seg:
                        segments.append((seg, stdin_piped, False))
                    buf.clear()
                    stdin_piped = False
                    i += 2
                    continue
                seg = "".join(buf).strip()
                if seg:
                    segments.append((seg, stdin_piped, True))
                buf.clear()
                stdin_piped = False
                i += 1
                continue
            if ch == "|":
                is_or = i + 1 < n and cmd[i + 1] == "|"
                seg = "".join(buf).strip()
                if seg:
                    segments.append((seg, stdin_piped, False))
                buf.clear()
                stdin_piped = not is_or
                i += 2 if is_or else 1
                continue

            buf.append(ch)
            i += 1

        tail = "".join(buf).strip()
        if tail:
            segments.append((tail, stdin_piped, False))
        return segments

    @classmethod
    def _segment_is_interactive(cls, segment: str, stdin_piped: bool) -> bool:
        try:
            tokens = shlex.split(segment)
        except ValueError:
            return False

        # Omitir asignaciones de entorno iniciales (FOO=bar cmd)
        idx = 0
        while idx < len(tokens) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[idx]):
            idx += 1

        # Omitir wrappers transparentes
        while idx < len(tokens):
            tok = Path(tokens[idx]).name.lower()
            if tok in {"command", "builtin", "exec", "time"}:
                idx += 1
            elif tok == "env":
                idx += 1
                while idx < len(tokens) and (
                    tokens[idx].startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[idx])
                ):
                    if tokens[idx] in {"-u", "--unset", "-C", "--chdir"} and idx + 1 < len(tokens):
                        idx += 2
                    else:
                        idx += 1
            elif tok == "nice":
                idx += 1
                if idx < len(tokens) and tokens[idx] == "-n":
                    idx += 2
            elif tok in {"sudo", "doas"}:
                idx += 1
                while idx < len(tokens) and tokens[idx].startswith("-"):
                    if tokens[idx] in {"-i", "-s"}:
                        return True
                    if tokens[idx] in {"-u", "-g", "-p", "-C", "-h"} and idx + 1 < len(tokens):
                        idx += 2
                    else:
                        idx += 1
            else:
                break

        if idx >= len(tokens):
            return False

        base = Path(tokens[idx]).name.lower()
        args = tokens[idx + 1 :]

        if any(a in {"-h", "--help", "--version"} for a in args):
            return False

        if base in cls._ALWAYS_TUI_COMMANDS:
            return True

        if base == "top":
            for a in args:
                if a == "--batch" or (a.startswith("-") and not a.startswith("--") and "b" in a[1:]):
                    return False
            return True

        if base == "emacs":
            if any(a in {"-batch", "--batch", "--script"} for a in args):
                return False
            return "-nw" in args or "--no-window-system" in args

        if base in cls._AI_TUI_COMMANDS:
            for a in args:
                flag_name = a.split("=", 1)[0]
                if flag_name in cls._AI_TUI_NON_INTERACTIVE_FLAGS or a in {"-v", "-V"}:
                    return False
            pos = [a for a in args if not a.startswith("-")]
            if pos and pos[0].lower() in cls._AI_TUI_NON_INTERACTIVE_SUBCMDS:
                return False
            return True

        if base in cls._SHELL_COMMANDS:
            if stdin_piped:
                return False
            for a in args:
                if a.startswith("-"):
                    if not a.startswith("--") and "c" in a[1:]:
                        return False
                else:
                    return False
            return True

        if base in cls._REPL_COMMANDS:
            if stdin_piped:
                return False
            if "-i" in args:
                return True
            for a in args:
                if a in {"-c", "-m", "-e", "-V"} or a.startswith("--"):
                    return False
                if not a.startswith("-"):
                    return False
            return True

        if base == "ssh":
            ssh_value_opts = set("bcDEeFIiJLlmOopQRSWw")
            pos_count = 0
            j = 0
            while j < len(args):
                a = args[j]
                if a == "--":
                    pos_count += len(args) - (j + 1)
                    break
                if a.startswith("-") and len(a) > 1:
                    if len(a) == 2 and a[1] in ssh_value_opts:
                        j += 2
                        continue
                    j += 1
                    continue
                pos_count += 1
                j += 1
            return pos_count == 1

        return False

    @classmethod
    def is_interactive_command(cls, cmd: str) -> bool:
        """Determina si un comando requiere una terminal interactiva (TTY/TUI)."""
        cmd_clean = (cmd or "").strip()
        if not cmd_clean:
            return False
        for segment, stdin_piped, backgrounded in cls._split_shell_segments(cmd_clean):
            if backgrounded:
                continue
            if cls._segment_is_interactive(segment, stdin_piped):
                return True
        return False

    def _find_terminal_command(self, cwd: Path, wrapper: str) -> Optional[Tuple[str, List[str]]]:
        """Devuelve (nombre_terminal, argv) para el primer emulador de terminal disponible."""
        env_path = self._build_env().get("PATH", "")
        candidates: List[Tuple[str, List[str]]] = [
            ("kitty", ["kitty", "--directory", str(cwd), "-e", "/bin/bash", "-c", wrapper]),
            ("gnome-terminal", ["gnome-terminal", "--working-directory", str(cwd), "--", "/bin/bash", "-c", wrapper]),
            ("kgx", ["kgx", "--working-directory", str(cwd), "-e", "/bin/bash", "-c", wrapper]),
            ("konsole", ["konsole", "--workdir", str(cwd), "-e", "/bin/bash", "-c", wrapper]),
            ("alacritty", ["alacritty", "--working-directory", str(cwd), "-e", "/bin/bash", "-c", wrapper]),
            ("wezterm", ["wezterm", "start", "--cwd", str(cwd), "--", "/bin/bash", "-c", wrapper]),
            ("foot", ["foot", "-D", str(cwd), "/bin/bash", "-c", wrapper]),
            ("xterm", ["xterm", "-e", "/bin/bash", "-c", wrapper]),
        ]
        for term_name, argv in candidates:
            if shutil.which(term_name, path=env_path):
                return term_name, argv
        return None

    def launch_in_terminal(self, cmd: str, cwd: Optional[str] = None) -> Dict[str, Any]:
        """Lanza un comando interactivo/TUI dentro de una ventana real de terminal (kitty/fallback)."""
        cmd_clean = cmd.strip()
        if not cmd_clean:
            return {"success": False, "output": "Comando vacío", "returncode": -1}
        if self._is_dangerous_command(cmd_clean):
            return {
                "success": False,
                "output": f"Comando bloqueado por el protocolo de seguridad de LYLA: '{cmd_clean}'",
                "returncode": 1,
            }

        target_cwd = self._resolve_cwd(cwd)
        wrapper = (
            '/bin/bash -c "$LYLA_TERM_CMD"; rc=$?; '
            'if [ $rc -ne 0 ]; then echo; '
            'read -r -p "[Proceso terminó con código $rc — Presiona Enter para cerrar] " _; fi'
        )
        found = self._find_terminal_command(target_cwd, wrapper)
        if not found:
            return {
                "success": False,
                "needs_tty": True,
                "output": (
                    f"El comando '{cmd_clean}' requiere una terminal interactiva (TTY), "
                    "pero no se encontró ningún emulador de terminal (kitty, gnome-terminal, etc.)."
                ),
                "returncode": 1,
            }

        term_name, argv = found
        env = self._build_env()
        env["LYLA_TERM_CMD"] = cmd_clean
        try:
            subprocess.Popen(
                argv,
                cwd=str(target_cwd),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return {
                "success": True,
                "launched_terminal": True,
                "terminal": term_name,
                "output": f"Comando interactivo lanzado en una nueva ventana de {term_name}.",
                "returncode": 0,
            }
        except Exception as e:
            return {
                "success": False,
                "output": f"Error abriendo '{cmd_clean}' en {term_name}: {e}",
                "returncode": 1,
            }

    def run_interactive_in_current_tty(self, cmd: str, cwd: Optional[str] = None) -> Dict[str, Any]:
        """Ejecuta un comando interactivo heredando la TTY actual (para lyla.cli)."""
        cmd_clean = cmd.strip()
        if not cmd_clean:
            return {"success": False, "output": "Comando vacío", "returncode": -1}
        if self._is_dangerous_command(cmd_clean):
            return {
                "success": False,
                "output": f"Comando bloqueado por el protocolo de seguridad de LYLA: '{cmd_clean}'",
                "returncode": 1,
            }

        target_cwd = self._resolve_cwd(cwd)
        try:
            res = subprocess.run(
                cmd_clean,
                shell=True,
                cwd=str(target_cwd),
                env=self._build_env(),
                executable="/bin/bash",
            )
            return {
                "success": res.returncode == 0,
                "interactive": True,
                "output": f"Sesión interactiva finalizada (código {res.returncode}).",
                "returncode": res.returncode,
            }
        except KeyboardInterrupt:
            return {
                "success": False,
                "interactive": True,
                "output": "Proceso interactivo interrumpido por el usuario.",
                "returncode": 130,
            }
        except Exception as e:
            return {
                "success": False,
                "interactive": True,
                "output": f"Error ejecutando comando interactivo: {e}",
                "returncode": 1,
            }

    def _resolve_path(self, path_str: str) -> Path:
        """Resuelve rutas relativas, `~` y corrige `/home/<usuario_inexistente>/...` al HOME real."""
        p = Path(path_str.strip()).expanduser()
        if p.is_absolute():
            parts = p.parts
            if len(parts) >= 3 and parts[1] == "home":
                candidate_home = Path("/home") / parts[2]
                if candidate_home != self.default_cwd and not candidate_home.exists():
                    p = self.default_cwd.joinpath(*parts[3:])
        else:
            p = self.default_cwd / p
        return p

    def run_command(
        self,
        cmd: str,
        timeout: int = 20,
        cwd: Optional[str] = None,
        launch_interactive_in_terminal: bool = False,
    ) -> Dict[str, Any]:
        """Ejecuta un comando de shell en Linux con soporte para comandos interactivos/TTY."""
        cmd_clean = cmd.strip()
        if not cmd_clean:
            return {"success": False, "output": "Comando vacío", "returncode": -1}

        if self._is_dangerous_command(cmd_clean):
            return {
                "success": False,
                "output": f"Comando bloqueado por el protocolo de seguridad de LYLA: '{cmd_clean}'",
                "returncode": 1,
            }

        target_cwd = self._resolve_cwd(cwd)

        if self.is_interactive_command(cmd_clean):
            if launch_interactive_in_terminal:
                return self.launch_in_terminal(cmd_clean, cwd=str(target_cwd))
            return {
                "success": False,
                "needs_tty": True,
                "output": (
                    f"El comando '{cmd_clean}' requiere una terminal interactiva (TTY) "
                    "y no puede ejecutarse capturado en segundo plano."
                ),
                "returncode": 1,
            }

        try:
            res = subprocess.run(
                cmd_clean,
                shell=True,
                cwd=str(target_cwd),
                env=self._build_env(),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
                executable="/bin/bash",
            )
            out = res.stdout.strip()
            err = res.stderr.strip()
            combined = out if not err else (f"{out}\n{err}".strip() if out else err)
            needs_tty = res.returncode != 0 and self.has_tty_error(combined)
            if needs_tty and launch_interactive_in_terminal:
                return self.launch_in_terminal(cmd_clean, cwd=str(target_cwd))
            return {
                "success": res.returncode == 0,
                "stdout": out,
                "stderr": err,
                "output": combined or "(Comando ejecutado sin salida)",
                "returncode": res.returncode,
                "needs_tty": needs_tty,
            }
        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "output": f"Tiempo de espera agotado ({timeout}s) ejecutando: {cmd_clean}",
                "returncode": 124,
            }
        except Exception as e:
            return {
                "success": False,
                "output": f"Error ejecutando comando: {e}",
                "returncode": 1,
            }

    def create_directory(self, path_str: str) -> Dict[str, Any]:
        """Crea un directorio (equivalente a mkdir -p)."""
        try:
            p = self._resolve_path(path_str)
            p.mkdir(parents=True, exist_ok=True)
            return {
                "success": True,
                "path": str(p),
                "message": f"Directorio creado o ya existente: {p}",
            }
        except Exception as e:
            return {
                "success": False,
                "path": path_str,
                "message": f"Error creando directorio '{path_str}': {e}",
            }

    def open_app(self, app_name: str) -> Dict[str, Any]:
        """Abre una aplicación de escritorio de Arch Linux de forma desacoplada."""
        name = app_name.strip().lower()

        # Mapeo de nombres comunes a binarios de Arch Linux
        app_map = {
            "terminal": "kitty",
            "consola": "kitty",
            "kitty": "kitty",
            "browser": "firefox",
            "navegador": "firefox",
            "firefox": "firefox",
            "chrome": "google-chrome-stable",
            "google chrome": "google-chrome-stable",
            "chromium": "chromium",
            "code": "code",
            "vscode": "code",
            "antigravity": "antigravity",
            "ide": "antigravity",
            "spotify": "spotify",
            "archivos": "nautilus",
            "nautilus": "nautilus",
            "file manager": "nautilus",
            "discord": "discord",
            "telegram": "telegram-desktop",
            "gimp": "gimp",
            "vlc": "vlc",
            "tui": "/home/spider-man/.local/bin/spider-hud",
            "hud": "/home/spider-man/.local/bin/spider-hud",
        }

        cmd_target = app_map.get(name, app_name.strip())

        try:
            parts = shlex.split(cmd_target)
        except ValueError:
            return {"success": False, "app": app_name, "message": "Nombre de aplicación inválido."}
        if not parts:
            return {"success": False, "app": app_name, "message": "Nombre de aplicación inválido."}

        bin_name = parts[0]
        env = self._build_env()
        resolved = shutil.which(bin_name, path=env.get("PATH"))
        if not resolved and Path(bin_name).exists():
            resolved = str(Path(bin_name).resolve())

        if not resolved:
            # Intentar con gtk-launch
            if shutil.which("gtk-launch", path=env.get("PATH")):
                try:
                    subprocess.Popen(
                        ["gtk-launch", bin_name],
                        env=env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    return {
                        "success": True,
                        "app": bin_name,
                        "message": f"Aplicación '{bin_name}' iniciada vía gtk-launch.",
                    }
                except Exception:
                    pass
            return {
                "success": False,
                "app": bin_name,
                "message": f"No se encontró el ejecutable '{bin_name}' en el sistema.",
            }

        if Path(bin_name).name.lower() in self._TUI_APP_BINARIES:
            term_cmd = shlex.join([resolved, *parts[1:]])
            term_res = self.launch_in_terminal(term_cmd)
            if term_res["success"]:
                return {
                    "success": True,
                    "app": bin_name,
                    "message": f"Aplicación de terminal '{bin_name}' iniciada en {term_res['terminal']}.",
                }
            return {
                "success": False,
                "app": bin_name,
                "message": term_res["output"],
            }

        try:
            subprocess.Popen(
                parts,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return {
                "success": True,
                "app": bin_name,
                "message": f"Aplicación '{bin_name}' iniciada en segundo plano.",
            }
        except Exception as e:
            return {
                "success": False,
                "app": bin_name,
                "message": f"Error iniciando '{bin_name}': {e}",
            }

    def write_file(self, path_str: str, content: str) -> Dict[str, Any]:
        """Escribe o edita un archivo de código o texto."""
        try:
            p = self._resolve_path(path_str)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            lines_count = len(content.splitlines())
            return {
                "success": True,
                "path": str(p),
                "lines": lines_count,
                "message": f"Archivo guardado en {p} ({lines_count} líneas).",
            }
        except Exception as e:
            return {
                "success": False,
                "path": path_str,
                "message": f"Error escribiendo en '{path_str}': {e}",
            }

    def read_file(self, path_str: str, max_lines: int = 150) -> Dict[str, Any]:
        """Lee el contenido de un archivo."""
        try:
            p = self._resolve_path(path_str)
            if not p.exists():
                return {"success": False, "content": "", "message": f"El archivo no existe: {p}"}
            if p.is_dir():
                return {"success": False, "content": "", "message": f"La ruta es un directorio, no un archivo: {p}"}

            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            content = "\n".join(lines[:max_lines])
            if len(lines) > max_lines:
                content += f"\n... ({len(lines) - max_lines} líneas adicionales omitidas)"
            return {
                "success": True,
                "path": str(p),
                "content": content,
                "total_lines": len(lines),
                "message": f"Archivo leído exitosamente ({len(lines)} líneas).",
            }
        except Exception as e:
            return {
                "success": False,
                "content": "",
                "message": f"Error leyendo '{path_str}': {e}",
            }

    # -------------------------------------------------------------------------
    # Búsqueda Web y Noticias en Internet (sin bash quoting frágil)
    # -------------------------------------------------------------------------
    @staticmethod
    def _clean_html(raw: str) -> str:
        text = re.sub(r"<(script|style)[^>]*>[\s\S]*?</\1>", " ", raw, flags=re.IGNORECASE)
        text = re.sub(r"<[^>]+>", " ", text)
        text = _html.unescape(text)
        return re.sub(r"\s+", " ", text).strip()

    def _search_google_news(self, query: str, max_results: int = 7) -> List[Dict[str, str]]:
        import requests

        q_low = query.lower()
        generic_mx = any(w in q_low for w in ("mexico", "méxico")) and any(
            w in q_low for w in ("noticia", "titular", "hoy", "news")
        )
        # Si piden noticias generales de México hoy, usar portada MX; si no, buscar término.
        stripped_words = [
            w for w in re.findall(r"[a-zA-ZáéíóúñÁÉÍÓÚÑ0-9]+", q_low)
            if w not in {"noticias", "noticia", "de", "en", "hoy", "mexico", "méxico", "del", "dia", "día", "principales", "titulares", "busca", "internet"}
        ]
        if generic_mx and not stripped_words:
            url = "https://news.google.com/rss?hl=es-419&gl=MX&ceid=MX:es-419"
        else:
            q_enc = urllib.parse.quote_plus(query)
            url = f"https://news.google.com/rss/search?q={q_enc}&hl=es-419&gl=MX&ceid=MX:es-419"

        resp = requests.get(
            url,
            timeout=10,
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) LYLA/1.0"},
        )
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
        items: List[Dict[str, str]] = []
        for item in root.findall(".//item")[:max_results]:
            title = (item.findtext("title") or "").strip()
            pub_date = (item.findtext("pubDate") or "").strip()
            source = (item.findtext("source") or "").strip()
            link = (item.findtext("link") or "").strip()
            if title:
                items.append({
                    "title": title,
                    "source": source,
                    "pub_date": pub_date,
                    "link": link,
                })
        return items

    def _search_duckduckgo(self, query: str, max_results: int = 6) -> List[Dict[str, str]]:
        import requests

        headers = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"}
        resp = requests.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query, "kl": "mx-es"},
            timeout=10,
            headers=headers,
        )
        resp.raise_for_status()
        body = resp.text

        titles = re.findall(r'<a[^>]*class="[^"]*result__a[^"]*"[^>]*>([\s\S]*?)</a>', body)
        snippets = re.findall(r'<a[^>]*class="[^"]*result__snippet[^"]*"[^>]*>([\s\S]*?)</a>|<div[^>]*class="[^"]*result__snippet[^"]*"[^>]*>([\s\S]*?)</div>', body)

        items: List[Dict[str, str]] = []
        for idx, raw_t in enumerate(titles[:max_results]):
            title = self._clean_html(raw_t)
            snip = ""
            if idx < len(snippets):
                s_pair = snippets[idx]
                snip = self._clean_html(s_pair[0] or s_pair[1] or "")
            if title:
                items.append({"title": title, "snippet": snip})
        return items

    def web_search(self, query: str, max_results: int = 7) -> Dict[str, Any]:
        """Busca información o noticias recientes en internet de forma fiable."""
        q = (query or "").strip()
        if not q:
            return {"success": False, "output": "Consulta web vacía."}

        q_low = q.lower()
        is_news = any(w in q_low for w in ("noticia", "noticias", "titular", "titulares", "news", "hoy", "última hora"))
        errors: List[str] = []

        if is_news:
            try:
                news_items = self._search_google_news(q, max_results=max_results)
                if news_items:
                    lines = [
                        f"- {it['title']}" + (f" ({it['source']})" if it["source"] else "")
                        for it in news_items
                    ]
                    return {
                        "success": True,
                        "query": q,
                        "results": news_items,
                        "output": "\n".join(lines),
                    }
            except Exception as e:
                errors.append(f"Google News RSS: {e}")

        try:
            ddg_items = self._search_duckduckgo(q, max_results=max_results)
            if ddg_items:
                lines = [
                    f"- {it['title']}" + (f": {it['snippet']}" if it.get("snippet") else "")
                    for it in ddg_items
                ]
                return {
                    "success": True,
                    "query": q,
                    "results": ddg_items,
                    "output": "\n".join(lines),
                }
        except Exception as e:
            errors.append(f"DuckDuckGo: {e}")

        if not is_news:
            try:
                news_items = self._search_google_news(q, max_results=max_results)
                if news_items:
                    lines = [
                        f"- {it['title']}" + (f" ({it['source']})" if it["source"] else "")
                        for it in news_items
                    ]
                    return {
                        "success": True,
                        "query": q,
                        "results": news_items,
                        "output": "\n".join(lines),
                    }
            except Exception as e:
                errors.append(f"Google News RSS: {e}")

        err_msg = "; ".join(errors) if errors else "Sin resultados encontrados."
        return {
            "success": False,
            "query": q,
            "results": [],
            "output": f"No se pudo obtener resultados de internet ({err_msg}).",
        }

    def fetch_url(self, url: str, max_chars: int = 3500) -> Dict[str, Any]:
        """Descarga una página o feed RSS/texto y extrae su contenido legible."""
        import requests

        target = (url or "").strip()
        if not target.startswith(("http://", "https://")):
            return {"success": False, "output": f"URL inválida: {target}"}
        try:
            resp = requests.get(
                target,
                timeout=10,
                headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) LYLA/1.0"},
            )
            resp.raise_for_status()
            ctype = (resp.headers.get("content-type") or "").lower()
            text = resp.text
            if "xml" in ctype or target.endswith(".rss") or "<rss" in text[:400].lower():
                try:
                    root = ET.fromstring(text)
                    titles = [
                        f"- {(item.findtext('title') or '').strip()}"
                        for item in root.findall(".//item")[:10]
                        if (item.findtext("title") or "").strip()
                    ]
                    if titles:
                        return {"success": True, "url": target, "output": "\n".join(titles)}
                except Exception:
                    pass
            cleaned = self._clean_html(text)[:max_chars]
            return {"success": True, "url": target, "output": cleaned or "(Página sin texto legible)"}
        except Exception as e:
            return {"success": False, "url": target, "output": f"Error leyendo URL '{target}': {e}"}
