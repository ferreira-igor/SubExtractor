import json
import os
import shutil
import subprocess
import sys
import types
import threading
import tempfile
import unittest
from pathlib import Path
from datetime import timedelta
from unittest.mock import patch, Mock

# The production image installs croniter. Keep unit tests runnable in minimal
# source-checkout environments by providing a tiny import-only stand-in.
try:
    import croniter  # noqa: F401
except ModuleNotFoundError:
    croniter_module = types.ModuleType("croniter")

    class _Croniter:
        @staticmethod
        def is_valid(expression):
            return bool(expression and len(expression.split()) == 5)

        def __init__(self, *_args, **_kwargs):
            raise RuntimeError("Scheduling iteration is not exercised by these tests")

    croniter_module.croniter = _Croniter
    sys.modules["croniter"] = croniter_module

from subextractor import scheduler


class ComposeLanguageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which("docker") or subprocess.run(
            ["docker", "compose", "version"], capture_output=True, check=False
        ).returncode:
            raise unittest.SkipTest("requires Docker Compose")

    def test_language_default_empty_and_override(self):
        compose_file = Path(__file__).resolve().parents[1] / "compose.yml"
        with tempfile.TemporaryDirectory() as temp:
            env_file = Path(temp) / "empty.env"
            env_file.write_text("", encoding="utf-8")
            for value, expected in ((None, "en,pt-BR"), ("", ""), ("fr", "fr")):
                with self.subTest(value=value):
                    env = os.environ.copy()
                    env.pop("LANGS", None)
                    if value is not None:
                        env["LANGS"] = value
                    result = subprocess.run(
                        ["docker", "compose", "--env-file", str(env_file),
                         "-f", str(compose_file), "config", "--format", "json"],
                        cwd=temp, env=env, capture_output=True, text=True, check=True,
                    )
                    config = json.loads(result.stdout)
                    self.assertEqual(
                        config["services"]["subextractor"]["environment"]["LANGS"],
                        expected,
                    )


class SchedulerTests(unittest.TestCase):
    def tearDown(self):
        scheduler._ACTIVE_PROCESS = None

    def test_build_command_uses_compose_environment(self):
        env = {
            "LANGS": "en-US,pt-BR",
            "NO_SDH": "1",
            "NO_FORCED": "0",
            "NO_COMMENTARY": "true",
            "NO_OCR": "0",
            "SUPPORT_ALTERNATIVE_FORMATS": "1",
            "DRY_RUN": "0",
            "OVERWRITE": "1",
        }
        with patch.dict(os.environ, env, clear=True):
            command = scheduler.build_command()

        self.assertEqual(command[1:3], ["/app/subextractor.py", "/media"])
        self.assertIn("--langs", command)
        self.assertIn("en-US,pt-BR", command)
        self.assertIn("--no-sdh", command)
        self.assertNotIn("--no-forced", command)
        self.assertIn("--no-commentary", command)
        self.assertIn("--support-alternative-formats", command)
        self.assertIn("--overwrite", command)
        self.assertNotIn("--no-ocr", command)
        self.assertNotIn("--dry-run", command)

    def test_empty_languages_means_all_languages(self):
        with patch.dict(os.environ, {"LANGS": ""}, clear=True):
            command = scheduler.build_command()
        self.assertNotIn("--langs", command)

    def test_default_languages_include_all_english_variants(self):
        with patch.dict(os.environ, {}, clear=True):
            command = scheduler.build_command()
        self.assertEqual(command[command.index("--langs") + 1], "en,pt-BR")

    def test_invalid_language_fails_fast(self):
        with patch.dict(os.environ, {"LANGS": "english,pt-BR"}, clear=True):
            with self.assertRaisesRegex(ValueError, "Invalid language code"):
                scheduler.build_command()

    def test_invalid_boolean_fails_fast(self):
        with patch.dict(os.environ, {"NO_OCR": "sometimes"}, clear=True):
            with self.assertRaisesRegex(ValueError, "NO_OCR"):
                scheduler.env_bool("NO_OCR")

    def test_run_scan_uses_new_process_session_and_returns_status(self):
        fake = Mock()
        fake.wait.return_value = 0
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(scheduler.subprocess, "Popen", return_value=fake) as popen:
            self.assertEqual(scheduler.run_scan(), 0)
        self.assertTrue(popen.call_args.kwargs["start_new_session"])
        fake.wait.assert_called_once_with(timeout=None)

    def test_scan_timeout_polling_does_not_kill_a_normal_long_scan(self):
        stop_event = threading.Event()
        fake = Mock()
        fake.wait.side_effect = [
            scheduler.subprocess.TimeoutExpired(cmd="subextractor", timeout=1),
            0,
        ]
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(scheduler.subprocess, "Popen", return_value=fake), \
             patch.object(scheduler.os, "killpg") as killpg:
            self.assertEqual(scheduler.run_scan(stop_event), 0)
        killpg.assert_not_called()
        self.assertEqual(fake.wait.call_count, 2)

    def test_scheduler_rebases_after_a_scan_instead_of_catching_up_missed_runs(self):
        bases = []

        class FakeCroniter:
            @staticmethod
            def is_valid(_expression):
                return True

            def __init__(self, expression, base):
                self.expression = expression
                self.base = base
                bases.append(base)

            def get_next(self, _kind):
                return self.base + timedelta(minutes=1)

        class FakeStopEvent:
            def __init__(self):
                self.calls = 0

            def is_set(self):
                return False

            def wait(self, _delay):
                self.calls += 1
                return self.calls == 2

            def set(self):
                pass

        stop_event = FakeStopEvent()
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(scheduler, "MEDIA_DIR", Path(temp)), \
             patch.dict(os.environ, {
                 "SCHEDULER": "*/5 * * * *", "TZ": "UTC", "STARTUP_SCAN": "0",
                 "LANGS": "",
             }, clear=True), \
             patch.object(scheduler, "croniter", FakeCroniter), \
             patch.object(scheduler.threading, "Event", return_value=stop_event), \
             patch.object(scheduler.signal, "signal"), \
             patch.object(scheduler, "run_scan", return_value=0) as run_scan:
            self.assertEqual(scheduler.main(), 0)

        self.assertEqual(run_scan.call_count, 1)
        self.assertEqual(len(bases), 2)
        self.assertGreaterEqual(bases[1], bases[0])

    def test_scheduler_rejects_six_field_cron_expression(self):
        class FakeCroniter:
            @staticmethod
            def is_valid(_expression):
                return True

        with tempfile.TemporaryDirectory() as temp, \
             patch.object(scheduler, "MEDIA_DIR", Path(temp)), \
             patch.dict(os.environ, {"SCHEDULER": "* * * * * *", "TZ": "UTC"}, clear=True), \
             patch.object(scheduler, "croniter", FakeCroniter):
            self.assertEqual(scheduler.main(), 2)

    def test_shutdown_forwards_sigterm_to_active_process_group(self):
        stop_event = threading.Event()
        active = Mock()
        active.pid = 4321
        active.poll.return_value = None
        scheduler._ACTIVE_PROCESS = active
        with patch.object(scheduler.os, "killpg") as killpg:
            scheduler.request_shutdown(stop_event, scheduler.signal.SIGTERM)
        self.assertTrue(stop_event.is_set())
        killpg.assert_called_once_with(4321, scheduler.signal.SIGTERM)

    def test_shutdown_ignores_already_exited_process(self):
        stop_event = threading.Event()
        active = Mock()
        active.pid = 4321
        active.poll.return_value = 0
        scheduler._ACTIVE_PROCESS = active
        with patch.object(scheduler.os, "killpg") as killpg:
            scheduler.request_shutdown(stop_event, scheduler.signal.SIGTERM)
        killpg.assert_not_called()


if __name__ == "__main__":
    unittest.main()
