import queue
import json
import threading
import unittest
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree

import numpy as np

from main import MAX_PARTIAL_CHARS, STTApp, tail_preview
from stt.audio import AudioCapture, resample
from stt.config import DEFAULTS, MODEL_LOADING_ON_DEMAND, MODEL_LOADING_STARTUP
from stt.dbus_service import DBusService
from stt.transcriber import Transcriber
from stt.typing import Typer
from stt.vad import SpeechDetector


ROOT = Path(__file__).resolve().parent.parent
EXTENSION_JS = ROOT / "extension" / "extension.js"
SCHEMA_XML = (
    ROOT
    / "extension"
    / "schemas"
    / "org.gnome.shell.extensions.wayscribe-stt.gschema.xml"
)


class _FakeVad:
    def reset(self):
        pass

    def update(self, _chunk):
        return False


class _FakeStream:
    samplerate = 16000

    def __init__(self):
        self.started = False

    def start(self):
        self.started = True

    def close(self):
        pass


class _SequenceVad:
    def __init__(self, results):
        self._results = iter(results)

    def reset(self):
        pass

    def update(self, _chunk):
        return next(self._results)


class AudioTests(unittest.TestCase):
    def test_resample_preserves_duration(self):
        source = np.linspace(-1.0, 1.0, 48000, dtype=np.float32)
        output = resample(source, 48000, 16000)
        self.assertEqual(len(output), 16000)
        self.assertEqual(output.dtype, np.float32)

    def test_start_clears_the_previous_utterance(self):
        with mock.patch("stt.audio.SpeechDetector", return_value=_FakeVad()):
            capture = AudioCapture()
        capture._chunks = [np.ones(16000, dtype=np.float32)]
        capture._seconds = 1.0
        stream = _FakeStream()

        with mock.patch("stt.audio.sd.InputStream", return_value=stream):
            capture.start()

        self.assertTrue(stream.started)
        self.assertEqual(capture._chunks, [])
        self.assertEqual(capture._seconds, 0.0)
        self.assertEqual(capture.state, "listening")

    def test_failed_start_returns_to_idle(self):
        with mock.patch("stt.audio.SpeechDetector", return_value=_FakeVad()):
            capture = AudioCapture()

        with mock.patch(
            "stt.audio.sd.InputStream",
            side_effect=RuntimeError("microphone unavailable"),
        ):
            with self.assertRaisesRegex(RuntimeError, "microphone unavailable"):
                capture.start()

        self.assertIsNone(capture._stream)
        self.assertEqual(capture.state, "idle")

    def test_default_capture_never_discards_earlier_audio(self):
        with mock.patch("stt.audio.SpeechDetector", return_value=_FakeVad()):
            capture = AudioCapture()
        capture.rate = 16000

        for _ in range(700):
            capture._callback(
                np.ones((16000, 1), dtype=np.float32),
                16000,
                None,
                None,
            )

        self.assertEqual(len(capture.all_audio()), 700 * 16000)
        self.assertEqual(capture._seconds, 700.0)

    def test_silence_duration_starts_only_after_detected_speech(self):
        with mock.patch("stt.audio.SpeechDetector", return_value=_FakeVad()):
            capture = AudioCapture()
        capture.vad = _SequenceVad([False, True, False])
        chunk = np.ones((480, 1), dtype=np.float32)

        with mock.patch("stt.audio.time.monotonic", side_effect=[10.0, 11.75]):
            capture._callback(chunk, 480, None, None)
            self.assertFalse(capture.has_speech)
            capture._callback(chunk, 480, None, None)
            self.assertTrue(capture.has_speech)
            capture._callback(chunk, 480, None, None)
            self.assertAlmostEqual(capture.silence_seconds, 1.75)


class PreviewTests(unittest.TestCase):
    def test_default_preview_is_a_compact_rolling_tail(self):
        self.assertEqual(MAX_PARTIAL_CHARS, 48)
        preview = tail_preview("word " * 100)
        self.assertTrue(preview.startswith("\u2026 "))
        self.assertLessEqual(len(preview), MAX_PARTIAL_CHARS + 2)

    def test_long_preview_keeps_the_newest_complete_words(self):
        text = "old words " + "x" * 20 + " newest words stay visible"

        preview = tail_preview(text, limit=28)

        self.assertTrue(preview.startswith("\u2026 "))
        self.assertTrue(preview.endswith("newest words stay visible"))
        self.assertNotIn("old words", preview)


class VadTests(unittest.TestCase):
    def test_energy_detector_can_confirm_speech_when_silero_misses(self):
        detector = SpeechDetector.__new__(SpeechDetector)
        detector._silero = mock.Mock()
        detector._silero.update.return_value = False
        detector._energy = mock.Mock()
        detector._energy.update.return_value = True
        chunk = np.ones(480, dtype=np.float32)

        self.assertTrue(detector.update(chunk))
        detector._silero.update.assert_called_once_with(chunk)
        detector._energy.update.assert_called_once_with(chunk)


class TranscriberTests(unittest.TestCase):
    def test_final_transcription_receives_every_captured_sample(self):
        class Segment:
            text = "complete"

        class Model:
            def __init__(self):
                self.audio = None
                self.options = None

            def transcribe(self, audio, **options):
                self.audio = audio
                self.options = options
                return [Segment()], None

        transcriber = Transcriber.__new__(Transcriber)
        transcriber.cfg = mock.Mock()
        transcriber.cfg.get.side_effect = lambda key: "en" if key == "language" else None
        transcriber.model = Model()
        audio = np.arange(16000, dtype=np.float32)

        self.assertEqual(transcriber._transcribe(audio, final=True), "complete")
        np.testing.assert_array_equal(transcriber.model.audio, audio)
        self.assertFalse(transcriber.model.options["vad_filter"])
        self.assertTrue(transcriber.model.options["without_timestamps"])
        self.assertTrue(transcriber.model.options["condition_on_previous_text"])

    def test_partial_transcription_uses_the_low_latency_decode_path(self):
        class Model:
            def __init__(self):
                self.options = None

            def transcribe(self, _audio, **options):
                self.options = options
                return [], None

        transcriber = Transcriber.__new__(Transcriber)
        transcriber.cfg = mock.Mock()
        transcriber.cfg.get.return_value = "en"
        transcriber.model = Model()

        transcriber._transcribe(np.ones(16000, dtype=np.float32), final=False)

        self.assertEqual(transcriber.model.options["beam_size"], 1)
        self.assertEqual(transcriber.model.options["best_of"], 1)
        self.assertFalse(transcriber.model.options["condition_on_previous_text"])
        self.assertTrue(transcriber.model.options["without_timestamps"])

    def test_unready_model_completes_job_with_an_error(self):
        transcriber = Transcriber.__new__(Transcriber)
        transcriber.cfg = None
        transcriber.model = None
        transcriber.error = None
        transcriber.busy = False
        transcriber._jobs = queue.Queue()
        thread = threading.Thread(target=transcriber._worker, daemon=True)
        thread.start()

        completed = threading.Event()
        results = []

        def callback(result):
            results.append(result)
            completed.set()

        transcriber.submit_final(np.zeros(1, dtype=np.float32), callback)

        self.assertTrue(completed.wait(2))
        self.assertIsInstance(results[0], Exception)
        self.assertIn("not ready", str(results[0]))

    def test_unload_releases_an_idle_model(self):
        transcriber = Transcriber.__new__(Transcriber)
        transcriber.model = mock.Mock()
        transcriber.compute = ("cpu", "int8")
        transcriber.error = RuntimeError("stale")
        transcriber.loading = False
        transcriber.busy = False
        transcriber._load_lock = threading.Lock()

        with (
            mock.patch("stt.transcriber.gc.collect") as collect,
            mock.patch("stt.transcriber._trim_native_heap") as trim,
        ):
            self.assertTrue(transcriber.unload())

        self.assertIsNone(transcriber.model)
        self.assertIsNone(transcriber.compute)
        self.assertIsNone(transcriber.error)
        collect.assert_called_once_with()
        trim.assert_called_once_with()


class DBusServiceTests(unittest.TestCase):
    def test_updates_are_signals_not_desktop_notifications(self):
        service = DBusService.__new__(DBusService)
        service._bus = mock.Mock()

        service.emit_update("speaking", "hello")

        service._bus.emit_signal.assert_called_once()
        service._bus.call_sync.assert_not_called()

    def test_model_loading_mode_signal_is_exposed(self):
        service = DBusService.__new__(DBusService)
        service._bus = mock.Mock()

        service.emit_model_loading_mode(MODEL_LOADING_ON_DEMAND)

        args = service._bus.emit_signal.call_args.args
        self.assertEqual(args[3], "ModelLoadingModeChanged")
        self.assertEqual(args[4].unpack(), (MODEL_LOADING_ON_DEMAND,))


class TyperTests(unittest.TestCase):
    def test_default_key_delay_is_fast(self):
        self.assertEqual(DEFAULTS["key_delay"], 2)
        self.assertEqual(Typer().key_delay, 2)

    def test_ydotool_arguments_do_not_invoke_a_shell(self):
        typer = Typer(key_delay=7)
        typer.engine = "ydotool"

        with (
            mock.patch("stt.typing.Path.exists", return_value=True),
            mock.patch("stt.typing.os.access", return_value=True),
            mock.patch("stt.typing.subprocess.run") as run,
        ):
            self.assertTrue(typer.type_text("  hello\nworld  "))

        command = run.call_args.args[0]
        self.assertEqual(
            command,
            ["ydotool", "type", "--key-delay", "7", "--", "hello world"],
        )
        self.assertNotIn("shell", run.call_args.kwargs)

    def test_insert_text_copies_once_and_pastes_with_ctrl_shift_v(self):
        typer = Typer()
        typer.engine = "ydotool"

        with (
            mock.patch("stt.typing.shutil.which", return_value="/usr/bin/wl-copy"),
            mock.patch("stt.typing.Path.exists", return_value=True),
            mock.patch("stt.typing.os.access", return_value=True),
            mock.patch("stt.typing.subprocess.run") as run,
        ):
            self.assertTrue(typer.insert_text("  complete\ntranscript  "))

        copy_call, paste_call, release_call = run.call_args_list
        self.assertEqual(
            copy_call.args[0],
            ["/usr/bin/wl-copy", "--type", "text/plain;charset=utf-8"],
        )
        self.assertEqual(copy_call.kwargs["input"], "complete transcript")
        self.assertEqual(
            paste_call.args[0],
            [
                "ydotool", "key", "--key-delay", "5",
                "29:1", "42:1", "47:1",
                "47:0", "42:0", "29:0",
            ],
        )
        self.assertEqual(
            release_call.args[0],
            [
                "ydotool", "key", "--key-delay", "5",
                "29:0", "47:0", "42:0", "110:0", "20:0",
            ],
        )
        self.assertFalse(release_call.kwargs["check"])


class ModelLoadingTests(unittest.TestCase):
    def test_default_keeps_the_model_loaded_for_existing_users(self):
        self.assertEqual(DEFAULTS["model_loading"], MODEL_LOADING_STARTUP)

    def test_first_shortcut_defers_recording_until_model_is_ready(self):
        app = STTApp.__new__(STTApp)
        app.active = False
        app._finishing = False
        app._pending_start = False
        app.transcriber = mock.Mock(ready=False, loading=False)
        app.audio = mock.Mock()
        app.dbus = mock.Mock()
        app._load_model = mock.Mock()

        app.start()

        self.assertTrue(app._pending_start)
        app._load_model.assert_called_once_with()
        app.audio.start.assert_not_called()
        state, message = app.dbus.emit_update.call_args.args
        self.assertEqual(state, "loading")
        self.assertIn("start automatically", message)

    def test_loaded_model_continues_a_pending_dictation(self):
        app = STTApp.__new__(STTApp)
        app._pending_start = True
        app.transcriber = mock.Mock(ready=True, compute=("cpu", "int8"))
        app.cfg = mock.Mock()
        app.cfg.model_path.return_value = "/model"
        app.start = mock.Mock()
        app._release_model_if_idle = mock.Mock()

        self.assertFalse(app._model_loaded())

        self.assertFalse(app._pending_start)
        app.start.assert_called_once_with()
        app._release_model_if_idle.assert_not_called()

    def test_on_demand_model_is_released_when_idle(self):
        app = STTApp.__new__(STTApp)
        app.active = False
        app._finishing = False
        app._pending_start = False
        app.cfg = mock.Mock()
        app.cfg.model_loading_mode.return_value = MODEL_LOADING_ON_DEMAND
        app.transcriber = mock.Mock()
        app.transcriber.unload.return_value = True

        self.assertTrue(app._release_model_if_idle())

        app.transcriber.unload.assert_called_once_with()


class AutoFinishTests(unittest.TestCase):
    @staticmethod
    def _app(has_speech, silence_seconds):
        app = STTApp.__new__(STTApp)
        app.active = True
        app._finishing = False
        app.cfg = mock.Mock()
        app.cfg.get.return_value = 3.0
        app.audio = mock.Mock(
            has_speech=has_speech,
            silence_seconds=silence_seconds,
        )
        app.stop = mock.Mock()
        app._emit_partial = mock.Mock()
        return app

    def test_silence_after_speech_automatically_finishes(self):
        app = self._app(has_speech=True, silence_seconds=3.1)

        self.assertTrue(app._tick_state())

        app.stop.assert_called_once_with()
        app._emit_partial.assert_not_called()

    def test_initial_silence_does_not_finish_before_speech(self):
        app = self._app(has_speech=False, silence_seconds=99.0)

        self.assertTrue(app._tick_state())

        app.stop.assert_not_called()
        app._emit_partial.assert_called_once_with()


class ExtensionContractTests(unittest.TestCase):
    def test_extension_uuid_is_consistent_across_runtime_and_installer(self):
        metadata = json.loads((ROOT / "extension" / "metadata.json").read_text())
        config = (ROOT / "stt" / "config.py").read_text()
        setup = (ROOT / "setup.sh").read_text()

        self.assertEqual(metadata["uuid"], "wayscribe-stt@gadgethd.github.io")
        self.assertIn('EXTENSION_UUID = "wayscribe-stt@gadgethd.github.io"', config)
        self.assertIn('UUID="wayscribe-stt@gadgethd.github.io"', setup)
        self.assertIn('settings.set_strv("enabled-extensions", enabled)', setup)
        self.assertIn('settings.set_strv("disabled-extensions", disabled)', setup)

    def test_public_metadata_is_review_ready(self):
        metadata = json.loads((ROOT / "extension" / "metadata.json").read_text())

        self.assertEqual(metadata["name"], "WayScribe-STT")
        self.assertEqual(metadata["shell-version"], ["50"])
        self.assertEqual(
            metadata["url"],
            "https://github.com/gadgethd/WayScribe-STT",
        )
        self.assertIn("clipboard", metadata["description"].lower())
        self.assertNotIn("session-modes", metadata)

    def test_keybinding_name_exists_in_the_schema(self):
        source = EXTENSION_JS.read_text()
        self.assertIn("const KEYBINDING = 'keybinding';", source)

        schema = ElementTree.parse(SCHEMA_XML)
        keys = {node.attrib["name"]: node.attrib["type"] for node in schema.findall(".//key")}
        self.assertEqual(keys["keybinding"], "as")
        key = schema.find(".//key[@name='keybinding']")
        self.assertEqual(key.find("default").text, "[]")

    def test_known_shell_crash_and_gnome_50_api_errors_are_absent(self):
        source = EXTENSION_JS.read_text()
        for invalid in (
            "addKeybinding('wayscribe-stt-hotkey'",
            "Clutter.TextEllipsizeMode",
            "event.button()",
            ".connectSignal(",
            ".load_stylesheet(",
        ):
            self.assertNotIn(invalid, source)
        self.assertIn("parameters.deepUnpack()", source)

    def test_overlay_has_all_runtime_states_and_native_visual_structure(self):
        source = EXTENSION_JS.read_text()
        stylesheet = (ROOT / "extension" / "stylesheet.css").read_text()

        for state in ("loading", "listening", "speaking", "transcribing", "typing", "error"):
            self.assertIn(f"{state}: {{", source)
            self.assertIn(f".stt-state-{state}", stylesheet)
        for component in ("stt-card", "stt-icon-shell", "stt-transcript", "stt-wave"):
            self.assertIn(component, source)
            self.assertIn(f".{component}", stylesheet)
        self.assertIn("clip_to_allocation: true", source)
        self.assertIn("layout_manager: new Clutter.BinLayout()", source)
        self.assertIn("translation_x: target", source)
        self.assertNotIn("new St.ScrollView", source)
        self.assertIn("Pango.EllipsizeMode.NONE", source)
        self.assertIn("get_preferred_width(-1)", source)
        self.assertNotIn("Pango.EllipsizeMode.END", source)

    def test_context_menu_exposes_on_demand_model_loading(self):
        source = EXTENSION_JS.read_text()

        self.assertIn("Load model only when needed", source)
        self.assertIn("GetModelLoadingMode", source)
        self.assertIn("SetModelLoadingMode", source)
        self.assertIn("ModelLoadingModeChanged", source)


class SettingsContractTests(unittest.TestCase):
    def test_auto_finish_timeout_is_exposed_in_settings(self):
        source = (ROOT / "stt" / "indicator.py").read_text()

        self.assertIn('self._label("Auto-finish")', source)
        self.assertIn('self.cfg.get("auto_stop_silence")', source)
        self.assertIn('"auto_stop_silence",', source)

    def test_model_loading_mode_is_exposed_in_settings(self):
        source = (ROOT / "stt" / "indicator.py").read_text()

        self.assertIn('self._label("Model loading")', source)
        self.assertIn("MODEL_LOADING_ON_DEMAND", source)
        self.assertIn("self.app.set_model_loading_mode", source)


class PublicationContractTests(unittest.TestCase):
    def test_whisper_weights_are_excluded_from_git(self):
        gitignore = (ROOT / ".gitignore").read_text().splitlines()

        self.assertIn("whisper/", gitignore)

    def test_model_downloader_is_pinned_and_verified(self):
        source = (ROOT / "scripts" / "download-model.sh").read_text()

        self.assertIn("536b0662742c02347bc0e980a01041f333bce120", source)
        self.assertIn(
            "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671",
            source,
        )
        self.assertIn("sha256sum --check --status", source)
        self.assertIn("$PROJECT_DIR/whisper", source)

    def test_license_and_model_documentation_exist(self):
        for relative in ("LICENSE", "MODEL.md", "THIRD_PARTY_NOTICES.md"):
            self.assertTrue((ROOT / relative).is_file(), relative)


if __name__ == "__main__":
    unittest.main()
