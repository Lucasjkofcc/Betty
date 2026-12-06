import json
import random
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from betty.skills import autonomy


class AutonomyTests(unittest.TestCase):
    def setUp(self):
        from betty import sync_service

        self.sync_service = sync_service
        self.temp = tempfile.TemporaryDirectory()
        self.memory_file = autonomy.memory.MEMORY_FILE
        autonomy.memory.MEMORY_FILE = Path(self.temp.name) / "memory.json"
        self.sync_patch = patch("betty.sync_service.enqueue_upsert")
        self.enqueue = self.sync_patch.start()

    def tearDown(self):
        self.sync_patch.stop()
        autonomy.memory.MEMORY_FILE = self.memory_file
        self.temp.cleanup()

    def test_relevant_knowledge_context_includes_sources_and_epistemic_status(self):
        autonomy.save_knowledge(
            subject="Hipopótamos",
            description="Mamíferos semiaquáticos",
            explanation="Hipopótamos passam muito tempo na água.",
            sources=[{"title": "Fonte zoológica", "url": "https://example.test/hipopotamos"}],
            evidence_status="source_supported",
        )
        context = autonomy.retrieve_knowledge_context(
            "O que você aprendeu sobre hipopótamos?"
        )
        self.assertIn("Hipopótamos", context)
        self.assertIn("Fonte zoológica", context)
        self.assertIn("https://example.test/hipopotamos", context)
        self.assertIn("fato com suporte", context.casefold())

    def test_knowledge_persists_and_is_retrievable_after_reinitialization(self):
        record = autonomy.save_knowledge(
            subject="Protocolo DNS",
            description="Resolução de nomes",
            explanation="DNS traduz nomes de domínio.",
            sources=[{"title": "RFC", "url": "https://example.test/dns", "excerpt": "DNS"}],
            confidence=0.5,
            evidence_status="source_supported",
            supported_claims=[{"text": "DNS traduz nomes.", "quote": "DNS", "source_index": 0}],
        )

        recovered = autonomy.get_knowledge("DNS")
        self.assertEqual(record["id"], recovered[0]["id"])
        self.assertEqual("source_supported", recovered[0]["evidence_status"])
        self.assertTrue(autonomy.memory.MEMORY_FILE.exists())
        self.enqueue.assert_called()
        args = self.enqueue.call_args.args
        self.assertEqual("betty_memory", args[0])
        self.assertTrue(args[1].startswith("knowledge:"))

    def test_conflicting_update_preserves_both_versions_for_review(self):
        autonomy.save_knowledge(
            subject="Porta DNS",
            description="Primeira fonte",
            explanation="O DNS usa a porta 53.",
            evidence_status="source_supported",
            supported_claims=[{"text": "O DNS usa a porta 53."}],
        )
        updated = autonomy.save_knowledge(
            subject="Porta DNS",
            description="Outra fonte",
            explanation="O DNS usa a porta 5353.",
            evidence_status="source_supported",
            supported_claims=[{"text": "O DNS usa a porta 5353."}],
        )

        self.assertEqual("contradictory", updated["evidence_status"])
        self.assertTrue(updated["needs_review"])
        self.assertEqual(1, len(updated["conflicts"]))
        self.assertEqual(1, len(updated["previous_versions"]))

    def test_learning_uses_source_quotes_and_existing_browser_path(self):
        sources = [{
            "title": "Fonte",
            "url": "https://example.test/topic",
            "excerpt": "Uma frase documentada sobre o tópico.",
        }]
        synthesis = {
            "description": "Descrição",
            "claims": [{
                "text": "A frase está documentada.",
                "quote": "Uma frase documentada",
                "source_index": 0,
            }],
            "examples": [],
            "applications": [],
            "open_questions": [],
        }
        with (
            patch.object(autonomy, "_safe_search", return_value=sources),
            patch.object(autonomy, "_summarize_sources", return_value=synthesis),
        ):
            result = autonomy.learn("Tópico de teste")

        self.assertEqual("completed", result["status"])
        self.assertEqual("source_supported", result["knowledge"]["evidence_status"])
        self.assertEqual("https://example.test/topic", result["knowledge"]["sources"][0]["url"])

    def test_cancellation_during_synthesis_does_not_save_partial_knowledge(self):
        cancelled = threading.Event()
        sources = [{
            "title": "Fonte",
            "url": "https://example.test/topic",
            "excerpt": "Texto factual.",
        }]

        def cancel_synthesis(_topic, _sources, *, cancelled):
            cancelled.set()
            return None

        with (
            patch.object(autonomy, "_safe_search", return_value=sources),
            patch.object(autonomy, "_summarize_sources", side_effect=cancel_synthesis),
            patch.object(autonomy, "save_knowledge") as save_knowledge,
        ):
            result = autonomy.learn("Tópico interrompido", cancelled=cancelled)

        self.assertEqual("cancelled", result["status"])
        save_knowledge.assert_not_called()

    def test_browser_research_uses_shared_browser_skill(self):
        from betty.skills import browser

        with (
            patch.object(browser, "open_browser", return_value=True) as open_browser,
            patch.object(browser, "get_search_results", return_value=[
                {"title": "Fonte", "url": "https://example.test"}
            ]),
            patch.object(browser, "read_page", return_value={
                "title": "Página",
                "url": "https://example.test/",
                "text": "Texto de fonte.",
            }),
        ):
            results = autonomy._safe_search("assunto", threading.Event())

        self.assertEqual(1, len(results))
        self.assertEqual("Texto de fonte.", results[0]["excerpt"])
        self.assertEqual(2, open_browser.call_count)

    def test_spoiler_sensitive_research_never_opens_result_pages(self):
        from betty.skills import browser

        with (
            patch.object(browser, "open_browser", return_value=True) as open_browser,
            patch.object(browser, "get_search_results", return_value=[
                {"title": "Anúncio oficial de nova temporada", "url": "https://example.test/news"},
                {"title": "Final explicado: morte de personagem", "url": "https://example.test/spoiler"},
            ]),
            patch.object(browser, "read_page", side_effect=AssertionError("must not read source pages")),
        ):
            sources = autonomy._safe_search(
                "Re:Zero",
                threading.Event(),
                spoiler_sensitive=True,
                news_mode=True,
            )

        self.assertEqual(1, len(sources))
        self.assertEqual("date_unverified", sources[0]["freshness"])
        open_browser.assert_called_once()

    def test_explicit_interest_signals_update_profiles_but_casual_mentions_do_not(self):
        result = autonomy.observe_interest_message("Comecei a aprender Lua.")
        interest = next(
            item for item in autonomy.get_interests()
            if item["name"] == "Lua"
        )
        self.assertEqual("added", result["status"])
        self.assertEqual("learning", interest["state"])
        self.assertEqual("confirmed", interest["interest_type"])

        casual = autonomy.observe_interest_message("Vi alguém falando sobre Go.")
        self.assertEqual("not_added", casual["status"])
        self.assertFalse(any(item["name"] == "go" for item in autonomy.get_interests()))

    def test_repeated_curiosity_is_added_only_after_spaced_observations(self):
        question = "Como funciona o algoritmo de Voronoi?"
        first = autonomy.observe_interest_message(question)
        self.assertEqual("not_added", first["status"])

        observations = autonomy.memory.load_memory()[
            autonomy.INTEREST_OBSERVATIONS_KEY
        ]
        key, record = next(iter(observations.items()))
        record["last_seen"] = "2000-01-01T00:00:00+00:00"
        observations[key] = record
        autonomy.memory.save_memory(autonomy.INTEREST_OBSERVATIONS_KEY, observations)
        second = autonomy.observe_interest_message(question)
        self.assertEqual("not_added", second["status"])

        observations = autonomy.memory.load_memory()[
            autonomy.INTEREST_OBSERVATIONS_KEY
        ]
        observations[key]["last_seen"] = "2000-01-01T00:00:00+00:00"
        autonomy.memory.save_memory(autonomy.INTEREST_OBSERVATIONS_KEY, observations)
        third = autonomy.observe_interest_message(question)

        self.assertEqual("added_recurring", third["status"])
        self.assertEqual("algoritmo de voronoi", third["name"])

    def test_occasional_interests_decay_without_mutating_the_saved_profile(self):
        interest = autonomy.add_interest(
            "festival de cinema",
            interest_type="occasional",
            state="following",
        )
        key = autonomy.LUCAS_INTERESTS_KEY
        profile = autonomy.memory.load_memory()[key]
        next(item for item in profile if item["id"] == interest["id"])[
            "last_mentioned"
        ] = "2000-01-01T00:00:00+00:00"
        autonomy.memory.save_memory(key, profile)

        self.assertFalse(any(
            item["id"] == interest["id"] for item in autonomy.get_interests()
        ))
        saved = next(
            item for item in autonomy.memory.load_memory()[key]
            if item["id"] == interest["id"]
        )
        self.assertEqual("following", saved["state"])

    def test_activity_provider_can_add_a_new_safe_activity_category(self):
        class FixedRng:
            @staticmethod
            def random():
                return 0.0

            @staticmethod
            def choice(values):
                return values[0]

        manager = autonomy.AutonomyManager(
            rng=FixedRng(),
            interval_seconds=1800,
            initial_delay_seconds=3600,
        )
        manager.register_activity_provider(
            lambda _context: {
                "category": "project_scouting",
                "activity_kind": "research",
                "topic": "projetos de visualização em Python",
                "search_query": "projetos GitHub de visualização em Python",
            }
        )
        selection = manager._add_provider_activity({
            "category": "random_exploration",
            "activity_kind": "research",
            "topic": "assunto-base",
            "search_query": "assunto-base",
        })
        self.assertEqual("project_scouting", selection["category"])
        self.assertNotIn("runner", selection)

    def test_concurrent_memory_updates_do_not_lose_keys(self):
        threads = [
            threading.Thread(
                target=autonomy.memory.save_memory,
                args=(f"parallel:{index}", index),
            )
            for index in range(20)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=2)
        loaded = autonomy.memory.load_memory()
        self.assertEqual(20, sum(key.startswith("parallel:") for key in loaded))

    def test_initial_interest_profiles_are_separate_and_anime_progress_is_unknown(self):
        lucas = autonomy.get_interests("lucas")
        betty = autonomy.get_interests("betty")
        rezero = next(item for item in lucas if item["name"] == "Re:Zero")

        self.assertEqual("unknown", rezero["progress"])
        self.assertTrue(rezero["spoiler_sensitive"])
        self.assertTrue(all(item["owner"] == "lucas" for item in lucas))
        self.assertTrue(all(item["owner"] == "betty" for item in betty))

    def test_excluded_interests_are_not_resurfaced_and_progress_can_be_corrected(self):
        autonomy.add_interest("Evangelion")
        self.assertTrue(autonomy.update_interest_progress("Evangelion", "episódio 6"))
        self.assertTrue(autonomy.rename_interest("Evangelion", "Neon Genesis Evangelion"))
        self.assertTrue(autonomy.remove_interest("Neon Genesis Evangelion"))
        self.assertFalse(any(
            item["name"] == "Neon Genesis Evangelion"
            for item in autonomy.get_interests()
        ))

    def test_remote_memory_updates_are_applied_without_requeueing(self):
        from betty import sync_service

        with patch("betty.sync_service.enqueue_upsert", side_effect=AssertionError("loop")):
            sync_service._apply_memory_remote({
                "id": "knowledge:remote",
                "value": {"subject": "Remote knowledge"},
            })
        self.assertEqual(
            "Remote knowledge",
            autonomy.memory.load_memory()["knowledge:remote"]["subject"],
        )

    def test_interest_distribution_can_be_configured_and_user_search_is_targeted(self):
        env = {
            "BETTY_AUTONOMY_WEIGHT_LUCAS": "1",
            "BETTY_AUTONOMY_WEIGHT_BETTY": "0",
            "BETTY_AUTONOMY_WEIGHT_RANDOM": "0",
            "BETTY_AUTONOMY_WEIGHT_CURIOSITY": "0",
            "BETTY_AUTONOMY_WEIGHT_REVIEW": "0",
            "BETTY_AUTONOMY_WEIGHT_PROJECT": "0",
        }
        manager = autonomy.AutonomyManager(
            rng=random.Random(1),
            interval_seconds=1800,
            initial_delay_seconds=3600,
        )
        with patch.dict("os.environ", env):
            selection = manager.choose_activity(owner="lucas", mode="projects")
        self.assertEqual("lucas_interest", selection["category"])
        self.assertEqual("lucas", selection["interest_owner"])
        self.assertIn("GitHub", selection["search_query"])

    def test_invalid_and_out_of_range_numeric_configuration_is_safe(self):
        env = {
            "BETTY_AUTONOMY_INTERVAL_SECONDS": "NaN",
            "BETTY_AUTONOMY_INITIAL_DELAY_SECONDS": "-50",
            "BETTY_AUTONOMY_MAX_DAILY_ACTIVITIES": "999",
        }
        with patch.dict("os.environ", env):
            manager = autonomy.AutonomyManager()

        self.assertEqual(21600, manager.interval_seconds)
        self.assertEqual(0, manager.initial_delay_seconds)
        self.assertEqual(24, manager.max_daily_activities)

    def test_offline_knowledge_write_uses_existing_memory_sync_queue(self):
        autonomy.save_knowledge(
            subject="Armazenamento offline",
            description="Nota local",
            explanation="A nota permanece no arquivo local.",
        )
        self.assertTrue(autonomy.memory.MEMORY_FILE.exists())
        self.enqueue.assert_called_once()

    def test_topic_selection_avoids_recent_topics(self):
        recent = autonomy.DEFAULT_TOPICS[0]
        autonomy.memory.save_memory(autonomy.HISTORY_KEY, [
            {"topic": recent, "category": "research"}
        ])
        manager = autonomy.AutonomyManager(
            rng=random.Random(3),
            interval_seconds=1800,
            initial_delay_seconds=3600,
        )
        selected = [manager.choose_activity() for _ in range(12)]
        self.assertTrue(all(item["topic"] != recent for item in selected))
        manager.stop()

    def test_activity_selection_varies_category_and_avoids_recent_repeats(self):
        manager = autonomy.AutonomyManager(
            rng=random.Random(8),
            interval_seconds=1800,
            initial_delay_seconds=3600,
        )
        choices = []
        for _ in range(12):
            choice = manager.choose_activity()
            choices.append(choice)
            autonomy.memory.save_memory(autonomy.HISTORY_KEY, [
                *autonomy.activity_history(autonomy.MAX_ACTIVITY_HISTORY),
                {"topic": choice["topic"], "category": choice["category"]},
            ])
        recent_topics = [item["topic"] for item in choices[-8:]]
        self.assertGreater(len(set(recent_topics)), 1)
        categories = {item["category"] for item in choices}
        self.assertGreaterEqual(len(categories), 2)
        manager.stop()

    def test_spontaneous_curiosity_is_model_chosen_and_persisted(self):
        env = {
            "BETTY_AUTONOMY_WEIGHT_LUCAS": "0",
            "BETTY_AUTONOMY_WEIGHT_BETTY": "0",
            "BETTY_AUTONOMY_WEIGHT_RANDOM": "0",
            "BETTY_AUTONOMY_WEIGHT_CURIOSITY": "1",
            "BETTY_AUTONOMY_WEIGHT_REVIEW": "0",
            "BETTY_AUTONOMY_WEIGHT_PROJECT": "0",
        }
        manager = autonomy.AutonomyManager()
        with (
            patch.dict("os.environ", env),
            patch(
                "betty.qwen._call_qwen",
                return_value='{"topic":"Hipopótamos","reason":"A vida semiaquática desses mamíferos é um tema pesquisável."}',
            ) as choose_topic,
            patch.object(autonomy, "learn", return_value={
                "status": "completed",
                "knowledge": {"id": "knowledge:hipopotamos"},
            }) as learn,
        ):
            result = manager.run_one()

        self.assertEqual("completed", result["status"])
        self.assertEqual("Hipopótamos", learn.call_args.args[0])
        self.assertIn(
            "Não dependa dos interesses do Lucas",
            choose_topic.call_args.args[0],
        )
        activity = autonomy.activity_history(1)[0]
        self.assertEqual("Hipopótamos", activity["topic"])
        self.assertEqual("curiosity", activity["source_bucket"])
        self.assertIn("knowledge:hipopotamos", activity["knowledge_ids"])
        manager.stop()

    def test_spontaneous_curiosity_rejects_a_recent_topic_and_retries_once(self):
        autonomy.memory.save_memory(autonomy.HISTORY_KEY, [{
            "category": "spontaneous_curiosity",
            "source_bucket": "curiosity",
            "topic": "Hipopótamos",
            "knowledge_ids": [],
        }])
        manager = autonomy.AutonomyManager()
        with patch(
            "betty.qwen._call_qwen",
            side_effect=[
                '{"topic":"Hipopótamos","reason":"Repetição"}',
                '{"topic":"Vulcões submarinos","reason":"Fenômeno natural pouco conhecido"}',
            ],
        ) as choose_topic:
            proposal = manager._choose_spontaneous_topic()

        self.assertEqual("Vulcões submarinos", proposal["topic"])
        self.assertEqual(2, choose_topic.call_count)
        manager.stop()

    def test_spontaneous_curiosity_rejects_offensive_cyber_topics(self):
        manager = autonomy.AutonomyManager()
        with patch(
            "betty.qwen._call_qwen",
            side_effect=[
                '{"topic":"roubo de credenciais","reason":"proposta insegura"}',
                '{"topic":"migração de borboletas","reason":"fenômeno natural"}',
            ],
        ) as choose_topic:
            proposal = manager._choose_spontaneous_topic()

        self.assertEqual("migração de borboletas", proposal["topic"])
        self.assertEqual(2, choose_topic.call_count)
        manager.stop()

    def test_spontaneous_curiosity_cancellation_skips_research(self):
        manager = autonomy.AutonomyManager()
        activity = {
            "activity_kind": "spontaneous_curiosity",
            "topic": "sessão de curiosidade espontânea",
        }

        def cancel_after_model(*_args, **_kwargs):
            manager._cancel.set()
            return '{"topic":"Vulcões","reason":"Fenômeno natural"}'

        with (
            patch("betty.qwen._call_qwen", side_effect=cancel_after_model),
            patch.object(autonomy, "learn") as learn,
        ):
            result = manager._execute_activity(activity, "activity-1")

        self.assertEqual("cancelled", result["status"])
        learn.assert_not_called()
        manager.stop()

    def test_experiment_projects_are_isolated_and_run_only_internal_demo_code(self):
        projects = Path(self.temp.name) / "experiments"
        with patch.dict("os.environ", {"BETTY_AUTONOMY_PROJECTS_DIR": str(projects)}):
            result = autonomy.create_demo_project(rng=random.Random(2))
            found = autonomy.list_projects()

        self.assertEqual("tested", result["status"])
        self.assertTrue(Path(result["path"]).is_relative_to(projects))
        self.assertEqual(1, len(found))
        self.assertTrue((Path(result["path"]) / "README.txt").exists())

    def test_resource_pressure_defers_work_and_pause_stop_are_persistent(self):
        manager = autonomy.AutonomyManager(
            resource_status=lambda: {
                "available": True,
                "limits": {"cpu_global": 90},
                "last": {"cpu_global": 85},
            },
            interval_seconds=1800,
            initial_delay_seconds=3600,
        )
        self.assertFalse(manager._resources_safe())
        manager.start()
        paused = manager.pause()
        self.assertTrue(paused["paused"])
        stopped = manager.stop()
        self.assertFalse(stopped["enabled"])

    def test_pending_one_shot_request_survives_manager_reinitialization(self):
        autonomy.memory.save_memory(autonomy.STATE_KEY, {
            "enabled": True,
            "paused": False,
            "one_shot": True,
            "requested": True,
            "requested_owner": "lucas",
            "requested_topic": "algoritmos de busca",
            "requested_mode": "concept",
        })

        manager = autonomy.AutonomyManager()

        self.assertTrue(manager.status()["enabled"])
        self.assertTrue(manager._one_shot)
        self.assertTrue(manager._requested)
        self.assertEqual("algoritmos de busca", manager._requested_topic)
        manager.stop()

    def test_autonomy_starts_by_default_and_explicit_stop_persists(self):
        with patch.dict("os.environ", {}, clear=True):
            manager = autonomy.AutonomyManager()
            self.assertTrue(manager.status()["enabled"])
            manager.stop()

            restarted = autonomy.AutonomyManager()

        self.assertFalse(restarted.status()["enabled"])
        self.assertTrue(restarted._disabled_by_user)
        restarted.stop()

    def test_application_shutdown_preserves_automatic_autonomy_preference(self):
        with patch.dict("os.environ", {}, clear=True):
            manager = autonomy.AutonomyManager()
            manager.shutdown()

            restarted = autonomy.AutonomyManager()

        self.assertTrue(restarted.status()["enabled"])
        self.assertFalse(restarted._disabled_by_user)
        restarted.stop()

    def test_in_progress_topic_is_resumed_after_manager_reinitialization(self):
        activity = {
            "category": "spontaneous_curiosity",
            "activity_kind": "research",
            "topic": "Vulcões submarinos",
            "reason": "Retomada da pesquisa interrompida",
            "source_bucket": "curiosity",
            "activity_id": "interrupted-activity",
        }
        autonomy.memory.save_memory(autonomy.STATE_KEY, {
            "enabled": True,
            "paused": False,
            "active_activity": activity,
        })
        manager = autonomy.AutonomyManager(
            interval_seconds=1800,
            initial_delay_seconds=3600,
        )
        resumed = threading.Event()
        captured = {}

        def capture_resume(**kwargs):
            captured.update(kwargs)
            resumed.set()

        with patch.object(manager, "run_one", side_effect=capture_resume):
            manager.resume()
            self.assertTrue(resumed.wait(2))
        manager.stop()

        self.assertEqual("Vulcões submarinos", captured["activity_override"]["topic"])
        self.assertEqual("interrupted-activity", captured["activity_override"]["activity_id"])

    def test_environment_enable_makes_persisted_one_shot_mode_continuous(self):
        autonomy.memory.save_memory(autonomy.STATE_KEY, {
            "enabled": True,
            "paused": False,
            "one_shot": True,
            "requested": True,
        })

        with patch.dict("os.environ", {"BETTY_AUTONOMY_ENABLED": "true"}):
            manager = autonomy.AutonomyManager()

        self.assertTrue(manager.status()["enabled"])
        self.assertFalse(manager._one_shot)
        manager.stop()

    def test_one_shot_request_runs_on_scheduler_thread(self):
        manager = autonomy.AutonomyManager(
            interval_seconds=1800,
            initial_delay_seconds=3600,
        )
        manager.stop()
        completed = threading.Event()
        with patch.object(manager, "run_one", side_effect=lambda **_kwargs: completed.set()):
            manager.request_activity()
            self.assertTrue(completed.wait(2))
        manager.stop()

    def test_user_interrupt_has_fresh_cancel_context_for_next_activity(self):
        manager = autonomy.AutonomyManager(
            interval_seconds=1800,
            initial_delay_seconds=3600,
        )
        first_cancel = threading.Event()
        manager._cancel = first_cancel
        manager.interrupt()
        self.assertTrue(manager._cancel.is_set())

        with (
            patch.object(manager, "choose_activity", return_value={
                "category": "random_exploration",
                "topic": "Nova atividade",
                "reason": "teste",
                "activity_kind": "research",
                "search_query": "Nova atividade",
            }),
            patch.object(autonomy, "learn", return_value={
                "status": "completed",
                "knowledge": {"id": "knowledge:nova"},
            }),
        ):
            result = manager.run_one()

        self.assertEqual("completed", result["status"])
        self.assertIsNot(manager._cancel, first_cancel)
        self.assertFalse(manager._cancel.is_set())
        manager.stop()

    def test_repeated_interrupts_and_shutdown_stop_all_new_work(self):
        manager = autonomy.AutonomyManager(
            interval_seconds=1800,
            initial_delay_seconds=3600,
        )
        manager.interrupt()
        manager.interrupt()
        self.assertTrue(manager._cancel.is_set())
        manager.shutdown()
        self.assertTrue(manager._shutdown_event.is_set())
        result = manager.run_one()
        self.assertEqual("cancelled", result["status"])
        manager.stop()


if __name__ == "__main__":
    unittest.main()
