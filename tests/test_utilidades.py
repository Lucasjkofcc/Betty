"""Área de transferência, pacotes, autonomia por inatividade, contexto, chat do painel e logs."""

import json
import logging
import os
import subprocess
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from betty import autonomia_ociosa, contexto
from betty.commands import normalize
from betty.skills import clipboard, pacotes


def which_from(*names):
    return lambda name: f"/usr/bin/{name}" if name in names else None


class Run:
    """subprocess.run falso que registra os comandos."""

    def __init__(self, returncode=0, stdout="", stderr=""):
        self.calls = []
        self.result = SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)

    def __call__(self, command, **kwargs):
        self.calls.append((command, kwargs))
        if kwargs.get("check") and self.result.returncode:
            raise subprocess.CalledProcessError(self.result.returncode, command)
        return self.result


class ClipboardTests(unittest.TestCase):
    def test_wayland_usa_wl_clipboard(self):
        run = Run()
        env = {"WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":1"}
        which = which_from("wl-copy", "wl-paste", "xsel")
        self.assertEqual(clipboard.copy("3.14.2", run=run, env=env, platform="linux", which=which), "wl-copy")
        self.assertEqual(run.calls[0][0], ["wl-copy"])
        self.assertEqual(run.calls[0][1]["input"], "3.14.2")
        run = Run(stdout="conteudo")
        self.assertEqual(clipboard.paste(run=run, env=env, platform="linux", which=which), "conteudo")
        self.assertEqual(run.calls[0][0][0], "wl-paste")

    def test_alternativas_e_sem_ferramenta(self):
        env = {"DISPLAY": ":0"}
        self.assertEqual(clipboard.copy_commands(env, "linux", which_from("xsel"))[0][0], "xsel")
        self.assertEqual(clipboard.copy_commands({}, "win32", which_from())[0][0], "powershell")
        with self.assertRaises(clipboard.ClipboardError) as caught:
            clipboard.copy("x", run=Run(), env={"WAYLAND_DISPLAY": "w"}, platform="linux", which=which_from())
        self.assertIn("wl-clipboard", str(caught.exception))

    def test_falha_tenta_a_proxima(self):
        calls = []

        def run(command, **kwargs):
            calls.append(command[0])
            if command[0] == "wl-copy":
                raise subprocess.CalledProcessError(1, command)
            return SimpleNamespace(returncode=0)

        env = {"WAYLAND_DISPLAY": "w", "DISPLAY": ":1"}
        self.assertEqual(clipboard.copy("x", run=run, env=env, platform="linux",
                                        which=which_from("wl-copy", "xsel")), "xsel")
        self.assertEqual(calls, ["wl-copy", "xsel"])

    def test_colar_na_janela_em_foco(self):
        env = {"WAYLAND_DISPLAY": "w"}
        self.assertEqual(clipboard.paste_key_command(env, "linux", which_from("wtype"))[0], "wtype")
        self.assertIsNone(clipboard.paste_key_command(env, "linux", which_from()))
        self.assertIsNone(clipboard.paste_key_command({"WAYLAND_DISPLAY": "w", "DISPLAY": ":1"}, "linux",
                                                      which_from("xdotool")))  # xdotool não alcança Wayland
        self.assertFalse(clipboard.paste_into_focus(run=Run(), env=env, platform="linux", which=which_from()))

    def test_texto_da_web_vira_uma_linha(self):
        self.assertEqual(clipboard.single_line("rm -rf ~\n\x1b[31mok"), "rm -rf ~ [31mok")


class ClipboardCommandTests(unittest.TestCase):
    def setUp(self):
        self.respostas = []
        self.b = SimpleNamespace(
            responder=lambda texto, personalizar=True: self.respostas.append(texto),
            search_web=lambda q: [{"title": "Python 3.14.2", "snippet": "Python 3.14.2 é a versão mais recente"}],
            log_event=lambda *a, **k: None,
            history=["Usuário: oi", "Betty: Olá, Ana."],
        )

    def say(self, frase):
        from betty.commands import area_transferencia

        return area_transferencia.handle_text(self.b, frase, normalize(frase))

    def test_copia_resultado_de_pesquisa(self):
        with patch("betty.qwen.short_answer", return_value="3.14.2"), \
             patch.object(clipboard, "copy", return_value="wl-copy") as copy:
            self.assertTrue(self.say("copie a versão mais recente do python pra clipboard"))
        copy.assert_called_once_with("3.14.2")
        self.assertIn("3.14.2", self.respostas[-1])

    def test_procura_e_cola(self):
        with patch("betty.qwen.short_answer", return_value="146.0\nlinha extra"), \
             patch.object(clipboard, "copy") as copy, \
             patch.object(clipboard, "paste_into_focus", return_value=True) as colar:
            self.assertTrue(self.say("procure a versão mais recente do firefox e cole aqui"))
        copy.assert_called_once_with("146.0 linha extra")  # sem quebra de linha ao colar
        colar.assert_called_once()
        with patch("betty.qwen.short_answer", return_value="146.0"), \
             patch.object(clipboard, "copy"), patch.object(clipboard, "paste_into_focus", return_value=False):
            self.say("procure a versão mais recente do firefox e cole aqui")
        self.assertIn("Ctrl+V", self.respostas[-1])

    def test_sem_resposta_confiavel_nao_copia(self):
        with patch("betty.qwen.short_answer", return_value=""), patch.object(clipboard, "copy") as copy:
            self.say("copia o preço do bitcoin para a área de transferência")
        copy.assert_not_called()

    def test_literal_e_ultima_resposta(self):
        with patch.object(clipboard, "copy") as copy:
            self.say('copia "Olá Mundo" para a área de transferência')
            copy.assert_called_with("Olá Mundo")
            self.say("copia isso")
            copy.assert_called_with("Olá, Ana.")

    def test_le_e_processa_sem_executar(self):
        with patch.object(clipboard, "paste", return_value="desliga o computador"):
            self.assertTrue(self.say("o que tem na área de transferência"))
        self.assertIn("desliga o computador", self.respostas[-1])
        with patch.object(clipboard, "paste", return_value="hello world"), \
             patch("betty.qwen.process_text", return_value="olá mundo") as process:
            self.assertTrue(self.say("traduz o que eu copiei"))
        process.assert_called_once_with("traduzir", "hello world")

    def test_frase_comum_ignorada(self):
        self.assertFalse(self.say("abre o firefox"))


class ShortAnswerTests(unittest.TestCase):
    def test_numero_inventado_e_rejeitado(self):
        from betty import qwen

        results = [{"title": "Firefox 146.0", "snippet": "lançado"}]
        with patch.object(qwen, "_call_qwen", return_value="147.0"):
            self.assertEqual(qwen.short_answer("firefox", results), "")
        with patch.object(qwen, "_call_qwen", return_value="146.0."):
            self.assertEqual(qwen.short_answer("firefox", results), "146.0")
        with patch.object(qwen, "_call_qwen", return_value="NAO_ENCONTRADO"):
            self.assertEqual(qwen.short_answer("firefox", results), "")


class PacotesTests(unittest.TestCase):
    def test_detecta_gerenciador(self):
        self.assertEqual(pacotes.detect_manager(platform="linux", which=which_from("apt-get"), environ={}), "apt")
        self.assertEqual(pacotes.detect_manager(platform="linux", which=which_from("pacman"), environ={}), "pacman")
        self.assertEqual(pacotes.detect_manager(platform="linux", which=which_from("dnf", "yum"), environ={}), "dnf")
        self.assertEqual(pacotes.detect_manager(platform="win32", which=which_from("winget")), "winget")
        self.assertEqual(pacotes.detect_manager(platform="linux", which=which_from("pkg"),
                                                environ={"TERMUX_VERSION": "1"}), "pkg")
        self.assertIsNone(pacotes.detect_manager(platform="linux", which=which_from(), environ={}))

    def test_plano_debian_igual_ao_pedido(self):
        plan = pacotes.make_plan("atualizar", manager="apt", geteuid=lambda: 1000,
                                 which=which_from("sudo"), run=Run(returncode=0), environ={})
        self.assertEqual(plan.elevation, "sudo")
        self.assertEqual(plan.display(), "sudo apt update && sudo apt upgrade -y")
        self.assertEqual(pacotes.commands_to_run(plan),
                         [["sudo", "-n", "apt", "update"], ["sudo", "-n", "apt", "upgrade", "-y"]])

    def test_sem_sudo_sem_senha_usa_pkexec_ou_explica(self):
        probe = dict(geteuid=lambda: 1000, run=Run(returncode=1))
        plan = pacotes.make_plan("instalar", ["vlc"], manager="dnf", which=which_from("sudo", "pkexec"),
                                 environ={"DISPLAY": ":0"}, **probe)
        self.assertEqual(plan.elevation, "pkexec")
        command = pacotes.commands_to_run(plan)
        self.assertEqual(len(command), 1)
        self.assertEqual(command[0][0], "pkexec")
        self.assertIn("dnf install -y vlc", command[0][-1])
        plan = pacotes.make_plan("atualizar", manager="pacman", which=which_from("sudo"), environ={}, **probe)
        self.assertEqual(plan.elevation, "indisponivel")
        self.assertIn("sudo pacman -Syu --noconfirm", pacotes.how_to_allow(plan))
        with self.assertRaises(pacotes.PackageError):
            pacotes.commands_to_run(plan)

    def test_root_e_gerenciadores_sem_root(self):
        self.assertEqual(pacotes.elevation_method("apt", geteuid=lambda: 0), "root")
        self.assertEqual(pacotes.elevation_method("winget"), "nenhuma")

    def test_nomes_validados(self):
        for ruim in ("vlc; rm -rf /", "-y", "$(x)", "a b"):
            with self.assertRaises(pacotes.PackageError):
                pacotes.valid_packages([ruim])
        with self.assertRaises(pacotes.PackageError):
            pacotes.valid_packages([f"p{i}" for i in range(11)])
        self.assertEqual(pacotes.valid_packages(["wl-clipboard", "python3.12", "g++"]),
                         ["wl-clipboard", "python3.12", "g++"])

    def test_pacote_existe(self):
        self.assertTrue(pacotes.package_exists("apt", "vlc", run=Run(stdout="vlc:\n  Candidate: 3.0\n")))
        self.assertFalse(pacotes.package_exists("apt", "x", run=Run(stdout="")))
        self.assertFalse(pacotes.package_exists("pacman", "x", run=Run(returncode=1)))

    def test_execucao_registra_log_e_falha(self):
        plan = pacotes.Plan("atualizar", "apt", [["apt", "update"], ["apt", "upgrade", "-y"]], elevation="sudo")
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "pacotes.log")
            ok, resumo = pacotes.execute(plan, run=Run(returncode=0, stdout="ok\n"), log_path=log,
                                         extra_flatpak=False)
            self.assertTrue(ok)
            run = Run(returncode=100, stdout="E: falhou\n")
            ok, resumo = pacotes.execute(plan, run=run, log_path=log, extra_flatpak=False)
            self.assertFalse(ok)
            self.assertIn("E: falhou", resumo)
            self.assertEqual(len(run.calls), 1)  # parou no primeiro erro
            self.assertIn("sudo -n apt update", open(log, encoding="utf-8").read())

    def test_skill_registrada_com_confirmacao(self):
        from betty.skills.registry import CONFIRM, get_skill

        self.assertEqual(get_skill("pacotes").permission, CONFIRM)


class PacotesCommandTests(unittest.TestCase):
    def setUp(self):
        self.respostas = []
        self.b = SimpleNamespace(responder=lambda texto, personalizar=True: self.respostas.append(texto),
                                 pending_package_action=None, log_event=lambda *a, **k: None)
        self.plan = pacotes.Plan("atualizar", "apt", [["apt", "update"], ["apt", "upgrade", "-y"]],
                                 elevation="sudo")

    def say(self, frase):
        from betty.commands import pacotes as cmd

        return cmd.handle_text(self.b, frase, normalize(frase))

    def test_pede_confirmacao_antes(self):
        with patch.object(pacotes, "make_plan", return_value=self.plan), \
             patch("betty.commands.pacotes._run_in_background") as run:
            self.assertTrue(self.say("atualiza o sistema"))
            run.assert_not_called()
            self.assertIn("sudo apt update && sudo apt upgrade -y", self.respostas[-1])
            self.assertTrue(self.say("confirmar atualização"))
            run.assert_called_once()

    def test_cancelar_expirar_e_outra_frase(self):
        with patch.object(pacotes, "make_plan", return_value=self.plan), \
             patch("betty.commands.pacotes._run_in_background") as run:
            self.say("atualiza o sistema")
            self.assertTrue(self.say("cancela"))
            self.say("atualiza o sistema")
            self.assertFalse(self.say("que horas são"))  # descarta a pendência
            self.assertIsNone(self.b.pending_package_action)
            self.say("atualiza o sistema")
            plan, _ = self.b.pending_package_action
            self.b.pending_package_action = (plan, time.monotonic() - 1)
            self.say("confirmar")
            run.assert_not_called()
        self.assertIn("expirou", self.respostas[-1])

    def test_instalar_confere_existencia(self):
        plan = pacotes.Plan("instalar", "apt", [["apt", "install", "-y", "vlcx"]], ["vlcx"], "sudo")
        with patch.object(pacotes, "make_plan", return_value=plan) as make, \
             patch.object(pacotes, "package_exists", return_value=False):
            self.assertTrue(self.say("instala o pacote vlcx"))
        make.assert_called_once_with("instalar", ["vlcx"])
        self.assertIn("Não encontrei", self.respostas[-1])
        self.assertIsNone(self.b.pending_package_action)

    def test_sem_permissao_explica(self):
        plan = pacotes.Plan("atualizar", "apt", [["apt", "update"]], elevation="indisponivel")
        with patch.object(pacotes, "make_plan", return_value=plan):
            self.say("atualiza o sistema")
        self.assertIn("Rode você mesmo", self.respostas[-1])
        self.assertIsNone(self.b.pending_package_action)


class FakeManager:
    def __init__(self):
        self.requested = 0
        self.interrupted = 0
        self.active = None
        self._disabled_by_user = False

    def status(self):
        return {"paused": False, "active": self.active}

    def _daily_limit_reached(self):
        return False

    def request_activity(self, **kwargs):
        self.requested += 1
        self.active = {"topic": "x"}

    def interrupt(self):
        self.interrupted += 1
        self.active = None


class IdleAutonomyTests(unittest.TestCase):
    def setUp(self):
        self.idle = True
        self.ctx = contexto.Context()
        self.video = False
        self.manager = FakeManager()
        self.service = autonomia_ociosa.IdleAutonomy(
            lambda: self.manager, active_within=lambda s: not self.idle, backend=lambda: "evdev",
            context=lambda: self.ctx, media=lambda: self.video,
            environ={"BETTY_IDLE_AUTONOMY_ENABLED": "true", "BETTY_IDLE_AUTONOMY_MINUTES": "15"})

    def test_dispara_uma_vez_e_interrompe_quando_volta(self):
        with patch("betty.features.should_run", return_value=True):
            self.service.check()
            self.service.check()
        self.assertEqual(self.manager.requested, 1)
        self.idle = False
        self.service.check()
        self.assertEqual(self.manager.interrupted, 1)
        self.idle = True
        with patch("betty.features.should_run", return_value=True):
            self.service.check()
        self.assertEqual(self.manager.requested, 2)

    def test_regras_do_dono(self):
        with patch("betty.features.should_run", return_value=True):
            self.ctx = contexto.Context(gaming=True)  # jogando: pode
            self.assertIn("iniciada", self.service.check())
            self.service.triggered, self.manager.active = False, None
            self.ctx = contexto.Context(meeting=True, call="discord")  # call do Discord: pode
            self.assertIn("iniciada", self.service.check())
            self.service.triggered, self.manager.active = False, None
            self.ctx = contexto.Context(meeting=True, details=["reunião: zoom"])  # reunião: não
            self.assertIn("reunião", self.service.check())
            self.ctx = contexto.Context()
            self.video = True  # YouTube: não
            self.assertIn("YouTube", self.service.check())

    def test_desligada_sem_deteccao_e_minutos(self):
        self.service.environ = {"BETTY_IDLE_AUTONOMY_ENABLED": "false"}
        self.assertIn("desligada", self.service.check())
        self.service.environ = {}
        self.service._backend = lambda: None
        self.assertIn("sem detecção", self.service.check())
        self.assertEqual(autonomia_ociosa.idle_minutes({"BETTY_IDLE_AUTONOMY_MINUTES": "15"}), 15)
        self.assertEqual(autonomia_ociosa.idle_minutes({"BETTY_IDLE_AUTONOMY_MINUTES": "x"}), 15)
        self.assertEqual(self.manager.requested, 0)

    def test_autonomia_pausada_pelo_usuario_e_respeitada(self):
        self.manager._disabled_by_user = True
        self.assertIn("desligada pelo usuário", self.service.check())


class ContextoTests(unittest.TestCase):
    def test_atividade(self):
        C = contexto.Context
        self.assertEqual(C(gaming=True, idle=True).activity, "jogando")
        self.assertEqual(C(coding="code").activity, "programando")
        self.assertEqual(C(coding="code", idle=True).activity, "inativo")
        self.assertEqual(C(media="video", idle=True).activity, "assistindo vídeo")
        self.assertEqual(C(media="musica").activity, "ouvindo música")
        self.assertEqual(C(meeting=True).activity, "em reunião")
        self.assertEqual(C(meeting=True, call="discord").activity, "em chamada")
        self.assertEqual(C(locked=True, gaming=True).activity, "tela bloqueada")
        self.assertEqual(C().activity, "usando o computador")

    def test_video_x_musica(self):
        self.assertTrue(contexto.is_video("firefox", "https://www.youtube.com/watch?v=x", ""))
        self.assertFalse(contexto.is_video("spotify", "https://open.spotify.com/x", "YouTube Rewind"))
        self.assertTrue(contexto.is_video("mpv", "", "filme"))
        run = Run(stdout="spotify\tPlaying\t\tMúsica\nfirefox\tPaused\thttps://youtube.com/w\tVídeo\n")
        self.assertEqual(contexto.detect_media(run=run, which=which_from("playerctl")), ("musica", "spotify"))
        self.assertEqual(contexto.detect_media(run=run, which=which_from()), (None, ""))

    def test_programando(self):
        proc = SimpleNamespace(name="nvim", cmdline="nvim main.py")
        self.assertEqual(contexto.detect_coding([proc]), "nvim")
        self.assertIsNone(contexto.detect_coding([SimpleNamespace(name="bash", cmdline="bash")]))

    def test_comando_o_que_estou_fazendo(self):
        from betty.commands import sistema_operacional

        respostas = []
        b = SimpleNamespace(responder=lambda texto, personalizar=True: respostas.append(texto))
        with patch.object(contexto, "current_context", return_value=contexto.Context(coding="code")):
            self.assertTrue(sistema_operacional._context(b, normalize("o que eu estou fazendo?")))
        self.assertIn("programando", respostas[-1])


class PainelChatTests(unittest.TestCase):
    def test_mensagem_vai_pelo_mesmo_caminho_do_terminal(self):
        from betty import painel

        fake_main = SimpleNamespace(executar_comando_remoto=lambda texto: [f"eco: {texto}"],
                                    speak=lambda texto: None)
        with patch.object(painel, "_main_module", return_value=fake_main):
            self.assertEqual(painel.send_message("  oi   Betty "), ["eco: oi Betty"])
            with self.assertRaises(ValueError):
                painel.send_message("   ")
        with patch.object(painel, "_main_module", return_value=None):
            with self.assertRaises(ValueError):
                painel.send_message("oi")

    def test_endpoint_exige_token(self):
        import http.client

        from betty import painel

        center = painel.ControlCenter(port=0)
        center.start()
        try:
            port = center.server.server_address[1]
            fake_main = SimpleNamespace(executar_comando_remoto=lambda texto: ["oi, Ana"], speak=lambda t: None)

            def post(token):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                headers = {"Content-Type": "application/json"}
                if token:
                    headers["X-Betty-Token"] = token
                conn.request("POST", "/api/mensagem", body=json.dumps({"texto": "oi"}), headers=headers)
                response = conn.getresponse()
                return response.status, json.loads(response.read())

            with patch.object(painel, "_main_module", return_value=fake_main):
                self.assertEqual(post(None)[0], 403)
                self.assertEqual(post("errado")[0], 403)
                status, data = post(center.token)
            self.assertEqual(status, 200)
            self.assertEqual(data["respostas"], ["oi, Ana"])
        finally:
            center.stop()


class LogsTests(unittest.TestCase):
    def test_silencia_bibliotecas_mas_respeita_verbose(self):
        from betty import app_logging

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"BETTY_DATA_DIR": tmp}, clear=False):
            for name in ("HF_HUB_DISABLE_PROGRESS_BARS", "BETTY_VERBOSE"):
                os.environ.pop(name, None)
            self.assertTrue(app_logging.quiet_third_party())
            self.assertEqual(os.environ["HF_HUB_DISABLE_PROGRESS_BARS"], "1")
            self.assertEqual(logging.getLogger("nemo_logger").level, logging.ERROR)
            os.environ["BETTY_VERBOSE"] = "1"
            self.assertFalse(app_logging.quiet_third_party())

    def test_aplay_nao_escreve_no_terminal(self):
        import inspect

        try:
            from betty.skills import tts
        except Exception as error:
            self.skipTest(f"tts indisponível: {error}")
        source = inspect.getsource(tts)
        self.assertEqual(source.count("stderr=subprocess.DEVNULL"), 2)


if __name__ == "__main__":
    unittest.main()
