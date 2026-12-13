"""Herdr の接続先と自動切断を実際の SSH 接続なしで確認する。"""

from pathlib import Path
import subprocess as sp
import json
import tomllib
import types
import unittest
from unittest.mock import Mock, patch
from contextlib import redirect_stdout
from io import StringIO

ROOT = Path(__file__).resolve().parents[1] / "home"
HERDR = ROOT / "dot_config" / "herdr"


def render(path, os_name, hostname, kernel=""):
    # 現在のユーザー設定を変更せずに各端末のプロファイルを再現する。
    data = json.dumps(dict(os=os_name, hostname=hostname, kernel={"osrelease": kernel}))
    template = ('{{ with dict "chezmoi" (fromJson `' + data + '`) "envs" .envs }}'
                + path.read_text(encoding="utf-8") + "{{ end }}")
    return sp.check_output(
        ["chezmoi", "--source", str(ROOT), "execute-template"],
        input=template, encoding="utf-8",
    )


def menu_module(os_name="windows", hostname="pc", kernel=""):
    mod = types.ModuleType("machines")
    mod.__file__ = str(HERDR / "machines.py.tmpl")
    code = render(Path(mod.__file__), os_name, hostname, kernel)
    exec(compile(code, mod.__file__, "exec"), mod.__dict__)
    return mod


def row(host, enabled=False, session="default"):
    return dict(id=host, target=host, session=session, enabled=enabled, selected=False)


class MenuTest(unittest.TestCase):
    def test_profiles(self):
        for os_name, host, kernel, expected in [
            ("windows", "pc", "", ["surface-go3", "raspi4"]),
            ("linux", "pc", "microsoft", ["surface-go3", "raspi4"]),
            ("linux", "surface-go3", "", ["local-pc"]),
            ("linux", "raspi4", "", []),
            ("linux", "other", "", []),
            ("darwin", "mac", "", []),
        ]:
            with self.subTest(host=host, kernel=kernel):
                args = os_name, host, kernel
                cfg = tomllib.loads(render(HERDR / "config.toml.tmpl", *args))
                actions = cfg.get("keys", {}).get("command", [])
                self.assertEqual([a["key"] for a in actions if a["key"] == "prefix+m"],
                                 ["prefix+m"] if expected else [])
                if expected:
                    self.assertEqual(menu_module(*args).TARGETS, expected)
                else:
                    self.assertEqual(render(HERDR / "machines.py.tmpl", *args), "")

    def operate(self, mod, key, rows):
        mod.machine = Mock(return_value=json.dumps(rows))
        def keypress(choices):
            mod.draw(choices, 52, 10)
            return key
        mod.key = keypress
        text = StringIO()
        with redirect_stdout(text), patch.object(mod.sp, "Popen"):
            mod.menu()
        self.assertEqual(mod.machine.call_args_list[0].args, ("list", "--json"))
        return text.getvalue(), [c.args for c in mod.machine.call_args_list[1:]]

    def test_unregistered_and_nondefault(self):
        for key in ("1", "3", "\x1b"):
            text, commands = self.operate(menu_module(), key, [
                row("local-pc"), row("surface-go3"), row("raspi4", session="other")])
            self.assertIn("[2] surface-go3", text)
            self.assertNotIn("raspi4", text)
            self.assertNotIn("[1]", text)
            self.assertEqual(commands, [])

    def test_surface_only_offers_windows(self):
        mod = menu_module("linux", "SurfaceGo3")
        rows = [row("raspi4", True), row("local-pc", True)]
        text, commands = self.operate(mod, "0", rows)
        self.assertNotIn("raspi4", text)
        self.assertEqual(commands, [("disable", "local-pc")])
        self.assertEqual(self.operate(mod, "3", rows)[1], [])

    def test_wsl_shortcuts(self):
        mod = menu_module("linux", "pc", "microsoft")
        text, commands = self.operate(mod, "3", [row("raspi4")])
        self.assertIn("[3] raspi4", text)
        self.assertEqual(commands, [("enable", "raspi4")])
        with patch.object(mod, "WINDOWS", False), patch.object(mod.sp, "run") as ps:
            ps.return_value.stdout = "11 1 herdr\n12 11 ssh.exe\n13 45 ssh"
            self.assertEqual(mod.clients(), {"11"})

    def test_click_and_key(self):
        mod = menu_module()
        with redirect_stdout(StringIO()):
            buttons = mod.draw({"2": row("surface-go3"), "3": row("raspi4", True)}, 52, 10)
        for x, y, expected in [(2, 3, "2"), (48, 3, "2"), (11, 5, "3"),
                               (5, 7, "0"), (36, 7, "\033")]:
            with self.subTest(button=expected, column=x):
                sequence = f"\033[<0;{x};{y}M\033[<0;{x};{y}m"
                self.assertEqual(mod.choose(Mock(side_effect=sequence), buttons), expected)
        for key in "023":
            self.assertEqual(mod.choose(Mock(side_effect=[key]), buttons), key)
        self.assertEqual(mod.choose(Mock(side_effect=["\033", ""]), buttons), "\033")

    def test_small_window(self):
        mod = menu_module("linux", "SurfaceGo3")
        for width in (24, 30, 31, 39, 52):
            with self.subTest(width=width), redirect_stdout(StringIO()) as out:
                mod.draw({"1": row("local-pc")}, width, 10)
                self.assertIn("Ctrl+B w", out.getvalue())
                self.assertIn("90秒で切断", out.getvalue())
                if width >= 31:
                    self.assertIn("左の一覧をクリック", out.getvalue())

    def test_no_click_through(self):
        mod = menu_module()
        with redirect_stdout(StringIO()):
            buttons = mod.draw({"1": row("local-pc")}, 40, 9)
        for seq in ["\033[<0;4;3M\033[<0;4;7m", "\033[<0;4;3m",
                    "\033[<0;6;5M\033[<0;6;5m", "\033[<64;5;3M", "\033[<2;7;3M",
                    "\033[A", "\033[<0;4;3M\033[<0;4;4m"]:
            with self.subTest(event=seq):
                self.assertEqual(mod.choose(Mock(side_effect=seq+"x"), buttons), "x")

    def test_disconnect(self):
        for state, times, clients in [
            ([False, False], [0, 89, 90], []),
            ([True, False], [0, 9], [{1}]),
            ([True, True, True], [0, 7, 13, 19], [{1, 2}, {1}, {1}]),
        ]:
            mod = menu_module()
            mod.profiles = Mock(side_effect=[
                {"id": {"enabled": True, "selected": selected}} for selected in state])
            mod.time = Mock()
            mod.time.monotonic.side_effect = times
            mod.clients = Mock(side_effect=clients)
            mod.machine = Mock()
            mod.watch("id")
            self.assertEqual(mod.profiles.call_count, len(state))
            mod.machine.assert_called_once_with("disable", "id")


if __name__ == "__main__":
    unittest.main()
