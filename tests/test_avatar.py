"""Avatar PNGTuber: estado, imagens, configuração, serviço e comandos (sem GUI real)."""

import io
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from betty.avatar import animacao, assets, config as cfg, estado, protocolo, renderer
from betty.avatar.backend_tk import msb_to_lsb, pack_mask
from betty.avatar.servico import MAX_RESTARTS, AvatarService


def png(path: Path, *, alpha=True, size=(4, 4), corrupt=False):
    w, h = size
    color = 6 if alpha else 2
    raw = b"".join(b"\x00" + (b"\x10\x20\x30\xff" if alpha else b"\x10\x20\x30") * w for _ in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, color, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    path.write_bytes(b"lixo" + data if corrupt else data)


class DataDir(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"BETTY_DATA_DIR": self.tmp.name, "BETTY_AVATAR_AUTOSTART": "1"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.tmp.cleanup)

    def make_set(self, name, files):
        folder = Path(self.tmp.name) / "avatar" / "sets" / name
        folder.mkdir(parents=True)
        for file_name, kwargs in files.items():
            png(folder / file_name, **kwargs)
        return folder


class EstadoTests(unittest.TestCase):
    def test_humor_real_vira_expressao(self):
        for humor, esperado in (("normal", "idle"), ("irritada", "irritated"), ("sentida", "sad"),
                                ("dramatica", "dramatic"), ("animada", "happy"), ("inexistente", "idle")):
            self.assertEqual(estado.resolve_expression(estado.Signals(mood=humor)), esperado)

    def test_falando_mantem_a_emocao_e_abre_a_boca(self):
        state = estado.visual_state(estado.Signals(mood="irritada", speaking=True, thinking=True))
        self.assertEqual((state.expression, state.talking), ("irritated", True))

    def test_prioridades(self):
        S = estado.Signals
        self.assertEqual(estado.resolve_expression(S(mood="sentida", manual="happy", reaction="surprised")), "happy")
        self.assertEqual(estado.resolve_expression(S(mood="sentida", reaction="surprised")), "surprised")
        self.assertEqual(estado.resolve_expression(S(thinking=True, busy=True)), "thinking")
        self.assertEqual(estado.resolve_expression(S(busy=True)), "busy")
        self.assertEqual(estado.resolve_expression(S(sleepy=True)), "sleepy")
        self.assertEqual(estado.resolve_expression(S(mood="animada", sleepy=True)), "happy")

    def test_nomes_em_portugues(self):
        self.assertEqual(estado.parse_expression("Furiosa"), "furious")
        self.assertEqual(estado.parse_expression("feliz"), "happy")
        self.assertIsNone(estado.parse_expression("banana"))


class AssetTests(DataDir):
    def test_placeholder_completo_e_valido(self):
        conjunto = assets.AssetSet.load("placeholder")
        self.assertTrue(conjunto.usable)
        self.assertEqual(conjunto.missing(), [])
        self.assertEqual(conjunto.errors, [])

    def test_ausente_invalido_e_sem_alfa(self):
        self.make_set("meu", {"idle.png": {}, "happy.png": {"corrupt": True}, "sad.png": {"alpha": False}})
        conjunto = assets.AssetSet.load("meu")
        self.assertTrue(conjunto.usable)
        self.assertIn("happy", conjunto.missing())
        self.assertIn("sad", conjunto.missing())
        self.assertEqual(len(conjunto.errors), 2)

    def test_conjunto_inexistente_nao_quebra(self):
        conjunto = assets.AssetSet.load("nao-existe")
        self.assertFalse(conjunto.usable)
        self.assertTrue(conjunto.errors)

    def test_fallback_nunca_troca_emocao_por_rosto_generico(self):
        folder = self.make_set("f", {"idle.png": {}, "talking.png": {}, "talking_open.png": {},
                                     "irritated.png": {}, "happy.png": {}, "happy_open.png": {}})
        conjunto = assets.AssetSet.load("f")
        self.assertEqual(conjunto.frame("irritated", mouth_open=True), folder / "irritated.png")
        self.assertEqual(conjunto.frame("happy", mouth_open=True), folder / "happy_open.png")
        self.assertEqual(conjunto.frame("idle", mouth_open=True), folder / "talking_open.png")
        self.assertEqual(conjunto.frame("furious"), folder / "idle.png")  # sem a imagem: neutra

    def test_validate_png_rejeita_lixo(self):
        path = Path(self.tmp.name) / "x.png"
        path.write_bytes(b"nao sou png")
        with self.assertRaises(assets.AssetError):
            assets.validate_png(path)


class ConfigTests(DataDir):
    def test_persiste_e_normaliza(self):
        cfg.save(scale=9, opacity=0.01, position="superior-esquerdo")
        config = cfg.load()
        self.assertEqual((config.scale, config.opacity, config.position), (3.0, 0.2, "superior-esquerdo"))

    def test_chave_desconhecida_e_arquivo_corrompido(self):
        with self.assertRaises(ValueError):
            cfg.save(senha="x")
        cfg.config_path().write_text("{quebrado", encoding="utf-8")
        self.assertTrue(cfg.load().enabled)

    def test_status_de_processo_morto_e_ignorado(self):
        cfg.write_status({"ativado": True})
        self.assertIsNotNone(cfg.read_status())
        data = json.loads(cfg.status_path().read_text())
        data["pid"] = 2 ** 22 + 12345
        cfg.status_path().write_text(json.dumps(data))
        if os.name != "nt":
            self.assertIsNone(cfg.read_status())


class ProtocoloEPurasTests(unittest.TestCase):
    def test_protocolo(self):
        self.assertEqual(protocolo.decode(protocolo.encode({"cmd": "show"})), {"cmd": "show"})
        self.assertIsNone(protocolo.decode("não é json"))
        self.assertIsNone(protocolo.decode('{"x": 1}'))

    def test_mascara_e_ordem_de_bits(self):
        self.assertEqual(pack_mask([[255, 0, 0, 0, 0, 0, 0, 0, 255]], 9), bytes([0b00000001, 0b00000001]))
        self.assertEqual(msb_to_lsb(bytes([0b10000000])), bytes([0b00000001]))

    def test_posicao_e_monitores(self):
        self.assertEqual(animacao.place("inferior-direito", (200, 220), (0, 0, 1920, 1080)), (1696, 812))
        self.assertEqual(animacao.place("99999,5", (200, 220), (0, 0, 1920, 1080))[0], 1820)
        texto = "Monitors: 2\n 0: +*HDMI-A-1 1920/531x1080/299+0+0  HDMI-A-1\n 1: +DP-1 1280/1x1024/1+1920+0  DP-1\n"
        self.assertEqual(animacao.parse_xrandr(texto), [(0, 0, 1920, 1080, True), (1920, 0, 1280, 1024, False)])

    def test_flutuacao_pequena(self):
        self.assertTrue(all(abs(animacao.float_offset(t / 10, True, True)) <= 4 for t in range(200)))
        self.assertEqual(animacao.float_offset(3.3, False, False), 0)


class FakeCore(animacao.AvatarCore):
    """Núcleo sem toolkit: timers guardados numa lista."""

    def __init__(self):
        with patch.object(animacao, "detect_monitors", return_value=[]):
            super().__init__(out=io.StringIO())
        self.drawn, self.pending, self.moves = [], {}, []
        self.shown = False

    def ui_after(self, ms, callback):
        handle = object()
        self.pending[handle] = callback
        return handle

    def ui_cancel(self, handle):
        self.pending.pop(handle, None)

    def ui_move(self, x, y):
        self.moves.append((x, y))

    def ui_show(self):
        self.shown = True

    def ui_hide(self):
        self.shown = False

    def ui_draw(self, path):
        self.drawn.append(Path(path).name)
        return (200, 220)


class NucleoTests(DataDir):
    def setUp(self):
        super().setUp()
        self.core = FakeCore()
        self.core.handle({"cmd": "config", "assets": "placeholder"})

    def test_oculto_nao_anima(self):
        self.core.handle({"cmd": "state", "expression": "happy", "talking": True})
        self.assertEqual(self.core.timers, {})
        self.core.handle({"cmd": "show"})
        self.assertIn("mouth", self.core.timers)
        self.core.handle({"cmd": "hide"})
        self.assertEqual(self.core.timers, {})

    def test_fala_combina_emocao_e_para_na_interrupcao(self):
        self.core.handle({"cmd": "show"})
        self.core.handle({"cmd": "state", "expression": "irritated", "talking": True})
        self.core._mouth_tick()
        self.assertEqual(self.core.drawn[-1], "irritated_open.png")
        self.core.handle({"cmd": "state", "expression": "irritated", "talking": False})
        self.assertNotIn("mouth", self.core.timers)
        self.assertEqual(self.core.drawn[-1], "irritated.png")

    def test_modo_silencioso_imagem_parada(self):
        self.core.handle({"cmd": "show"})
        self.core.handle({"cmd": "config", "quiet": True})
        self.core.handle({"cmd": "state", "expression": "happy", "talking": True})
        self.assertNotIn("mouth", self.core.timers)
        self.assertNotIn("blink", self.core.timers)

    def test_mensagem_ruim_nao_derruba(self):
        self.core.handle({"cmd": "config", "scale": "grande"})
        self.assertIn('"ev":"error"', self.core.out.getvalue())

    def test_feed_com_varias_linhas_e_eof(self):
        self.assertTrue(self.core.feed(b'{"cmd":"show"}\n{"cmd":"state","expression":"sad"}\n{"cmd":"hi'))
        self.assertEqual(self.core.expression, "sad")
        self.assertFalse(self.core.feed(b""))
        self.assertTrue(self.core.closed)

    def test_arrastar_emite_posicao(self):
        self.core.handle({"cmd": "show"})
        self.core.drag_start(100, 100)
        self.core.drag_end(150, 120)
        self.assertIn('"ev":"moved"', self.core.out.getvalue())

    def test_menu_tem_as_opcoes(self):
        rotulos = [item[0] for item in self.core.menu_items()]
        for esperado in ("Ocultar avatar", "Tamanho", "Opacidade", "Posição", "Imagens", "Desativar avatar"):
            self.assertIn(esperado, rotulos)


class FakeRenderer:
    instances = []

    def __init__(self, on_event, *, fail_start=False):
        self.on_event = on_event
        self.sent = []
        self.alive = False
        self.stopped = False
        self.fail_start = fail_start
        self.pid = 4242
        self.last_error = ""
        FakeRenderer.instances.append(self)

    def start(self, messages):
        if self.fail_start:
            self.last_error = "falhou"
            return False
        self.alive = True
        self.sent.extend(messages)
        return True

    def send(self, message):
        self.sent.append(message)
        return self.alive

    def stop(self, timeout=2.0):
        self.alive = False
        self.stopped = True

    def stderr_tail(self):
        return ""


class ServicoTests(DataDir):
    def setUp(self):
        super().setUp()
        FakeRenderer.instances = []
        self.speaking = False
        self.mood = "normal"
        self.clock = [0.0]
        self.features = SimpleNamespace(should_run=lambda name: True, interval=lambda name: None,
                                        heavy_task_owner=lambda: None)

    def service(self, *, display=(True, ""), fail=False):
        return AvatarService(
            renderer_factory=lambda on_event: FakeRenderer(on_event, fail_start=fail),
            providers={"mood": lambda: self.mood, "speaking": lambda: self.speaking,
                       "thinking": lambda: False, "busy": lambda: False, "sleepy": lambda: False},
            clock=lambda: self.clock[0], display_check=lambda: display, features_module=self.features)

    def last_state(self, fake):
        return [m for m in fake.sent if m.get("cmd") == "state"][-1]

    def test_segue_humor_e_fala(self):
        service = self.service()
        service.tick()
        fake = FakeRenderer.instances[-1]
        self.assertIn({"cmd": "show"}, fake.sent)
        self.mood = "sentida"
        service.tick()
        self.assertEqual(self.last_state(fake)["expression"], "sad")
        self.speaking = True
        service.on_speech(True)
        service.tick()
        self.assertEqual((self.last_state(fake)["expression"], self.last_state(fake)["talking"]), ("sad", True))
        service.on_speech(False)  # interrupção/fim/erro do TTS
        service.tick()
        self.assertFalse(self.last_state(fake)["talking"])

    def test_aviso_de_fala_perdido_nao_deixa_boca_aberta(self):
        service = self.service()
        service.tick()
        service.on_speech(True)
        self.speaking = False  # is_speaking já limpo (aviso de fim perdido)
        service.tick()
        self.assertFalse(self.last_state(FakeRenderer.instances[-1])["talking"])

    def test_ocultar_mantem_processo_desativar_libera(self):
        service = self.service()
        service.tick()
        fake = FakeRenderer.instances[-1]
        service.hide()
        self.assertTrue(fake.alive)
        self.assertIn({"cmd": "hide"}, fake.sent)
        self.assertFalse(cfg.load().visible)
        service.show()
        self.assertIn({"cmd": "show"}, fake.sent[-3:])
        service.disable()
        self.assertTrue(fake.stopped)
        self.assertIsNone(service.renderer)
        self.assertFalse(cfg.load().enabled)
        service.tick()
        self.assertEqual(len(FakeRenderer.instances), 1)  # desativado: não sobe de novo
        service.enable()
        service.tick()
        self.assertEqual(len(FakeRenderer.instances), 2)
        self.assertTrue(FakeRenderer.instances[-1].alive)

    def test_desativado_no_inicio_nao_carrega_interface(self):
        cfg.save(enabled=False)
        service = self.service()
        service.tick()
        self.assertEqual(FakeRenderer.instances, [])
        self.assertEqual(service.status()["renderizador"], "parado")

    def test_falhas_param_depois_do_limite(self):
        service = self.service(fail=True)
        for _ in range(MAX_RESTARTS * 3):
            self.clock[0] += 100
            service.tick()
        self.assertEqual(len(FakeRenderer.instances), MAX_RESTARTS)
        self.assertEqual(service.status()["renderizador"], "desistiu após falhas")

    def test_renderizador_que_cai_e_reiniciado(self):
        service = self.service()
        service.tick()
        FakeRenderer.instances[-1].alive = False
        service.tick()
        self.clock[0] += 10
        service.tick()
        self.assertEqual(len(FakeRenderer.instances), 2)

    def test_sem_tela_e_android(self):
        service = self.service(display=(False, "sem ambiente gráfico"))
        service.tick()
        self.assertEqual(FakeRenderer.instances, [])
        self.assertIn("sem ambiente gráfico", service.status()["erro"])
        ok, motivo = renderer.display_available({"ANDROID_ROOT": "/", "TERMUX_VERSION": "1"}, "linux")
        self.assertFalse(ok)
        self.assertIn("Android", motivo)
        self.assertFalse(renderer.display_available({}, "linux")[0])

    def test_configuracao_externa_vale_ao_vivo(self):
        service = self.service()
        service.tick()
        fake = FakeRenderer.instances[-1]
        cfg.save(scale=1.5)
        service._config_mtime = -1  # força perceber a mudança
        service.tick()
        self.assertTrue(any(m.get("cmd") == "config" and m.get("scale") == 1.5 for m in fake.sent))

    def test_eventos_do_menu(self):
        service = self.service()
        service.tick()
        service.on_renderer_event({"ev": "set", "changes": {"opacity": 0.5}})
        self.assertEqual(cfg.load().opacity, 0.5)
        service.on_renderer_event({"ev": "moved", "x": 10, "y": 20})
        self.assertEqual(cfg.load().position, "10,20")
        service.on_renderer_event({"ev": "set", "changes": {"inventado": 1}})
        self.assertTrue(service.status()["erro"])

    def test_expressao_manual_expira(self):
        service = self.service()
        service.tick()
        self.assertEqual(service.set_manual("furiosa", seconds=5), "furious")
        service.tick()
        self.assertEqual(self.last_state(FakeRenderer.instances[-1])["expression"], "furious")
        self.clock[0] += 6
        service.tick()
        self.assertEqual(self.last_state(FakeRenderer.instances[-1])["expression"], "idle")

    def test_encerramento_libera_e_limpa_status(self):
        service = self.service()
        service.tick()
        cfg.write_status(service.status())
        stop = threading.Event()
        stop.set()
        service.run(stop)
        self.assertTrue(FakeRenderer.instances[-1].stopped)
        self.assertFalse(cfg.status_path().exists())


class GanchosTests(unittest.TestCase):
    def test_tts_state_avisa_e_isola_erros(self):
        from betty.skills import tts_state

        recebidos = []

        def quebrado(_ativo):
            raise RuntimeError("x")

        tts_state.add_speech_listener(quebrado)
        tts_state.add_speech_listener(recebidos.append)
        try:
            tts_state.notify_speech(True)
            tts_state.notify_speech(False)
        finally:
            tts_state.remove_speech_listener(quebrado)
            tts_state.remove_speech_listener(recebidos.append)
        self.assertEqual(recebidos, [True, False])

    def test_humor_avisa_so_quando_muda(self):
        from betty import humor

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"BETTY_DATA_DIR": tmp}):
            mood = humor.Mood()
            recebidos = []
            humor.add_mood_listener(recebidos.append)
            try:
                mood.set("irritada")
                mood.set("irritada")
                mood.set("normal")
            finally:
                humor._listeners.remove(recebidos.append)
        self.assertEqual(recebidos, ["irritada", "normal"])

    def test_stop_speaking_fecha_a_boca(self):
        from betty.skills import tts_state

        try:
            from betty.skills import tts
        except Exception as error:  # sem as dependências de voz
            self.skipTest(f"tts indisponível: {error}")
        recebidos = []
        tts_state.add_speech_listener(recebidos.append)
        try:
            tts.stop_speaking()
        finally:
            tts_state.remove_speech_listener(recebidos.append)
            tts._interrupt.clear()  # não vaza a interrupção para os outros testes
        self.assertEqual(recebidos[-1], False)


class ComandosTests(DataDir):
    def setUp(self):
        super().setUp()
        self.respostas = []
        self.b = SimpleNamespace(responder=lambda texto, personalizar=True: self.respostas.append(texto))

    def say(self, frase):
        from betty.commands import avatar, normalize

        return avatar.handle_text(self.b, frase, normalize(frase))

    def test_frases_sem_servico_rodando(self):
        with patch("betty.avatar.servico._service", None):
            self.assertTrue(self.say("desativa o avatar"))
            self.assertFalse(cfg.load().enabled)
            self.assertTrue(self.say("Betty, ativa o avatar"))
            self.assertTrue(cfg.load().enabled)
            self.assertTrue(self.say("esconde o avatar"))
            self.assertFalse(cfg.load().visible)
            self.assertTrue(self.say("coloca o avatar em modo silencioso"))
            self.assertTrue(cfg.load().quiet)
            self.assertTrue(self.say("volta a animar o avatar"))
            self.assertFalse(cfg.load().quiet)
            self.assertTrue(self.say("avatar maior"))
            self.assertEqual(cfg.load().scale, 1.25)
            self.assertTrue(self.say("opacidade do avatar 80"))
            self.assertEqual(cfg.load().opacity, 0.8)
            self.assertTrue(self.say("avatar no canto superior esquerdo"))
            self.assertEqual(cfg.load().position, "superior-esquerdo")
            self.assertTrue(self.say("qual o estado do avatar"))
            self.assertIn("Avatar:", self.respostas[-1])
            self.assertTrue(self.say("configura o avatar"))

    def test_modo_silencioso_do_avatar_nao_e_o_da_betty(self):
        from betty import commands

        handlers = commands.text_handlers()
        self.assertLess(handlers.index(commands.avatar.handle_text), handlers.index(commands.voz.handle_text))

    def test_frase_comum_nao_e_capturada(self):
        self.assertFalse(self.say("que horas são"))


class CliTests(DataDir):
    def run_cli(self, *args):
        env = {**os.environ, "BETTY_DATA_DIR": self.tmp.name}
        return subprocess.run([sys.executable, "-c",
                               "import sys; from betty.cli import dispatch; "
                               f"code = dispatch({list(args)!r}); "
                               "print('MAIN' if 'betty.main' in sys.modules else 'SEM_MAIN'); sys.exit(code or 0)"],
                              capture_output=True, text=True, env=env, timeout=60)

    def test_cli_sem_importar_main(self):
        result = self.run_cli("avatar", "desativar")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SEM_MAIN", result.stdout)
        self.assertFalse(cfg.load().enabled)
        result = self.run_cli("avatar", "configuracao", "scale", "1.5")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(cfg.load().scale, 1.5)
        result = self.run_cli("avatar", "status")
        self.assertIn("desativado", result.stdout)
        self.assertEqual(self.run_cli("avatar", "configuracao", "scale", "abc").returncode, 1)


class BackendTests(unittest.TestCase):
    def test_escolha_do_backend(self):
        ok = SimpleNamespace(returncode=0)
        fail = SimpleNamespace(returncode=1)
        renderer._probe_cache.clear()
        self.assertEqual(renderer.choose_backend({}, "win32")[0], renderer.DEFAULT_BACKEND)
        self.assertEqual(renderer.choose_backend({"BETTY_AVATAR_BACKEND": "tk"}, "linux")[0],
                         renderer.DEFAULT_BACKEND)
        module, python = renderer.choose_backend({}, "linux", runner=lambda *a, **k: ok, exists=lambda p: False)
        self.assertEqual(module, renderer.GTK_BACKEND)
        renderer._probe_cache.clear()
        module, _ = renderer.choose_backend({}, "linux", runner=lambda *a, **k: fail, exists=lambda p: False)
        self.assertEqual(module, renderer.DEFAULT_BACKEND)
        renderer._probe_cache.clear()

    def test_process_renderer_falha_ao_iniciar(self):
        def popen(*args, **kwargs):
            raise OSError("sem python")

        proc = renderer.ProcessRenderer(lambda m: None, module="x", python="y", popen=popen)
        self.assertFalse(proc.start([{"cmd": "show"}]))
        self.assertIn("sem python", proc.last_error)
        self.assertFalse(proc.send({"cmd": "show"}))
        proc.stop()


if __name__ == "__main__":
    unittest.main()
