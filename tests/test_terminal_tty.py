import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lyla.core.agent import LylaAgent
from lyla.tools.terminal import TerminalTools


class TerminalTTYTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix="lyla_term_test_"))
        self.tools = TerminalTools(default_cwd=str(self.tmpdir))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_interactive_command_detection(self):
        # TUI / AI CLI / REPL interactivos
        self.assertTrue(self.tools.is_interactive_command("agy"))
        self.assertTrue(self.tools.is_interactive_command("agy -c"))
        self.assertTrue(self.tools.is_interactive_command("agy --continue"))
        self.assertTrue(self.tools.is_interactive_command("cd ~/Proyectos && agy"))
        self.assertTrue(self.tools.is_interactive_command("FOO=1 nvim app.py"))
        self.assertTrue(self.tools.is_interactive_command("htop"))
        self.assertTrue(self.tools.is_interactive_command("ls -la | less"))
        self.assertTrue(self.tools.is_interactive_command("python3"))
        self.assertTrue(self.tools.is_interactive_command("ssh user@host"))

        # Modos no interactivos (deben ejecutarse capturando salida normalmente)
        self.assertFalse(self.tools.is_interactive_command("agy --help"))
        self.assertFalse(self.tools.is_interactive_command("agy -p 'dime hola'"))
        self.assertFalse(self.tools.is_interactive_command("agy --print 'hola'"))
        self.assertFalse(self.tools.is_interactive_command("agy models"))
        self.assertFalse(self.tools.is_interactive_command("ls -la"))
        self.assertFalse(self.tools.is_interactive_command("top -bn1"))
        self.assertFalse(self.tools.is_interactive_command("echo 'print(1)' | python3"))
        self.assertFalse(self.tools.is_interactive_command("python3 -c 'print(1)'"))
        self.assertFalse(self.tools.is_interactive_command("ssh user@host uptime"))
        self.assertFalse(self.tools.is_interactive_command("echo \"agy | vim\""))

    def test_tty_error_detection(self):
        bubbletea_err = (
            "CLI error: bubbletea: error opening TTY: bubbletea: could not open TTY: "
            "open /dev/tty: no such device or address"
        )
        self.assertTrue(self.tools.has_tty_error(bubbletea_err))
        self.assertTrue(self.tools.has_tty_error("stdin is not a terminal"))
        self.assertFalse(self.tools.has_tty_error("command not found"))

    def test_run_command_launches_kitty_for_interactive_when_enabled(self):
        with (
            patch("shutil.which", side_effect=lambda name, path=None: "/usr/bin/kitty" if name == "kitty" else None),
            patch("subprocess.Popen") as mock_popen,
        ):
            res = self.tools.run_command("agy", launch_interactive_in_terminal=True)

        self.assertTrue(res["success"])
        self.assertTrue(res.get("launched_terminal"))
        self.assertEqual(res.get("terminal"), "kitty")
        mock_popen.assert_called_once()
        argv = mock_popen.call_args.args[0]
        self.assertEqual(argv[:4], ["kitty", "--directory", str(self.tmpdir), "-e"])
        self.assertEqual(mock_popen.call_args.kwargs["env"]["LYLA_TERM_CMD"], "agy")

    def test_run_command_fallback_on_tty_error_when_enabled(self):
        fake_cp = subprocess.CompletedProcess(
            args="custom-tui",
            returncode=1,
            stdout="",
            stderr="CLI error: bubbletea: could not open TTY: open /dev/tty: no such device or address",
        )
        with (
            patch("subprocess.run", return_value=fake_cp) as mock_run,
            patch("shutil.which", side_effect=lambda name, path=None: "/usr/bin/kitty" if name == "kitty" else None),
            patch("subprocess.Popen") as mock_popen,
        ):
            res = self.tools.run_command("custom-tui", launch_interactive_in_terminal=True)

        mock_run.assert_called_once()
        mock_popen.assert_called_once()
        self.assertTrue(res["success"])
        self.assertTrue(res.get("launched_terminal"))

    def test_run_command_background_exec_does_not_spawn_terminal(self):
        with patch("subprocess.Popen") as mock_popen:
            res = self.tools.run_command("agy", launch_interactive_in_terminal=False)

        mock_popen.assert_not_called()
        self.assertFalse(res["success"])
        self.assertTrue(res.get("needs_tty"))

    def test_open_app_launches_tui_binary_in_terminal(self):
        with (
            patch("shutil.which", side_effect=lambda name, path=None: f"/usr/bin/{name}" if name in {"agy", "kitty"} else None),
            patch("subprocess.Popen") as mock_popen,
        ):
            res = self.tools.open_app("agy")

        self.assertTrue(res["success"])
        self.assertIn("kitty", res["message"])
        mock_popen.assert_called_once()
        self.assertEqual(mock_popen.call_args.kwargs["env"]["LYLA_TERM_CMD"], "/usr/bin/agy")

    def test_agent_hud_run_command_uses_terminal_launch(self):
        agent = LylaAgent.__new__(LylaAgent)
        agent.terminal = self.tools
        agent.tts = None

        with patch.object(
            agent.terminal,
            "run_command",
            return_value={
                "success": True,
                "launched_terminal": True,
                "terminal": "kitty",
                "output": "Comando interactivo lanzado en una nueva ventana de kitty.",
                "returncode": 0,
            },
        ) as mock_run:
            out = agent.handle_hud_input("/run agy", voice_enabled=False)

        mock_run.assert_called_once_with("agy", launch_interactive_in_terminal=True)
        self.assertIn("[Terminal: `agy`]", out["text"])
        self.assertIn("kitty", out["text"])


if __name__ == "__main__":
    unittest.main()
