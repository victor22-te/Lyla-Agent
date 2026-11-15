import html as _html
import os
import re
import shlex
import shutil
import subprocess
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, Any, List, Optional


class TerminalTools:
    """
    Control de Terminal, Sistema de Archivos y Lanzamiento de Aplicaciones para LYLA 2099.
    Permite al agente ejecutar comandos en Arch Linux, gestionar carpetas/archivos y abrir apps.
    """

    def __init__(self, default_cwd: Optional[str] = None):
        self.default_cwd = Path(default_cwd or os.path.expanduser("~")).resolve()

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

    def run_command(self, cmd: str, timeout: int = 20, cwd: Optional[str] = None) -> Dict[str, Any]:
        """Ejecuta un comando de shell en Linux con timeout y protección de comandos destructivos."""
        cmd_clean = cmd.strip()
        if not cmd_clean:
            return {"success": False, "output": "Comando vacío", "returncode": -1}

        # Protección básica contra comandos catastróficos en el sistema
        dangerous_patterns = [
            r"\brm\s+-[rfR]*\s+/\s*$",
            r"\brm\s+-[rfR]*\s+/\*",
            r"\bmkfs\b",
            r":\(\)\s*\{\s*:\|:&\s*\};:",
            r"\bdd\s+if=.*of=/dev/sd",
        ]
        for pat in dangerous_patterns:
            if re.search(pat, cmd_clean):
                return {
                    "success": False,
                    "output": f"Comando bloqueado por el protocolo de seguridad de LYLA: '{cmd_clean}'",
                    "returncode": 1,
                }

        target_cwd = Path(cwd).expanduser().resolve() if cwd else self.default_cwd
        if not target_cwd.exists():
            target_cwd = Path(os.path.expanduser("~"))

        try:
            res = subprocess.run(
                cmd_clean,
                shell=True,
                cwd=str(target_cwd),
                capture_output=True,
                text=True,
                timeout=timeout,
                executable="/bin/bash",
            )
            out = res.stdout.strip()
            err = res.stderr.strip()
            combined = out if not err else (f"{out}\n{err}".strip() if out else err)
            return {
                "success": res.returncode == 0,
                "stdout": out,
                "stderr": err,
                "output": combined or "(Comando ejecutado sin salida)",
                "returncode": res.returncode,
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

        parts = shlex.split(cmd_target)
        if not parts:
            return {"success": False, "app": app_name, "message": "Nombre de aplicación inválido."}

        bin_name = parts[0]

        resolved = shutil.which(bin_name)
        if not resolved and Path(bin_name).exists():
            resolved = str(Path(bin_name).resolve())

        if not resolved:
            # Intentar con gtk-launch
            if shutil.which("gtk-launch"):
                try:
                    subprocess.Popen(
                        ["gtk-launch", bin_name],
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

        try:
            subprocess.Popen(
                parts,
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
