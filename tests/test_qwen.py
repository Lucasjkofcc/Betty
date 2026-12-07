from contextlib import nullcontext
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import ollama

from betty import qwen


class FakeOllamaClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return SimpleNamespace(
            message=SimpleNamespace(content=response),
        )


class QwenTests(unittest.TestCase):
    def test_classifier_accepts_only_a_single_valid_command(self):
        client = FakeOllamaClient(["OPEN_PROGRAM zed"])
        with patch.object(qwen, "_ollama_client", client):
            result = qwen.classify("abra o Zed")

        self.assertEqual("OPEN_PROGRAM zed", result)
        self.assertEqual(
            "CLOSE_PROGRAM discord",
            qwen.validate_command("CLOSE_PROGRAM discord"),
        )
        self.assertEqual(1, len(client.calls))

    def test_ollama_client_is_created_lazily_and_reused(self):
        client = FakeOllamaClient(["TIME"])
        with (
            patch.object(qwen, "_ollama_client", None),
            patch.object(qwen.ollama, "Client", return_value=client) as factory,
        ):
            first = qwen._get_ollama_client()
            second = qwen._get_ollama_client()

        self.assertIs(client, first)
        self.assertIs(first, second)
        factory.assert_called_once_with(timeout=qwen.MODEL_TIMEOUT_SECONDS)

    def test_http_fallback_uses_ollama_api_without_sdk(self):
        response = SimpleNamespace(
            status_code=200,
            json=lambda: {"message": {"content": "resposta local"}},
        )
        client = SimpleNamespace(post=unittest.mock.Mock(return_value=response))
        with (
            patch.object(qwen, "ollama", None),
            patch.object(qwen, "_ollama_client", None),
            patch.dict("os.environ", {"BETTY_OLLAMA_HOST": "http://ollama-host:11434"}),
            patch("betty.qwen.httpx.Client", return_value=client) as factory,
        ):
            result = qwen._call_qwen("system", "mensagem")

        self.assertEqual("resposta local", result)
        factory.assert_called_once_with(
            base_url="http://ollama-host:11434",
            timeout=httpx.Timeout(qwen.MODEL_TIMEOUT_SECONDS),
        )
        request = client.post.call_args
        self.assertEqual("/api/chat", request.args[0])
        self.assertEqual("qwen2.5:3b", request.kwargs["json"]["model"])
        self.assertEqual(
            [{"role": "system", "content": "system"}, {"role": "user", "content": "mensagem"}],
            request.kwargs["json"]["messages"],
        )

    def test_http_fallback_reports_missing_model(self):
        response = SimpleNamespace(
            status_code=404,
            json=lambda: {"error": "model not found"},
        )
        client = SimpleNamespace(post=unittest.mock.Mock(return_value=response))
        with (
            patch.object(qwen, "ollama", None),
            patch.object(qwen, "_ollama_client", None),
            patch("betty.qwen.httpx.Client", return_value=client),
        ):
            with self.assertRaisesRegex(RuntimeError, "não está instalado"):
                qwen._call_qwen("system", "mensagem")

    def test_cancellable_qwen_call_closes_its_stream(self):
        cancelled = threading.Event()
        closed = threading.Event()

        def response_stream():
            try:
                yield SimpleNamespace(message=SimpleNamespace(content="parcial"))
                cancelled.set()
                yield SimpleNamespace(message=SimpleNamespace(content="ignorado"))
            finally:
                closed.set()

        client = SimpleNamespace(
            chat=unittest.mock.Mock(return_value=response_stream())
        )
        with patch.object(qwen, "_ollama_client", client):
            result = qwen._call_qwen(
                "system",
                "mensagem",
                cancelled=cancelled,
            )

        self.assertEqual("", result)
        self.assertTrue(closed.is_set())
        self.assertTrue(client.chat.call_args.kwargs["stream"])

    def test_http_fallback_streams_incremental_ollama_responses(self):
        response = SimpleNamespace(
            status_code=200,
            iter_lines=lambda: iter([
                '{"message":{"content":"tema "}}',
                '{"message":{"content":"escolhido"}}',
            ]),
        )
        client = SimpleNamespace(
            stream=unittest.mock.Mock(return_value=nullcontext(response))
        )
        with patch("betty.qwen.httpx.Client", return_value=client):
            fallback = qwen._HttpOllamaClient("http://ollama.test", timeout=1)
            chunks = list(fallback.chat(
                model=qwen.MODEL,
                messages=[],
                options={},
                keep_alive="5m",
                stream=True,
            ))

        self.assertEqual(
            ["tema ", "escolhido"],
            [chunk.message.content for chunk in chunks],
        )
        self.assertEqual("POST", client.stream.call_args.args[0])
        self.assertTrue(client.stream.call_args.kwargs["json"]["stream"])

    def test_invalid_or_explanatory_router_output_is_never_executable(self):
        for output in (
            "POWEROFF\nVou desligar o computador.",
            "OPEN_PROGRAM",
            "VOLUME_DOWN 101",
            "CREATE_REMINDER|amanhã|once|pagar",
            "CALCULATE|__import__('os')",
            "CALCULATE|2 ** 'x'",
        ):
            with self.subTest(output=output):
                self.assertEqual("UNKNOWN", qwen.validate_command(output))

    def test_bare_search_command_is_normalized_with_the_user_query(self):
        self.assertEqual(
            "SEARCH_WEB|pesquise sobre OCR",
            qwen.validate_command("SEARCH_WEB", "pesquise sobre OCR"),
        )
        self.assertEqual("UNKNOWN", qwen.validate_command("SEARCH_WEB"))

    def test_autonomy_intents_are_validated_for_router(self):
        for command in (
            "AUTONOMY_STATUS",
            "AUTONOMY_LEARNED_TODAY",
            "AUTONOMY_STUDYING",
            "AUTONOMY_DISCOVERIES",
            "AUTONOMY_PROJECTS",
            "AUTONOMY_DO_ONE",
            "AUTONOMY_PAUSE",
            "AUTONOMY_RESUME",
            "AUTONOMY_STOP",
            "AUTONOMY_LUCAS_SEARCH",
            "AUTONOMY_GITHUB_SEARCH",
            "AUTONOMY_LUCAS_HISTORY",
            "INTEREST_LIST",
        ):
            with self.subTest(command=command):
                self.assertEqual(command, qwen.validate_command(command))
        self.assertEqual(
            "AUTONOMY_LEARN|Rust",
            qwen.validate_command("AUTONOMY_LEARN|Rust"),
        )
        self.assertEqual(
            "INTEREST_ADD|Lua",
            qwen.validate_command("INTEREST_ADD|Lua"),
        )
        self.assertEqual(
            "INTEREST_CORRECT|Lua|Lua language",
            qwen.validate_command("INTEREST_CORRECT|Lua|Lua language"),
        )
        self.assertEqual(
            "INTEREST_PROGRESS|Re:Zero|episódio 7",
            qwen.validate_command("INTEREST_PROGRESS|Re:Zero|episódio 7"),
        )

    def test_valid_reminder_and_memory_commands_keep_their_formats(self):
        self.assertEqual(
            "CREATE_REMINDER|2026-12-05T14:00|once|pagar a conta",
            qwen.validate_command(
                "CREATE_REMINDER|2026-12-05T14:00|once|pagar a conta"
            ),
        )
        self.assertEqual(
            "SAVE_MEMORY|terminal|Kitty",
            qwen.validate_command("SAVE_MEMORY|terminal|Kitty"),
        )
        self.assertEqual(
            "GET_MEMORY|terminal",
            qwen.validate_command("GET_MEMORY|terminal"),
        )

    def test_music_and_whatsapp_commands_are_structured_and_validated(self):
        self.assertEqual(
            "MUSIC_PLAY|Never Gonna Give You Up",
            qwen.validate_command("MUSIC_PLAY|Never Gonna Give You Up"),
        )
        self.assertEqual(
            "WHATSAPP_PREPARE|Sany|Estou chegando",
            qwen.validate_command("WHATSAPP_PREPARE|Sany|Estou chegando"),
        )
        self.assertEqual(
            "WHATSAPP_ADD_CONTACT|Sany|5511912345678",
            qwen.validate_command("WHATSAPP_ADD_CONTACT|Sany|+55 (11) 91234-5678"),
        )
        self.assertEqual("UNKNOWN", qwen.validate_command("WHATSAPP_PREPARE|Sany|"))

    def test_history_is_limited_and_current_message_is_sent_once(self):
        history = "\n".join(f"Usuário: mensagem {index}" for index in range(20))
        recent = qwen._recent_history(history)
        self.assertIn("mensagem 19", recent)
        self.assertNotIn("mensagem 0", recent)

        client = FakeOllamaClient(["A Argentina tem sua própria capital."])
        with patch.object(qwen, "_ollama_client", client):
            result = qwen.conversar("E da Argentina?", "Usuário: capital do Brasil?")

        request = client.calls[0]
        self.assertEqual("system", request["messages"][0]["role"])
        user_content = request["messages"][1]["content"]
        self.assertEqual(1, user_content.count("capital do Brasil?"))
        self.assertEqual(1, user_content.count("E da Argentina?"))
        self.assertTrue(result.endswith(", eu diria."))

    def test_conversation_rejects_numeric_values_not_grounded_in_context(self):
        client = FakeOllamaClient(
            [
                "O código informado foi AB-123.",
                "O código informado foi AB-124.",
            ]
        )
        with patch.object(qwen, "_ollama_client", client):
            preserved = qwen.conversar("Meu código é AB-123.")
            rejected = qwen.conversar("Meu código é AB-123.")

        self.assertIn("AB-123", preserved)
        self.assertNotIn("AB-124", rejected)
        self.assertIn("Não vou arriscar", rejected)

    def test_numeric_personalization_is_local_and_preserves_values(self):
        source = "A temperatura é 21,5°C às 14:30; código AB-123."
        original_values = qwen.NUMERIC_VALUE.findall(source)
        with (
            patch.object(
                qwen,
                "_call_qwen",
                side_effect=AssertionError("personalization must not call Ollama"),
            ),
            patch.object(qwen, "COMPLAINT_RATE", 1.0),
        ):
            response = qwen.personalizar_resposta(source)

        self.assertEqual(original_values, qwen.NUMERIC_VALUE.findall(response))
        self.assertEqual(1, response.lower().count("eu diria"))

    def test_complaints_are_optional_varied_and_not_repeated_consecutively(self):
        text = "Resolvi a tarefa solicitada com todo o cuidado necessário."
        with (
            patch.object(qwen, "COMPLAINT_RATE", 1.0),
            patch.object(qwen, "_last_complaint", None),
        ):
            first = qwen.garantir_reclamacao(text, context="faça esta tarefa")
            first_complaint = qwen._last_complaint
            second = qwen.garantir_reclamacao(text, context="faça esta tarefa")
            second_complaint = qwen._last_complaint

        self.assertIn(first_complaint, first)
        self.assertIn(second_complaint, second)
        self.assertNotEqual(first_complaint, second_complaint)

        with patch.object(qwen, "COMPLAINT_RATE", 0.0):
            self.assertEqual(text, qwen.garantir_reclamacao(text))

    def test_complaints_can_be_disabled_for_the_session(self):
        text = "Resolvi a tarefa solicitada com todo o cuidado necessário."
        qwen.set_complaints_enabled(False)
        try:
            with patch.object(qwen, "COMPLAINT_RATE", 1.0):
                response = qwen.garantir_reclamacao(text, context="faça esta tarefa")
        finally:
            qwen.set_complaints_enabled(True)

        self.assertEqual(text, response)

    def test_existing_model_complaint_counts_as_the_last_used(self):
        text = "Resolvi a tarefa solicitada com todo o cuidado necessário."
        complaint = qwen._COMPLAINTS[0]
        with (
            patch.object(qwen, "COMPLAINT_RATE", 1.0),
            patch.object(qwen, "_last_complaint", None),
        ):
            already_personalized = qwen.garantir_reclamacao(
                f"{text} {complaint}",
                context="faça esta tarefa",
            )
            previous_complaint = qwen._last_complaint
            following = qwen.garantir_reclamacao(text, context="faça esta tarefa")
            next_complaint = qwen._last_complaint

        self.assertIn(complaint, already_personalized)
        self.assertEqual(complaint, previous_complaint)
        self.assertNotEqual(complaint, next_complaint)
        self.assertIn(next_complaint, following)

    def test_short_numeric_error_and_urgent_responses_stay_objective(self):
        for text, context in (
            ("São 14 horas.", ""),
            ("O volume está em 30 por cento.", ""),
            ("Não consegui concluir a tarefa.", ""),
            ("A situação exige atenção imediata.", "urgente"),
            ("Tudo certo.", ""),
        ):
            with self.subTest(text=text):
                self.assertEqual(text, qwen.garantir_reclamacao(text, context))

    def test_finalizer_adds_eu_diria_exactly_once_and_handles_empty_text(self):
        self.assertEqual(
            "Está pronto, eu diria.",
            qwen.finalizar_resposta("está pronto, eu diria"),
        )
        self.assertEqual("", qwen.finalizar_resposta("  "))

    def test_search_summary_normalizes_list_numbers_and_restores_reordered_values(self):
        results = [{"title": "Preço", "snippet": "O valor é 25% e a taxa é 4%."}]
        client = FakeOllamaClient(
            [
                "1. O valor é BETTYVALORABETTY.\n2. A taxa é BETTYVALORBBETTY.",
                "A taxa é BETTYVALORBBETTY e o valor é BETTYVALORABETTY.",
            ]
        )
        with patch.object(qwen, "_ollama_client", client):
            valid = qwen.summarize_search("preço e taxa", results)
            invalid = qwen.summarize_search("preço e taxa", results)

        self.assertIn("25%", valid)
        self.assertIn("4%", valid)
        self.assertIn("25%", invalid)
        self.assertIn("4%", invalid)
        self.assertNotIn("BETTYVALOR", valid + invalid)

    def test_search_summary_falls_back_to_source_snippets_if_model_changes_values(self):
        results = [
            {
                "title": "Hipopótamos",
                "snippet": "Hipopótamos podem ficar submersos por cerca de cinco minutos.",
            }
        ]
        client = FakeOllamaClient(["Eles ficam submersos por 50 minutos."])
        with patch.object(qwen, "_ollama_client", client):
            summary = qwen.summarize_search("hipopótamos", results)

        self.assertIn("cinco minutos", summary)
        self.assertNotIn("50 minutos", summary)

    def test_search_summary_does_not_return_spanish_snippets_as_fallback(self):
        results = [
            {
                "title": "Curiosidades de hipopótamos",
                "snippet": "Descubre estos increíbles datos; los hipopótamos pueden nadar.",
            }
        ]
        client = FakeOllamaClient(["Los hipopótamos pueden nadar."])
        with patch.object(qwen, "_ollama_client", client):
            summary = qwen.summarize_search("hipopótamos", results)

        self.assertIn("não consegui resumir em português", summary)
        self.assertNotIn("Descubre", summary)
        self.assertNotIn("hipopótamos pueden", summary)

    def test_search_summary_falls_back_to_sources_when_item_count_is_wrong(self):
        results = [
            {"title": "Fato 1", "snippet": "O hipopótamo vive na África."},
            {"title": "Fato 2", "snippet": "É um mamífero semiaquático."},
        ]
        client = FakeOllamaClient(["- Vive na África."])
        with patch.object(qwen, "_ollama_client", client):
            summary = qwen.summarize_search("2 curiosidades sobre hipopótamos", results)

        self.assertIn("O hipopótamo vive na África", summary)
        self.assertIn("É um mamífero semiaquático", summary)

    def test_screen_comment_restores_values_and_falls_back_on_altered_values(self):
        client = FakeOllamaClient(
            [
                "A janela mostra BETTYVALORABETTY.",
                "A janela mostra 100%.",
            ]
        )
        with patch.object(qwen, "_ollama_client", client):
            valid = qwen.comentar_tela("Uma janela exibe 98% de progresso.")
            invalid = qwen.comentar_tela("Uma janela exibe 98% de progresso.")

        self.assertIn("98%", valid)
        self.assertIn("98%", invalid)
        self.assertNotIn("100%", invalid)

    def test_empty_model_response_and_local_communication_failure_are_reported(self):
        with patch.object(
            qwen,
            "_ollama_client",
            FakeOllamaClient([""]),
        ):
            with self.assertRaisesRegex(RuntimeError, "resposta vazia"):
                qwen.ask_qwen("que horas são?")

        client = FakeOllamaClient([httpx.ConnectError("connection refused")])
        with patch.object(qwen, "_ollama_client", client):
            with self.assertRaisesRegex(RuntimeError, "Ollama local"):
                qwen.ask_qwen("que horas são?")

    def test_missing_local_model_is_reported_explicitly(self):
        missing_model = ollama.ResponseError("model not found", 404)
        with patch.object(qwen, "_ollama_client", FakeOllamaClient([missing_model])):
            with self.assertRaisesRegex(RuntimeError, "não está instalado"):
                qwen.ask_qwen("que horas são?")

    def test_numeric_markers_are_ordered_and_support_more_than_26_values(self):
        values = [str(index) for index in range(30)]
        text = " ".join(values)
        protected, stored = qwen._protect_numeric_values(text)
        self.assertEqual(values, stored)
        self.assertEqual(values, [
            str(index)
            for index in range(30)
            if f"BETTYVALOR{qwen._indice_em_letras(index)}BETTY" in protected
        ])
        self.assertIsNone(
            qwen._restore_numeric_values(
                "BETTYVALORBBETTYBETTYVALORABETTY",
                values,
            )
        )


if __name__ == "__main__":
    unittest.main()
