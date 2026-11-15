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

    def test_cmd_wallpaper_and_exec_fallback(self):
        agent = self._make_agent()
        with patch.object(
            agent.system,
            "cycle_wallpaper",
            side_effect=[
                {"message": "Fondo cambiado", "type": "image", "path": "/tmp/a.jpg"},
                {"message": "Fondo animado aplicado", "type": "video", "path": "/tmp/b.mp4"},
                {"message": "Siguiente fondo", "type": "image", "path": "/tmp/c.jpg"},
            ],
        ) as mock_wall, patch.object(agent.terminal, "run_command") as mock_bash:
            out1 = agent._handle_system_actions("Cambiando fondo.\n[CMD: /wallpaper]")
            out2 = agent._handle_system_actions("[CMD: /wallpaper animado]")
            # Si el LLM emite [EXEC: /wallpaper] en lugar de [CMD: /wallpaper], debe redirigirse
            out3 = agent._handle_system_actions("[EXEC: /wallpaper]")

        mock_bash.assert_not_called()
        self.assertEqual(
            mock_wall.call_args_list,
            [
                ((), {"target_filter": None}),
                ((), {"target_filter": "animado"}),
                ((), {"target_filter": None}),
            ],
        )
        self.assertIn("[Fondo] Fondo cambiado", out1)
        self.assertIn("[Fondo] Fondo animado aplicado", out2)
        self.assertIn("[Fondo] Siguiente fondo", out3)

    def test_system_cycle_wallpaper_target_filter(self):
        from lyla.tools.system import SystemTools

        sys_tools = SystemTools()
        sample_walls = [
            {"type": "image", "path": "/tmp/classic.jpg", "name": "classic.jpg"},
            {"type": "video", "path": "/tmp/2099-loop.mp4", "name": "2099-loop.mp4"},
            {"type": "image", "path": "/tmp/Spiderman wallpaper 4k.jpeg", "name": "Spiderman wallpaper 4k.jpeg"},
        ]
        fake_cp = type("CP", (), {"stdout": "[]", "returncode": 0})()
        with (
            patch.object(sys_tools, "get_available_wallpapers", return_value=sample_walls),
            patch("shutil.which", return_value="/usr/bin/tool"),
            patch("time.sleep") as mock_sleep,
            patch("subprocess.run", return_value=fake_cp) as mock_run,
        ):
            res_anim = sys_tools.cycle_wallpaper(target_filter="animado")
            self.assertTrue(res_anim["success"])
            self.assertEqual(res_anim["item"]["type"], "video")
            self.assertEqual(res_anim["item"]["name"], "2099-loop.mp4")

            res_stat = sys_tools.cycle_wallpaper(target_filter="estatico")
            self.assertEqual(res_stat["item"]["type"], "image")
            self.assertEqual(res_stat["item"]["name"], "Spiderman wallpaper 4k.jpeg")
            mock_sleep.assert_called_once()

            cmds = [call.args[0] for call in mock_run.call_args_list]
            self.assertIn(["gnome-extensions", "enable", "hanabi-extension@jeffshee.github.io"], cmds)
            self.assertIn(["gnome-extensions", "disable", "hanabi-extension@jeffshee.github.io"], cmds)
            self.assertIn(["pkill", "-f", r"hanabi-extension.*renderer/renderer\.js"], cmds)
            self.assertIn(
                [
                    "gsettings", "set", "org.gnome.desktop.background", "picture-uri",
                    "file:///tmp/Spiderman%20wallpaper%204k.jpeg",
                ],
                cmds,
            )

            res_named = sys_tools.cycle_wallpaper(target_filter="classic")
            self.assertEqual(res_named["item"]["name"], "classic.jpg")

        # Si Hanabi ya está activa, pasar a otro video solo actualiza video-path
        fake_enabled = type("CP", (), {"stdout": "['hanabi-extension@jeffshee.github.io']", "returncode": 0})()
        with (
            patch.object(sys_tools, "get_available_wallpapers", return_value=sample_walls),
            patch("shutil.which", return_value="/usr/bin/tool"),
            patch("subprocess.run", return_value=fake_enabled) as mock_run_en,
        ):
            res_anim2 = sys_tools.cycle_wallpaper(target_filter="animado")
            self.assertTrue(res_anim2["success"])
            cmds2 = [call.args[0] for call in mock_run_en.call_args_list]
            self.assertNotIn(["gnome-extensions", "enable", "hanabi-extension@jeffshee.github.io"], cmds2)
            self.assertNotIn(["pkill", "-f", r"hanabi-extension.*renderer/renderer\.js"], cmds2)

        with patch.object(sys_tools, "get_available_wallpapers", return_value=[]):
            res_empty = sys_tools.cycle_wallpaper()
            self.assertFalse(res_empty["success"])

    def test_cmd_info_triggers_synthesis_and_actions_execute(self):
        agent = self._make_agent()
        calls = []

        def fake_generate(system_prompt, history, user_message):
            calls.append(user_message)
            if len(calls) == 1:
                return "Consultando estado... [CMD: /status]", "mock"
            return "Tu modelo activo es mock y tienes toda la cuota libre.", "mock"

        agent.router.generate = fake_generate
        with (
            patch("pathlib.Path.home", return_value=self.fake_home),
            patch("lyla.core.themes.apply_desktop_theme"),
        ):
            reply = agent.process_message("¿Cómo va la cuota de los modelos?")

        self.assertEqual(len(calls), 2)
        self.assertIn("STATUS DE MODELOS CLOUD", calls[1])
        self.assertEqual(reply, "Tu modelo activo es mock y tienes toda la cuota libre.")

        # Memoria (/recordar, /memory, /olvidar), móvil, modelo y /voice en handle_hud_input
        with (
            patch("pathlib.Path.home", return_value=self.fake_home),
            patch("lyla.core.themes.apply_desktop_theme"),
            patch.object(agent.system, "ping_mobile", return_value="Ping enviado a Pixel") as mock_mob,
        ):
            rec_out = agent._handle_system_actions("[CMD: /recordar mi color favorito es azul]")
            self.assertIn("Guardado en memoria episódica", rec_out)

            mob_out = agent._handle_system_actions("[CMD: /mobile Revisa el HUD]")
            mock_mob.assert_called_once_with("Revisa el HUD")
            self.assertIn("[Móvil]   Ping enviado a Pixel", mob_out)

            # [CMD: /memory] debe generar info_observations
            _, info_obs = agent._execute_system_actions("[CMD: /memory]")
            self.assertEqual(len(info_obs), 1)
            self.assertIn("mi color favorito es azul", info_obs[0])

            del_out = agent._handle_system_actions("[CMD: /olvidar color favorito]")
            self.assertIn("Olvidado(s)", del_out)

            # [CMD: /model groq] cambia el proveedor activo
            mod_out = agent._handle_system_actions("[CMD: /model groq]")
            self.assertIn("[Modelo]", mod_out)
            self.assertEqual(agent.router.get_active_model()[0], "groq")

            # [CMD: /voice] desde lenguaje natural sincroniza voice_enabled en handle_hud_input
            agent.router.generate = lambda **kw: ("Silencio activado. [CMD: /voice]", "mock")
            hud_res = agent.handle_hud_input("desactiva la voz", voice_enabled=True)
            self.assertFalse(hud_res["voice_enabled"])
            self.assertFalse(hud_res["speak"])

            # Comando desconocido no hace recursión infinita
            unk_out = agent._handle_system_actions("[CMD: /no_existe]")
            self.assertIn("Comando interno desconocido", unk_out)

        # Limpieza TTS de nuevas etiquetas técnicas
        spoken = LylaAgent.format_speech_text("Listo, cambié el fondo.\n\n  [Fondo]   Imagen aplicada: /home/spider-man/Imágenes/a.jpg")
        self.assertEqual(spoken, "Listo, cambié el fondo.")


if __name__ == "__main__":
    unittest.main()
