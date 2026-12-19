import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from betty import tarefas
from betty.tarefas import StepKind, TaskEngine


class EngineTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.notices = []
        self.engine = TaskEngine(Path(self.tmp.name) / "t.db", notify=self.notices.append)
        self.calls = []
        self._saved = dict(tarefas.STEP_KINDS)

        def run_echo(params, inputs):
            self.calls.append((params.get("v"), inputs))
            return {"resumo": f"r{params.get('v')}", "fontes": [{"titulo": "x", "url": f"https://e/{params.get('v')}"}]}

        tarefas.register_step_kind(StepKind("eco", "teste", run_echo,
                                            lambda p, r: bool(r and r.get("resumo"))))
        self.failures = 0

        def run_flaky(params, inputs):
            self.failures += 1
            raise RuntimeError("falhou")

        tarefas.register_step_kind(StepKind("instavel", "teste", run_flaky))

    def tearDown(self):
        tarefas.STEP_KINDS.clear()
        tarefas.STEP_KINDS.update(self._saved)
        self.engine.close()
        self.tmp.cleanup()

    def drain(self, limit=20):
        for _ in range(limit):
            if not self.engine.run_once():
                break


class TaskEngineTests(EngineTestCase):
    def test_dependencies_pass_results_and_task_completes(self):
        task = self.engine.create("teste", [
            {"tipo": "eco", "parametros": {"v": 1}},
            {"tipo": "eco", "parametros": {"v": 2}},
            {"tipo": "eco", "parametros": {"v": 3}, "depende_de": [0, 1]},
        ])
        self.drain()
        done = self.engine.get(task.id)
        self.assertEqual(done.status, tarefas.DONE)
        self.assertEqual(done.progress(), "3/3")
        final_inputs = self.calls[-1][1]
        self.assertEqual([item["resumo"] for item in final_inputs], ["r1", "r2"])
        self.assertIn("concluída e verificada", self.notices[-1])

    def test_failed_step_retries_then_fails_and_notifies(self):
        task = self.engine.create("quebra", [{"tipo": "instavel"}, {"tipo": "eco", "depende_de": [0]}])
        self.drain()
        self.assertEqual(self.failures, tarefas.MAX_ATTEMPTS)
        failed = self.engine.get(task.id)
        self.assertEqual(failed.status, tarefas.FAILED)
        self.assertEqual(failed.steps[1].status, tarefas.PENDING)  # nunca rodou
        self.assertIn("falhou na etapa 1", self.notices[-1])

    def test_validation_rejects_unknown_kind_missing_params_and_bad_deps(self):
        with self.assertRaises(ValueError):
            self.engine.create("x", [{"tipo": "nao_existe"}])
        with self.assertRaises(ValueError):
            self.engine.create("x", [{"tipo": "lembrete", "parametros": {"titulo": "a"}}])
        with self.assertRaises(ValueError):
            self.engine.create("x", [{"tipo": "eco", "depende_de": [0]}])
        with self.assertRaises(ValueError):
            self.engine.create("x", [])

    def test_priority_order_and_pause_resume_cancel(self):
        low = self.engine.create("baixa", [{"tipo": "eco", "parametros": {"v": "baixa"}}], priority=1)
        high = self.engine.create("alta", [{"tipo": "eco", "parametros": {"v": "alta"}}], priority=9)
        task, _ = self.engine.next_runnable()
        self.assertEqual(task.id, high.id)
        self.assertTrue(self.engine.pause(high.id))
        task, _ = self.engine.next_runnable()
        self.assertEqual(task.id, low.id)
        self.assertTrue(self.engine.resume(high.id))
        self.assertTrue(self.engine.cancel(low.id))
        self.drain()
        self.assertEqual(self.engine.get(high.id).status, tarefas.DONE)
        self.assertEqual(self.engine.get(low.id).status, tarefas.CANCELLED)
        self.assertEqual([c[0] for c in self.calls], ["alta"])

    def test_interrupted_work_is_recovered_after_restart(self):
        task = self.engine.create("longa", [{"tipo": "eco", "parametros": {"v": 1}}])
        with self.engine._db:
            self.engine._db.execute("UPDATE steps SET status = ?", (tarefas.RUNNING,))
            self.engine._db.execute("UPDATE tasks SET status = ?", (tarefas.RUNNING,))
        self.assertEqual(self.engine.orphaned(), [task.id])
        self.engine.close()
        self.engine = TaskEngine(Path(self.tmp.name) / "t.db", notify=self.notices.append)
        self.assertEqual(self.engine.orphaned(), [])
        self.drain()
        self.assertEqual(self.engine.get(task.id).status, tarefas.DONE)

    def test_unavailable_engine_does_not_run(self):
        self.engine.is_available = lambda: False
        self.engine.create("x", [{"tipo": "eco"}])
        self.assertFalse(self.engine.run_once())
        self.assertEqual(self.calls, [])

    def test_run_after_delays_task(self):
        self.engine.create("depois", [{"tipo": "eco"}], run_after=self.engine.clock() + 3600)
        self.assertIsNone(self.engine.next_runnable())


class ReportAndCommandStepTests(unittest.TestCase):
    def test_report_writes_markdown_with_references(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(tarefas, "reports_dir", return_value=Path(tmp)):
            inputs = [{"titulo": "Comparação", "comparacao": "A é melhor.",
                       "fontes": [{"titulo": "Fonte A", "url": "https://a.example"},
                                  {"titulo": "Fonte A", "url": "https://a.example"}]}]
            result = tarefas._run_report({"titulo": "A vs B"}, inputs)
            self.assertTrue(tarefas._verify_report({}, result))
            text = Path(result["arquivo"]).read_text(encoding="utf-8")
        self.assertIn("# A vs B", text)
        self.assertIn("A é melhor.", text)
        self.assertEqual(text.count("https://a.example"), 1)  # fontes sem repetição
        self.assertEqual(result["fontes"], 1)

    def test_report_without_content_fails(self):
        with self.assertRaises(tarefas.StepError):
            tarefas._run_report({"titulo": "x"}, [])

    def test_command_step_never_leaves_a_pending_confirmation(self):
        fake = SimpleNamespace(pending_critical_action=None, pending_whatsapp_action=None,
                               pending_browser_action=None, pending_files_action=None)

        def run(texto):
            fake.pending_critical_action = ("POWEROFF", 0)
            fake.pending_files_action = ["x"]
            return ["Responda confirmar desligamento."]

        fake.executar_comando_remoto = run
        with patch.object(tarefas, "_app", return_value=fake):
            with self.assertRaises(tarefas.StepError):
                tarefas._run_command({"texto": "desliga o pc"})
        self.assertIsNone(fake.pending_critical_action)
        self.assertIsNone(fake.pending_files_action)

    def test_search_step_returns_summary_and_sources(self):
        fake = SimpleNamespace(
            search_web=lambda q: [{"title": "T", "url": "https://t.example"}, {"title": "sem url"}],
            summarize_search=lambda q, r: "resumo",
        )
        with patch.object(tarefas, "_app", return_value=fake):
            result = tarefas._run_search({"consulta": "algo"})
        self.assertEqual(result["fontes"], [{"titulo": "T", "url": "https://t.example"}])

    def test_compare_uses_model_with_previous_results(self):
        with patch("betty.qwen._call_qwen", return_value="A ganha") as call:
            result = tarefas._run_compare({}, [{"consulta": "A", "resumo": "bom"},
                                               {"consulta": "B", "resumo": "ruim"}])
        self.assertEqual(result["comparacao"], "A ganha")
        self.assertIn("## A", call.call_args.args[1])


class PlanningTests(unittest.TestCase):
    def test_heuristic_plan_research_compare_report(self):
        title, steps = tarefas.heuristic_plan(
            "pesquisa ThinkPad T14 e Dell Latitude 5440, compara e prepara um relatório")
        self.assertEqual([s["tipo"] for s in steps], ["pesquisar", "pesquisar", "comparar", "relatorio"])
        self.assertEqual(steps[2]["depende_de"], [0, 1])
        self.assertEqual(steps[3]["depende_de"], [2])
        self.assertIn("ThinkPad T14", title)

    def test_heuristic_plan_ignores_plain_search(self):
        self.assertIsNone(tarefas.heuristic_plan("pesquisa python e me conta"))

    def test_parse_plan_validates_kinds(self):
        title, steps = tarefas.parse_plan(
            'texto {"titulo": "T", "etapas": [{"tipo": "avisar", "parametros": {"mensagem": "oi"}}]}')
        self.assertEqual((title, steps[0]["tipo"]), ("T", "avisar"))
        with self.assertRaises(ValueError):
            tarefas.parse_plan('{"titulo": "T", "etapas": [{"tipo": "rm -rf"}]}')
        with self.assertRaises(ValueError):
            tarefas.parse_plan("sem json")

    def test_plan_prefers_local_heuristic(self):
        with patch.object(tarefas, "plan_with_model") as model:
            tarefas.plan("pesquisa Rust e Go e compara")
        model.assert_not_called()


if __name__ == "__main__":
    unittest.main()
