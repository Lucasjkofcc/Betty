"""Testes dos módulos da rodada 2: plugins, arquivos, aprendizado, contexto,
navegação, configuração e contexto de tela. Nada aqui toca hardware, rede ou
os dados reais do usuário."""

import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from betty import aprendizado, arquivos, configuracao, contexto, navegacao, plugins
from betty.sistema_operacional import Window, screen_context


def fake_app(**extra):
    b = SimpleNamespace(responder=MagicMock(), _output=SimpleNamespace(sink=None),
                        pending_plugin_action=None)
    for key, value in extra.items():
        setattr(b, key, value)
    return b


class PluginTests(unittest.TestCase):
    def test_validate_reasons(self):
        ok = plugins.Plugin("a", "1", "x")
        self.assertEqual(plugins.validate(ok), "")
        self.assertIn("API", plugins.validate(plugins.Plugin("a", "1", "x", api_version=99)))
        self.assertIn("permissão", plugins.validate(plugins.Plugin("a", "1", "x", permission="root")))
        self.assertIn("dependências",
                      plugins.validate(plugins.Plugin("a", "1", "x", requires=("modulo_que_nao_existe_xyz",))))
        with patch.dict(os.environ, {"BETTY_PLUGINS_DISABLED": "A, b"}):
            self.assertIn("DISABLED", plugins.validate(ok))
        sem_matches = plugins.Plugin("c", "1", "x", permission=plugins.CONFIRM, text_handler=lambda *a: True)
        self.assertIn("matches", plugins.validate(sem_matches))

    def test_failures_are_isolated_and_plugin_disabled_after_limit(self):
        item = plugins.LoadedPlugin(plugins.Plugin("ruim", "1", "x"), "teste")

        def boom(b, comando, normalized):
            raise RuntimeError("quebrou")

        guarded = plugins._guard(item, boom)
        b = fake_app()
        with patch("betty.app_logging.log_event"):
            for _ in range(plugins.MAX_FAILURES):
                self.assertTrue(guarded(b, "x", "x"))
        self.assertFalse(item.enabled)
        self.assertFalse(guarded(b, "x", "x"))  # desativado: não roda mais

    def test_owner_only_refuses_remote_commands(self):
        item = plugins.LoadedPlugin(plugins.Plugin("dono", "1", "x", permission=plugins.OWNER_ONLY), "t")
        handler = MagicMock(return_value=True)
        b = fake_app(_output=SimpleNamespace(sink=lambda t: None))
        self.assertTrue(plugins._guard(item, handler)(b, "x", "x"))
        handler.assert_not_called()

    def test_confirm_permission_waits_for_confirmation(self):
        handler = MagicMock(return_value=True)
        handler.matches = lambda normalized: normalized == "faz algo"
        item = plugins.LoadedPlugin(plugins.Plugin("conf", "1", "x", permission=plugins.CONFIRM), "t")
        b = fake_app()
        guarded = plugins._guard(item, handler)
        self.assertFalse(guarded(b, "outra coisa", "outra coisa"))
        self.assertTrue(guarded(b, "faz algo", "faz algo"))
        handler.assert_not_called()
        self.assertTrue(plugins._pending_handler(b, "confirmar plugin", "confirmar plugin"))
        handler.assert_called_once()

    def test_example_plugin_loads(self):
        loaded = plugins.load_all(force=True)
        self.assertIn("pomodoro", loaded)
        self.assertTrue(loaded["pomodoro"].enabled, loaded["pomodoro"].reason)


class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name).resolve()
        self.patch = patch.object(arquivos, "home", return_value=self.home)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_paths_outside_home_are_refused(self):
        with self.assertRaises(arquivos.FileError):
            arquivos.safe_path("/etc/passwd")
        with self.assertRaises(arquivos.FileError):
            arquivos.safe_path(self.home / ".." / "fora")
        self.assertEqual(arquivos.safe_path("docs"), self.home / "docs")

    def test_duplicates_by_content(self):
        (self.home / "a.bin").write_bytes(b"x" * 2048)
        (self.home / "b.bin").write_bytes(b"x" * 2048)
        (self.home / "c.bin").write_bytes(b"y" * 2048)
        groups = arquivos.find_duplicates(self.home)
        self.assertEqual([sorted(p.name for p in g) for g in groups], [["a.bin", "b.bin"]])

    def test_organize_never_overwrites_and_skips_partial(self):
        downloads = self.home / "Downloads"
        (downloads / "Imagens").mkdir(parents=True)
        (downloads / "foto.png").write_bytes(b"novo")
        (downloads / "Imagens" / "foto.png").write_bytes(b"antigo")
        (downloads / "filme.mkv.part").write_bytes(b"incompleto")
        old = time.time() - 3600
        for p in downloads.iterdir():
            os.utime(p, (old, old))
        plan = arquivos.plan_downloads(downloads)
        self.assertEqual([src.name for src, _ in plan], ["foto.png"])
        moved = arquivos.apply_plan(plan)
        self.assertEqual(moved[0].name, "foto (1).png")
        self.assertEqual((downloads / "Imagens" / "foto.png").read_bytes(), b"antigo")
        self.assertTrue((downloads / "filme.mkv.part").exists())

    def test_zip_with_path_traversal_is_refused(self):
        bad = self.home / "ruim.zip"
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("../../fora.txt", "x")
        with self.assertRaises(arquivos.FileError):
            arquivos.extract(str(bad))
        self.assertFalse((self.home.parent / "fora.txt").exists())

    def test_compress_and_extract_roundtrip(self):
        folder = self.home / "projeto"
        folder.mkdir()
        (folder / "nota.txt").write_text("oi", encoding="utf-8")
        archive = arquivos.compress(str(folder))
        target = arquivos.extract(str(archive), str(self.home / "saida"))
        self.assertEqual((target / "projeto" / "nota.txt").read_text(encoding="utf-8"), "oi")


class LearnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = [time.mktime((2026, 12, 1, 9, 0, 0, 0, 0, -1))]
        self.learner = aprendizado.Learner(Path(self.tmp.name) / "a.db", clock=lambda: self.now[0],
                                           enabled=lambda: True)

    def tearDown(self):
        self.learner.close()
        self.tmp.cleanup()

    def test_signature_skips_credentials(self):
        self.assertIsNone(aprendizado.signature("login ana@example.com senha123"))
        self.assertEqual(aprendizado.signature("Betty, aumenta o volume em 10"), "aumenta o volume em #")

    def test_automation_suggestion_after_repeats_on_different_days(self):
        for day in range(4):
            self.now[0] += 86400
            self.learner.record_command("abre o spotify", ok=True)
        sugestoes = self.learner.automation_suggestions()
        self.assertTrue(sugestoes)
        self.assertIn("abre o spotify", sugestoes[0])

    def test_solutions_and_errors(self):
        self.learner.remember_solution("wifi caiu", "reinicie o roteador")
        self.assertEqual(self.learner.find_solutions("o wifi caiu de novo")[0]["solution"], "reinicie o roteador")
        for _ in range(3):
            self.learner.record_command("toca musica", ok=False, error="playerctl ausente")
        self.assertTrue(self.learner.recurring_errors())
        self.assertGreater(self.learner.forget("toca musica"), 0)

    def test_disabled_learner_records_nothing(self):
        learner = aprendizado.Learner(Path(self.tmp.name) / "b.db", enabled=lambda: False)
        learner.record_command("abre o spotify", ok=True)
        self.assertEqual(learner.top_actions(), [])
        learner.close()

    def test_active_learner_is_none_until_opened(self):
        with patch.object(aprendizado, "_learner", None):
            self.assertIsNone(aprendizado.active_learner())


class ContextTests(unittest.TestCase):
    def proc(self, name, cmdline=""):
        return SimpleNamespace(name=name, cmdline=cmdline)

    def test_gaming_and_meeting_detection(self):
        self.assertEqual(contexto.detect_gaming([self.proc("bash"), self.proc("gamescope")]), "gamescope")
        self.assertIsNotNone(contexto.detect_gaming([self.proc("game", "/x/steamapps/common/jogo")]))
        self.assertIsNone(contexto.detect_gaming([self.proc("firefox")]))
        self.assertIsNone(contexto.detect_meeting([self.proc("discord")], lambda: False))
        self.assertEqual(contexto.detect_meeting([self.proc("discord")], lambda: True), "discord")
        self.assertEqual(contexto.detect_meeting([self.proc("cpthost")], lambda: False), "zoom")

    def test_microphone_detection_reads_asound(self):
        with tempfile.TemporaryDirectory() as tmp:
            status = Path(tmp) / "card0" / "pcm0c" / "sub0" / "status"
            status.parent.mkdir(parents=True)
            status.write_text("state: RUNNING\n")
            self.assertTrue(contexto.microphone_in_use(Path(tmp)))
            status.write_text("closed\n")
            self.assertFalse(contexto.microphone_in_use(Path(tmp)))

    def test_flags(self):
        self.assertTrue(contexto.Context(meeting=True).should_not_speak)
        self.assertFalse(contexto.Context(idle=True).should_stay_quiet)
        self.assertEqual(contexto.Context(gaming=True).reason, "usuário jogando")

    def test_deliver_routes_by_context(self):
        speak = MagicMock()
        with patch.object(contexto, "is_away", return_value=False), \
                patch.object(contexto, "current_context", return_value=contexto.Context()):
            self.assertEqual(contexto.deliver("oi", speak=speak), "voz")
        with patch.object(contexto, "is_away", return_value=False), \
                patch.object(contexto, "current_context", return_value=contexto.Context(meeting=True)), \
                patch("betty.sistema_operacional.notify", return_value=True):
            self.assertEqual(contexto.deliver("oi", speak=speak), "notificacao")
        with patch.object(contexto, "is_away", return_value=True), \
                patch("betty.skills.discordia.send_to_discord", return_value=True, create=True):
            self.assertEqual(contexto.deliver("oi", speak=speak), "discord")
        speak.assert_called_once()

    def test_manual_away(self):
        try:
            contexto.set_away(True)
            self.assertTrue(contexto.is_away())
        finally:
            contexto.set_away(False)

    def test_disabled_detection_returns_empty_context(self):
        with patch.dict(os.environ, {"BETTY_CONTEXT_DETECTION": "0"}):
            self.assertEqual(contexto.current_context(use_cache=False), contexto.Context())


class BrowserHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"BETTY_DATA_DIR": self.tmp.name})
        self.env.start()
        navegacao._db = None
        navegacao._active = True

    def tearDown(self):
        if navegacao._db is not None:
            navegacao._db.close()
        navegacao._db = None
        navegacao._active = False
        self.env.stop()
        self.tmp.cleanup()

    def test_sanitize_url_modes(self):
        url = "https://site.example/caminho?token=SEGREDO#x"
        self.assertEqual(navegacao.sanitize_url(url, "completo"), "https://site.example/caminho")
        self.assertEqual(navegacao.sanitize_url(url, "dominio"), "site.example")
        self.assertIsNone(navegacao.sanitize_url(url, "desligado"))
        self.assertIsNone(navegacao.sanitize_url("about:blank", "completo"))

    def test_history_records_without_query_and_clears(self):
        navegacao.record_visit("https://a.example/p?sessao=1", "Página A")
        navegacao.record_search("melhor notebook")
        self.assertEqual(navegacao.history()[0]["url"], "https://a.example/p")
        self.assertEqual(navegacao.searches(), ["melhor notebook"])
        self.assertEqual(navegacao.clear_history(), 2)
        self.assertEqual(navegacao.history(), [])

    def test_history_off_and_inactive_record_nothing(self):
        with patch.dict(os.environ, {"BETTY_BROWSER_HISTORY": "desligado"}):
            self.assertFalse(navegacao.record_visit("https://a.example", "A"))
            self.assertFalse(navegacao.record_search("x"))
        navegacao._active = False
        self.assertFalse(navegacao.record_visit("https://a.example", "A"))

    def test_session_save_strips_parameters(self):
        tabs = [{"handle": "h1", "url": "https://a.example/x?t=1"}, {"handle": "h2", "url": "about:blank"}]
        self.assertEqual(navegacao.save_session(tabs), 1)
        self.assertIn("https://a.example/x\"", (Path(self.tmp.name) / "sessao_navegador.json").read_text())


class ConfigTests(unittest.TestCase):
    def test_validation(self):
        problems = configuracao.validate({
            "BETTY_PANEL_PORT": "abc", "BETTY_BROWSER_HISTORY": "tudo", "BETTY_LEARNING": "talvez",
            "BETTY_SUPABASE_URL": "exemplo.com", "BETTY_DISCORD_TOKEN": "x",
        })
        text = " ".join(problems)
        for name in ("BETTY_PANEL_PORT", "BETTY_BROWSER_HISTORY", "BETTY_LEARNING",
                     "BETTY_SUPABASE_URL", "BETTY_DISCORD_OWNER_ID"):
            self.assertIn(name, text)
        self.assertEqual(configuracao.validate({"BETTY_PROFILE": "economica"}), [])

    def test_secrets_never_shown(self):
        rendered = configuracao.render({"BETTY_DISCORD_TOKEN": "tok-secreto", "BETTY_SUPABASE_ANON_KEY": "k"})
        self.assertNotIn("tok-secreto", rendered)
        self.assertIn("definido (oculto)", rendered)

    def test_catalog_covers_every_variable_in_code(self):
        from betty.docs_gen import env_variables

        missing = set(env_variables()) - set(configuracao.BY_NAME)
        self.assertEqual(missing, set(), "descreva as variáveis novas em betty/configuracao.py")


class ScreenContextTests(unittest.TestCase):
    def test_active_window_and_dialogs(self):
        windows = [Window("1", "Documento — Editor", "editor", focused=True),
                   Window("2", "Salvar como", "editor"), Window("3", "Música", "player")]
        texto = screen_context(windows)
        self.assertIn("Janela ativa: editor — Documento — Editor", texto)
        self.assertIn("Diálogos abertos: editor: Salvar como", texto)
        self.assertIn("3 janela(s)", texto)

    def test_no_backend_gives_empty(self):
        self.assertEqual(screen_context([]), "")


if __name__ == "__main__":
    unittest.main()
