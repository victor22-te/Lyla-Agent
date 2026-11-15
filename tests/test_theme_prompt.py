import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from lyla.core.agent import LylaAgent
from lyla.core.themes import ThemeManager
from lyla.tools.terminal import TerminalTools


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ThemePromptTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix="lyla_test_"))
        self.fake_home = self.tmpdir / "home"
        self.fake_home.mkdir(parents=True)
        self.config_dir = self.tmpdir / "config"
        shutil.copytree(PROJECT_ROOT / "config", self.config_dir)
        shutil.copy(PROJECT_ROOT / "SKILLS.md", self.tmpdir / "SKILLS.md")
        self.db_path = self.tmpdir / "test_memory.db"
        self.settings_file = self.config_dir / "settings.yaml"
        self.themes_dir = self.config_dir / "themes"

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _make_agent(self):
        with (
            patch("pathlib.Path.home", return_value=self.fake_home),
            patch("lyla.core.themes.apply_desktop_theme"),
        ):
            agent = LylaAgent.__new__(LylaAgent)
            # Re-use Config structure pointed at temp dir
            from lyla.core.config import Config
            from lyla.core.tracker import ResourceTracker
            from lyla.memory.manager import MemoryManager
            from lyla.providers.router import LLMRouter
            from lyla.tools.calendar import CalendarManager
            from lyla.tools.system import SystemTools
            from lyla.tools.terminal import TerminalTools

            cfg = Config()
            cfg.base_dir = self.tmpdir
            cfg.config_dir = self.config_dir
            cfg.declarative_path = self.config_dir
            cfg.episodic_db_path = self.db_path
            cfg.themes_dir = self.themes_dir
            cfg.settings_file = self.settings_file
            cfg.audio_enabled = False
            cfg.gemini_api_key = ""
            cfg.groq_api_key = ""

            agent.config = cfg
            agent.tracker = ResourceTracker(db_path=self.db_path)
            agent.embedder = None
            agent.themes = ThemeManager(
                themes_dir=self.themes_dir,
                settings_file=self.settings_file,
                default_id="spider-man-2099",
            )
            agent.memory = MemoryManager(
                config_dir=self.config_dir,
                db_path=self.db_path,
                max_turns=10,
                embedder=None,
            )
            agent.router = LLMRouter(cfg, agent.tracker)
            agent.tts = None
            agent.stt = None
            agent.capture = None
            agent.calendar = CalendarManager(config_dir=self.config_dir, db_path=self.db_path)
            agent.system = SystemTools()
            agent.terminal = TerminalTools()
            agent._last_prompt_theme_id = agent.themes.active_id
            return agent

    def test_find_all_five_modes_and_aliases(self):
        with (
            patch("pathlib.Path.home", return_value=self.fake_home),
            patch("lyla.core.themes.apply_desktop_theme"),
        ):
            tm = ThemeManager(self.themes_dir, self.settings_file)

        cases = {
            "venom": "symbiote",
            "simbionte": "symbiote",
            "2099": "spider-man-2099",
            "spiderman 2099": "spider-man-2099",
            "miles": "miles-morales",
            "clasico": "spider-man-classic",
            "peter parker": "spider-man-classic",
            "solo lyla": "lyla-default",
            "lyla clasico": "lyla-default",
            "lyla": "lyla-default",
        }
        for query, expected_id in cases.items():
            found = tm.find(query)
            self.assertIsNotNone(found, f"No se encontró tema para '{query}'")
            self.assertEqual(found.id, expected_id, f"'{query}' resolvió a '{found.id}' en vez de '{expected_id}'")

    def test_system_prompt_reflects_every_theme(self):
        agent = self._make_agent()
        expected_snippets = {
            "spider-man-2099": "Soy LYLA (2099), tu asistente holográfica de Alchemax",
            "miles-morales": "Soy LYLA (modo Miles Morales)",
            "symbiote": "Soy LYLA, tu simbionte digital",
            "spider-man-classic": "tu amigable vecina asistente digital",
            "lyla-default": "Soy LYLA, tu asistente digital clásica",
        }

        with (
            patch("pathlib.Path.home", return_value=self.fake_home),
            patch("lyla.core.themes.apply_desktop_theme"),
        ):
            for theme_id, snippet in expected_snippets.items():
                agent.set_theme(theme_id)
                prompt = agent.build_system_prompt("quién eres?")
                self.assertIn(f"`{theme_id}`", prompt)
                self.assertIn(snippet, prompt)
                self.assertNotIn("enlace neuronal 2099", prompt)

    def test_detects_external_theme_change_from_disk(self):
        agent = self._make_agent()
        with (
            patch("pathlib.Path.home", return_value=self.fake_home),
            patch("lyla.core.themes.apply_desktop_theme"),
        ):
            agent.set_theme("spider-man-2099")
            agent._last_prompt_theme_id = "spider-man-2099"
            # Simular otro proceso escribiendo active-theme.json
            time.sleep(0.02)
            ext_file = self.fake_home / ".config" / "lyla" / "active-theme.json"
            ext_file.write_text(json.dumps({"id": "symbiote"}), encoding="utf-8")
            os.utime(ext_file, None)

            prompt = agent.build_system_prompt("hola")
            self.assertEqual(agent.themes.active_id, "symbiote")
            self.assertIn("Soy LYLA, tu simbionte digital", prompt)
            self.assertIn("CAMBIO DE TEMA EN VIVO DETECTADO", prompt)

    def test_process_message_passes_updated_system_prompt_and_handles_theme_set(self):
        agent = self._make_agent()
        captured_prompts = []

        def fake_generate(system_prompt, history, user_message):
            captured_prompts.append(system_prompt)
            if "cambia" in user_message.lower():
                return "Cambiando ahora. [THEME_SET: venom]", "mock"
            return "Respuesta de prueba", "mock"

        agent.router.generate = fake_generate

        with (
            patch("pathlib.Path.home", return_value=self.fake_home),
            patch("lyla.core.themes.apply_desktop_theme"),
        ):
            agent.set_theme("lyla-default")
            agent._last_prompt_theme_id = "lyla-default"
            agent.process_message("Hola, ¿quién eres?")
            self.assertIn("Soy LYLA, tu asistente digital clásica", captured_prompts[-1])
            self.assertNotIn("CAMBIO DE TEMA EN VIVO DETECTADO", captured_prompts[-1])

            # Cambiar UI a symbiote y mandar siguiente mensaje
            agent.set_theme("symbiote")
            agent.process_message("¿Y ahora quién eres?")
            self.assertIn("Soy LYLA, tu simbionte digital", captured_prompts[-1])
            self.assertIn("CAMBIO DE TEMA EN VIVO DETECTADO", captured_prompts[-1])

            # Verificar tag [THEME_SET: ...] en sentido inverso
            agent.set_theme("spider-man-2099")
            agent._last_prompt_theme_id = "spider-man-2099"
            reply = agent.process_message("cambia el tema a venom")
            self.assertEqual(agent.themes.active_id, "symbiote")
            self.assertIn("Simbionte (Venom)", reply)

    def test_terminal_remaps_nonexistent_home_user_and_runtime_shows_real_paths(self):
        fake_user_home = self.tmpdir / "real_home"
        fake_user_home.mkdir(parents=True)
        term = TerminalTools(default_cwd=str(fake_user_home))

        # Simula el fallo exacto visto con Groq al adivinar /home/victor/Escritorio/...
        dir_res = term.create_directory("/home/victor/Escritorio/clasificación")
        self.assertTrue(dir_res["success"], dir_res)
        self.assertEqual(Path(dir_res["path"]), fake_user_home / "Escritorio" / "clasificación")

        wf_res = term.write_file(
            "/home/victor/Escritorio/clasificación/dogcat_classifier.py",
            "print('ok')\n",
        )
        self.assertTrue(wf_res["success"], wf_res)
        self.assertTrue((fake_user_home / "Escritorio" / "clasificación" / "dogcat_classifier.py").exists())

        # Verifica que el system prompt exponga el usuario y HOME reales, y que
        # _handle_system_actions funcione incluso si el modelo solo devuelve etiquetas
        agent = self._make_agent()
        agent.terminal = term
        with (
            patch("pathlib.Path.home", return_value=self.fake_home),
            patch("lyla.core.themes.apply_desktop_theme"),
        ):
            prompt = agent.build_system_prompt("crea archivo")
        self.assertIn(f"HOME `{self.fake_home}`", prompt)
        self.assertIn("NUNCA inventes rutas como `/home/victor/...`", prompt)

        out = agent._handle_system_actions(
            "[MKDIR: /home/victor/Escritorio/clasificación]\n"
            "[WRITE_FILE: /home/victor/Escritorio/clasificación/app.py <<EOF\r\nx = 1\r\nEOF]"
        )
        self.assertFalse(out.startswith("\n"))
        self.assertTrue((fake_user_home / "Escritorio" / "clasificación" / "app.py").exists())

    def test_format_speech_text_omits_tech_logs_and_slashes(self):
        sample = (
            "Listo, he procesado la creación del directorio `~/Escritorio/clasificación` "
            "y el archivo `dogcat_classifier.py`.\n\n"
            "    [Directorio] Directorio creado o ya existente: /home/spider-man/Escritorio/clasificación\n"
            "    [Código] Archivo guardado en /home/spider-man/Escritorio/clasificación/dogcat_classifier.py (127 líneas)."
        )
        spoken = LylaAgent.format_speech_text(sample)
        self.assertNotIn("/", spoken)
        self.assertNotIn("Directorio", spoken)
        self.assertNotIn("127 líneas", spoken)
        self.assertIn("Escritorio, clasificación", spoken)
        self.assertIn("dogcat classifier.py", spoken)

        # Solo etiquetas técnicas -> fallback corto
        only_logs = "  [Código] Archivo guardado en /home/spider-man/Escritorio/a.py (10 líneas)."
        self.assertEqual(LylaAgent.format_speech_text(only_logs), "Listo, acción completada.")

    def test_extract_bracket_tags_handles_nested_brackets_in_exec(self):
        raw = (
            "Consultando titulares.\n\n"
            '[EXEC: curl -s "https://news.google.com/rss?hl=es-419&gl=MX&ceid=MX:es-419" '
            '| python3 -c "import sys, xml.etree.ElementTree as ET; root = ET.fromstring(sys.stdin.read()); '
            "print('\\n'.join(f'• {i.find(\\\"title\\\").text}' for i in root.findall('.//item')[:7]))\"]"
        )
        cmds, cleaned = LylaAgent._extract_bracket_tags(raw, "EXEC")
        self.assertEqual(len(cmds), 1)
        self.assertIn("[:7]))", cmds[0])
        self.assertEqual(cleaned.strip(), "Consultando titulares.")

    def test_web_search_synthesizes_answer_for_user(self):
        agent = self._make_agent()
        calls = []

        def fake_generate(system_prompt, history, user_message):
            calls.append(user_message)
            if len(calls) == 1:
                return "Consultando noticias... [WEB_SEARCH: noticias de México hoy]", "mock"
            return "Hoy en México destacan estas noticias: titular uno y titular dos.", "mock"

        agent.router.generate = fake_generate
        with (
            patch("pathlib.Path.home", return_value=self.fake_home),
            patch("lyla.core.themes.apply_desktop_theme"),
            patch.object(
                agent.terminal,
                "web_search",
                return_value={"success": True, "output": "- Titular uno (El Universal)\n- Titular dos (Reforma)"},
            ) as mock_ws,
        ):
            reply = agent.process_message("Dime las noticias de México hoy. Busca en internet.")

        mock_ws.assert_called_once_with("noticias de México hoy")
        self.assertEqual(len(calls), 2)
        self.assertIn("Titular uno", calls[1])
        self.assertEqual(reply, "Hoy en México destacan estas noticias: titular uno y titular dos.")


if __name__ == "__main__":
    unittest.main()
