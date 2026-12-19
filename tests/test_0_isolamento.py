"""Isola a suíte dos dados reais do usuário.

O ``unittest discover`` importa os módulos em ordem alfabética antes de rodar
qualquer teste; este é o primeiro, então ``BETTY_DATA_DIR`` aponta para um
diretório temporário antes de qualquer módulo da Betty calcular caminhos.
Logs (betty.log, resource-monitor.log), bancos e memória dos testes vão para
lá, nunca para ~/.local/share/Betty.
"""

import atexit
import os
import shutil
import tempfile
import unittest

_DIR = tempfile.mkdtemp(prefix="betty-testes-")
os.environ["BETTY_DATA_DIR"] = _DIR
# Nenhum teste abre a janela do avatar por acidente (os testes do avatar usam
# renderizadores falsos ou passam a configuração explicitamente).
os.environ["BETTY_AVATAR_AUTOSTART"] = "0"
atexit.register(shutil.rmtree, _DIR, ignore_errors=True)


class IsolamentoTests(unittest.TestCase):
    def test_dados_ficam_no_diretorio_temporario(self):
        from betty.platform import betty_data_dir

        self.assertTrue(str(betty_data_dir()).startswith(tempfile.gettempdir()))
