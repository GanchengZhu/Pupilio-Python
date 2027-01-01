# _*_ coding: utf-8 _*_
# Tests for the CalibrationUI state machine.
#
# Drawing goes to a recording test double rather than a real window, so the
# phase transitions can be driven deterministically without a display.

import time

import numpy as np
import pytest

from conftest import windows_only
from pupilio.misc import ET_ReturnCode
from pupilio.ui_backend import UIBackend

pytestmark = windows_only


class FakeUIBackend(UIBackend):
    """
    Records draw calls and replays a scripted sequence of user actions.

    The simulation DLL reports ET_CALI_CONTINUE forever, so calibration never
    ends on its own. `max_frames` bounds the draw loop and sets `capped`, letting
    tests assert whether the routine exited by itself or had to be cut off.
    """

    def __init__(self, actions=(), screen_size=(1920, 1080), max_frames=200):
        super().__init__(win=None)
        self.actions = list(actions)
        self.screen_size = screen_size
        self.max_frames = max_frames
        self.capped = False
        self.calls = []
        self.frames = 0

    def _record(self, name, *args):
        self.calls.append((name, args))

    def draw_circle(self, x, y, radius, color, line_width=0):
        self._record("draw_circle", x, y, radius, color, line_width)

    def draw_line(self, sx, sy, ex, ey, color, line_width):
        self._record("draw_line", sx, sy, ex, ey, color, line_width)

    def draw_image(self, img_path, rect):
        self._record("draw_image", img_path, rect)

    def draw_texture(self, img, rect):
        self._record("draw_texture", rect)

    def draw_rect(self, rect, color, line_width):
        self._record("draw_rect", rect, color, line_width)

    def draw_text(self, text, font_name, font_size, text_color, rect, align="center"):
        self._record("draw_text", text)

    def get_screen_size(self):
        return self.screen_size

    def set_mouse_visible(self, visible):
        self._record("set_mouse_visible", visible)

    def before_draw(self, bg_color):
        self.frames += 1
        self._record("before_draw", bg_color)

    def after_draw(self):
        self._record("after_draw")

    def check_action(self):
        if self.actions:
            return self.actions.pop(0)
        if self.frames >= self.max_frames:
            self.capped = True
            return "quit"
        return None

    def clear_events(self):
        self._record("clear_events")

    def texts(self):
        return [args[0] for name, args in self.calls if name == "draw_text"]

    def names(self):
        return [name for name, _ in self.calls]


@pytest.fixture
def make_ui(pupil_io, monkeypatch):
    import pupilio.cali_graphics as cali_graphics
    from pupilio.cali_graphics import CalibrationUI

    # Disable the wall-clock input grace period in deterministic fake-frame
    # tests so scripted actions execute immediately; the grace window itself
    # is tested separately in TestInputBuffering.
    monkeypatch.setattr(cali_graphics, "INPUT_GRACE_SECONDS", 0.0)

    created = []

    def factory(actions=(), max_frames=200):
        backend = FakeUIBackend(actions=actions, max_frames=max_frames)
        ui = CalibrationUI(pupil_io=pupil_io, ui_backend=backend)
        created.append(ui)
        return ui, backend

    return factory


class TestInitialisation:
    def test_starts_in_the_head_adjustment_phase(self, make_ui):
        ui, _ = make_ui()

        assert ui._phase_adjust_position is True
        assert ui._phase_calibration is False
        assert ui._phase_validation is False
        assert ui._exit is False

    def test_validation_uses_five_targets(self, make_ui):
        ui, _ = make_ui()

        assert len(ui._validation_points) == 5
        assert len(ui._calibration_drawing_list) == 5

    def test_central_target_is_validated_last(self, make_ui):
        # The peripheral targets are shuffled so participants cannot anticipate
        # them, but the centre is always appended last.
        ui, backend = make_ui()
        width, height = backend.screen_size

        assert ui._validation_points[-1] == [width // 2, height // 2]

    def test_validation_targets_are_within_the_screen(self, make_ui):
        ui, backend = make_ui()
        width, height = backend.screen_size

        for x, y in ui._validation_points:
            assert 0 <= x <= width
            assert 0 <= y <= height

    def test_sample_stores_start_empty(self, make_ui):
        ui, _ = make_ui()

        assert ui._validation_left_sample_store == [[] for _ in range(5)]
        assert ui._validation_right_sample_store == [[] for _ in range(5)]


class TestPhaseTransitions:
    def test_quit_during_head_adjustment_triggers_no_cali_fallback(self, make_ui, pupil_io):
        # Pressing quit/ESC while a real calibration mode is active exits the
        # head-adjustment phase, switches to NO_CALI (mode 0) via
        # set_calibration_mode(0), and finishes calibration with default params.
        ui, backend = make_ui(actions=["quit"], max_frames=20)
        original_mode = pupil_io.config.cali_mode
        try:
            ui.draw(validate=False)

            assert ui._exit is True
            assert ui._cali_mode == 0
            assert ui._phase_adjust_position is False
        finally:
            pupil_io.set_calibration_mode(original_mode)

    def test_quit_in_no_cali_mode_exits_immediately(self, make_ui, pupil_io):
        # When already in NO_CALI mode (0), pressing quit exits immediately
        # without attempting another fallback recursion.
        original_mode = pupil_io.config.cali_mode
        pupil_io.set_calibration_mode(0)
        try:
            ui, backend = make_ui(actions=["quit"], max_frames=10)
            ui.draw(validate=False)

            assert ui._exit is True
            assert backend.capped is False
            assert backend.frames == 1
        finally:
            pupil_io.set_calibration_mode(original_mode)

    def test_quit_at_validation_prompt_preserves_completed_calibration(self, make_ui, pupil_io):
        completed = set()
        n_points = len(pupil_io.calibration_points)
        original_mode = pupil_io.config.cali_mode

        def fake_cali(pid):
            if int(pupil_io.config.cali_mode) == 0:
                return ET_ReturnCode.ET_SUCCESS.value
            completed.add(pid)
            return (
                ET_ReturnCode.ET_SUCCESS.value
                if len(completed) == n_points
                else ET_ReturnCode.ET_CALI_NEXT_POINT.value
            )

        pupil_io.calibration = fake_cali
        ui, backend = make_ui(
            actions=["continue", "continue", None, "quit"],
            max_frames=20,
        )
        try:
            ui.draw(validate=True)

            assert ui._calibration_completed is True
            assert ui._exit is True
            assert ui._fallback_to_no_cali_mode is False
            assert pupil_io.config.cali_mode == original_mode
        finally:
            pupil_io.set_calibration_mode(original_mode)

    def test_continue_advances_from_adjustment_to_the_prompt(self, make_ui):
        ui, backend = make_ui(actions=["continue", "quit"])

        ui.draw(validate=False)

        assert ui._phase_adjust_position is False
        assert backend.texts()  # the calibration prompt was shown

    def test_reaches_the_calibration_phase_and_draws_targets(self, make_ui):
        # continue -> leave adjustment, continue -> begin calibration. The
        # simulation tracker never signals completion, so the frame cap ends it.
        ui, backend = make_ui(actions=["continue", "continue"])

        ui.draw(validate=False)

        assert ui._phase_calibration is True
        assert "draw_image" in backend.names()

    def test_every_frame_is_bracketed_by_before_and_after_draw(self, make_ui):
        ui, backend = make_ui(actions=["continue", "continue"], max_frames=20)

        ui.draw(validate=False)

        names = [name for name in backend.names() if name in ("before_draw", "after_draw")]
        assert names.count("before_draw") == names.count("after_draw")
        assert names[0] == "before_draw"
        assert names[-1] == "after_draw"

    def test_background_colour_is_forwarded_each_frame(self, make_ui):
        ui, backend = make_ui(actions=["quit"])

        ui.draw(validate=False, bg_color=(12, 34, 56))

        assert ("before_draw", ((12, 34, 56),)) in backend.calls

    def test_calibration_listener_is_notified(self, make_ui, pupil_io):
        from pupilio.callback import CalibrationListener

        class RecordingListener(CalibrationListener):
            def __init__(self):
                super().__init__()
                self.seen = []

            def on_calibration_target_onset(self, point_index):
                self.seen.append(point_index)

        listener = RecordingListener()
        original = pupil_io.config.calibration_listener
        pupil_io.config.calibration_listener = listener
        try:
            ui, _ = make_ui(actions=["continue", "continue"])
            ui.draw(validate=False)
        finally:
            pupil_io.config.calibration_listener = original

        assert listener.seen  # at least the first target was announced


class TestHandsFree:
    def test_hands_free_flag_survives_initialisation(self, make_ui):
        # Regression test: initialize_variables used to clear this flag after
        # draw_hands_free set it, so hands-free mode never actually engaged.
        ui, _ = make_ui(actions=["quit"])

        ui.draw_hands_free(validate=False)

        assert ui._hands_free is True

    def test_manual_draw_leaves_hands_free_off(self, make_ui):
        ui, _ = make_ui(actions=["quit"])

        ui.draw(validate=False)

        assert ui._hands_free is False

    def test_good_head_position_advances_once_the_countdown_expires(self, make_ui, pupil_io):
        # A well-positioned face plus an elapsed countdown (and finished audio
        # cue) is what lets a hands-free participant progress without touching
        # an input device.
        from pupilio.misc import CameraMode

        ui, _ = make_ui()
        ui._hands_free = True
        ui._hands_free_adjust_head_wait_time = 0
        ui._sound_pos = None
        optimal_y = 80.0 if pupil_io.camera_mode == CameraMode.CAMERA_MODE_SYNC_200 else (
            110.0 if pupil_io.config.sampling_rate == 200 else 130.0
        )
        pupil_io.face_position = lambda: (0, np.array([172.08, optimal_y, -500.0], dtype=np.float32))

        ui._draw_adjust_position()

        assert ui._phase_adjust_position is False
        assert ui._calibration_preparing is True

    def test_poor_head_position_does_not_advance(self, make_ui, pupil_io):
        ui, _ = make_ui()
        ui._hands_free = True
        ui._hands_free_adjust_head_wait_time = 0
        # Far too close to the tracker, outside the safe depth range.
        pupil_io.face_position = lambda: (0, np.array([172.08, 110.0, -100.0], dtype=np.float32))

        ui._draw_adjust_position()

        assert ui._phase_adjust_position is True

    def test_drifting_out_of_position_restarts_the_countdown(self, make_ui, pupil_io):
        ui, _ = make_ui()
        ui._hands_free = True
        ui._hands_free_start_timestamp = 12345.0
        pupil_io.face_position = lambda: (0, np.array([172.08, 110.0, -100.0], dtype=np.float32))

        ui._draw_adjust_position()

        assert ui._hands_free_start_timestamp == 0

    def test_nan_face_position_does_not_advance_and_resets_countdown(self, make_ui, pupil_io):
        ui, _ = make_ui()
        ui._hands_free = True
        ui._hands_free_start_timestamp = 12345.0
        pupil_io.face_position = lambda: (0, np.array([np.nan, np.nan, np.nan], dtype=np.float32))

        ui._draw_adjust_position()

        assert ui._phase_adjust_position is True
        assert ui._hands_free_start_timestamp == 0


class TestRendering:
    def test_head_adjustment_draws_the_boundary_and_target_zone(self, make_ui):
        # Frame 1 (None) renders the head-adjustment screen; frame 2 quits.
        ui, backend = make_ui(actions=[None, "quit"])

        ui.draw(validate=False)

        assert "draw_rect" in backend.names()
        assert "draw_circle" in backend.names()

    def test_head_adjustment_handles_nan_face_position(self, make_ui, pupil_io):
        pupil_io.face_position = lambda: (0, np.array([np.nan, np.nan, np.nan], dtype=np.float32))
        ui, backend = make_ui(actions=[None, "quit"])

        ui.draw(validate=False)

        assert "draw_rect" in backend.names()
        assert "draw_circle" in backend.names()
        assert "draw_image" not in backend.names()
        assert pupil_io.config.instruction_head_center in backend.texts()

    def test_face_preview_is_drawn_when_enabled(self, make_ui, pupil_io):
        # The preview *pipeline* is what this test cares about, not whether the
        # dummy DLL happens to implement pupil_io_get_previewer. core.get_preview_images
        # now returns None when the native call fails, which would suppress the
        # texture draw; stub it so the test exercises the rendering path directly.
        fake_left = np.zeros((1, 1, 3), dtype=np.uint8)
        fake_right = np.zeros((1, 1, 3), dtype=np.uint8)
        pupil_io.get_preview_images = lambda: (fake_left, fake_right)
        pupil_io.config.face_previewing = 1
        ui, backend = make_ui(actions=[None, "quit"])

        ui.draw(validate=False)

        assert "draw_texture" in backend.names()

    def test_face_preview_is_skipped_when_disabled(self, make_ui, pupil_io):
        original = pupil_io.config.face_previewing
        pupil_io.config.face_previewing = 0
        try:
            ui, backend = make_ui(actions=["quit"])
            ui.draw(validate=False)
        finally:
            pupil_io.config.face_previewing = original

        assert "draw_texture" not in backend.names()

    def test_preview_failure_does_not_abort_the_frame(self, make_ui, pupil_io):
        # If the native call fails, get_preview_images returns None. The UI must
        # skip the texture draw for that frame and keep going — a transient
        # preview failure should not abort calibration.
        pupil_io.get_preview_images = lambda: None
        pupil_io.config.face_previewing = 1
        ui, backend = make_ui(actions=["quit"])

        ui.draw(validate=False)

        assert "draw_texture" not in backend.names()
        # The frame still ran end to end.
        assert "before_draw" in backend.names()
        assert "after_draw" in backend.names()


class TestSoundHelpers:
    def test_sound_failures_do_not_propagate(self, make_ui):
        # Audio is a cue, not a requirement; a broken mixer must not abort a run.
        ui, _ = make_ui()

        class BrokenSound:
            def play(self):
                raise RuntimeError("no audio device")

            def stop(self):
                raise RuntimeError("no audio device")

        ui.play_sound(BrokenSound())
        ui.stop_sound(BrokenSound())


class TestInputBuffering:
    """
    Buffered input must be dropped before any screen that waits for a response,
    otherwise a key pressed during the previous phase dismisses it instantly.
    """

    def test_input_is_cleared_before_the_first_screen(self, make_ui):
        ui, backend = make_ui(actions=["quit"])

        ui.draw(validate=False)

        assert "clear_events" in backend.names()

    def test_input_is_cleared_when_leaving_head_adjustment(self, make_ui):
        ui, backend = make_ui(actions=["continue", "quit"])

        ui.draw(validate=False)

        # Fires once at startup, once per frame for the first few frames after
        # entry, and once again when the calibration prompt appears — so the
        # exact count is implementation-defined but must be at least two.
        assert backend.names().count("clear_events") >= 2

    def test_input_grace_window_discards_immediate_continue(self, pupil_io, monkeypatch):
        import pupilio.cali_graphics as cali_graphics
        from pupilio.cali_graphics import CalibrationUI

        # With a non-zero grace window, an immediate 'continue' on frame 1 is
        # discarded so a held key cannot skip past the initial screen.
        monkeypatch.setattr(cali_graphics, "INPUT_GRACE_SECONDS", 5.0)
        backend = FakeUIBackend(actions=["continue", "quit"], max_frames=10)
        ui = CalibrationUI(pupil_io=pupil_io, ui_backend=backend)
        original_mode = pupil_io.config.cali_mode
        try:
            ui.draw(validate=False)
            # The calibration prompt was never drawn because 'continue' was
            # swallowed during the grace window and 'quit' triggered fallback.
            assert pupil_io.config.instruction_enter_calibration not in backend.texts()
        finally:
            pupil_io.set_calibration_mode(original_mode)


class TestCalibrationFailure:
    """
    A rejected calibration (typically failed kappa verification) should let the
    participant retry or accept it, rather than silently continuing.
    """

    @pytest.fixture
    def failing_ui(self, make_ui, pupil_io):
        ui, backend = make_ui(actions=["continue", "continue"], max_frames=10)
        pupil_io.calibration = lambda point_id: ET_ReturnCode.ET_FAILED.value
        return ui, backend

    def test_failure_shows_the_retry_prompt(self, failing_ui, pupil_io):
        pupil_io.config.enable_kappa_verification = 1
        ui, backend = failing_ui
        entered_failed_phase = False
        orig_after_draw = backend.after_draw

        def _track_after_draw():
            nonlocal entered_failed_phase
            if ui._phase_calibration_failed:
                entered_failed_phase = True
            orig_after_draw()

        backend.after_draw = _track_after_draw

        ui.draw(validate=False)

        assert entered_failed_phase is True
        assert any(
            pupil_io.config.instruction_calibration_failed in text for text in backend.texts()
        )

    def test_prompt_offers_both_retry_and_continue(self, failing_ui, pupil_io):
        pupil_io.config.enable_kappa_verification = 1
        ui, backend = failing_ui

        ui.draw(validate=False)

        shown = "\n".join(backend.texts())
        assert pupil_io.config.instruction_recalibration in shown
        assert pupil_io.config.instruction_calibration_over in shown

    def test_input_is_cleared_before_the_prompt(self, failing_ui, pupil_io):
        pupil_io.config.enable_kappa_verification = 1
        ui, backend = failing_ui

        ui.draw(validate=False)

        assert "clear_events" in backend.names()

    def test_continue_accepts_the_failed_calibration(self, make_ui, pupil_io):
        pupil_io.config.enable_kappa_verification = 1
        pupil_io.calibration = lambda point_id: ET_ReturnCode.ET_FAILED.value
        ui, backend = make_ui(actions=["continue", "continue", "continue"], max_frames=10)

        ui.draw(validate=False)

        assert ui._exit is True
        assert ui._phase_calibration_failed is False

    def test_no_prompt_when_kappa_verification_is_disabled(self, make_ui, pupil_io):
        # The prompt reports a kappa failure, so it is meaningless when kappa
        # verification was switched off in the first place.
        pupil_io.config.enable_kappa_verification = 0
        pupil_io.calibration = lambda point_id: ET_ReturnCode.ET_FAILED.value
        ui, backend = make_ui(actions=["continue", "continue"], max_frames=10)

        ui.draw(validate=False)

        assert ui._phase_calibration_failed is False
        assert ui._exit is True

    def test_no_prompt_in_hands_free_mode(self, make_ui, pupil_io):
        # Nobody can answer a prompt in hands-free mode, so it must not block.
        pupil_io.config.enable_kappa_verification = 1
        pupil_io.calibration = lambda point_id: ET_ReturnCode.ET_FAILED.value
        ui, backend = make_ui(max_frames=10)

        ui.draw_hands_free(validate=False)

        assert ui._phase_calibration_failed is False


class TestValidationScoring:
    def test_targets_with_too_few_samples_are_repeated(self, make_ui):
        ui, _ = make_ui()
        ui._calibration_drawing_list = []

        ui._repeat_calibration_point()

        # Nothing was collected, so every target needs another attempt.
        assert len(ui._calibration_drawing_list) == 5

    def test_accurate_targets_are_not_repeated(self, make_ui):
        ui, _ = make_ui()
        ui._calibration_drawing_list = []

        for index, point in enumerate(ui._validation_points):
            samples = [[float(point[0]), float(point[1])] for _ in range(10)]
            distances = [60.0] * 10
            ui._validation_left_sample_store[index] = list(samples)
            ui._validation_right_sample_store[index] = list(samples)
            ui._validation_left_eye_distance_store[index] = list(distances)
            ui._validation_right_eye_distance_store[index] = list(distances)

        ui._repeat_calibration_point()

        assert ui._calibration_drawing_list == []
        assert ui._n_validation == 2

    def test_repeated_targets_have_their_samples_cleared(self, make_ui):
        ui, _ = make_ui()
        ui._calibration_drawing_list = []
        # Plenty of samples, but far from the target, so accuracy fails.
        ui._validation_left_sample_store[0] = [[0.0, 0.0]] * 10
        ui._validation_left_eye_distance_store[0] = [60.0] * 10

        ui._repeat_calibration_point()

        assert 0 in ui._calibration_drawing_list
        assert ui._validation_left_sample_store[0] == []


class TestManualCalibration:
    def test_manual_mode_samples_from_target_onset_and_waits_for_confirm(self, make_ui, pupil_io):
        called_while_manual = []

        def fake_cali(pid):
            if int(pupil_io.config.cali_mode) == 0:
                return ET_ReturnCode.ET_SUCCESS.value
            called_while_manual.append(pid)
            return ET_ReturnCode.ET_CALI_CONTINUE.value

        pupil_io.calibration = fake_cali

        # Enter prompt -> enter calibration -> idle for several frames -> quit (triggers no-cali fallback)
        ui, backend = make_ui(actions=["continue", "continue", None, None, None, "quit"], max_frames=20)
        original_mode = pupil_io.config.cali_mode
        snapshots = []
        original_after = backend.after_draw

        def _after():
            if ui._manual and ui._phase_calibration:
                snapshots.append(
                    (
                        ui._calibration_point_index,
                        ui._manual_collecting,
                        ui._manual_target_ready,
                        len(called_while_manual),
                    )
                )
            original_after()

        backend.after_draw = _after
        try:
            ui.draw(validate=False, manual=True)
            # Sampling begins as soon as the target appears, before any
            # confirmation, and the target is held while waiting for the operator.
            assert called_while_manual
            assert set(called_while_manual) == {0}
            assert snapshots[0] == (0, True, False, 1)
            assert all(idx == 0 for idx, _, _, _ in snapshots)
            assert all(ready is False for _, _, ready, _ in snapshots)
            assert snapshots[-1][3] >= 3
            assert "draw_image" in backend.names()
        finally:
            pupil_io.set_calibration_mode(original_mode)

    def test_manual_mode_completes_points_with_continue_per_point(self, make_ui, pupil_io):
        counts = {}
        completed = set()
        n_pts = len(pupil_io.calibration_points)

        def fake_cali(pid):
            if pid in completed:
                return ET_ReturnCode.ET_SUCCESS.value if len(completed) == n_pts else ET_ReturnCode.ET_CALI_NEXT_POINT.value
            counts[pid] = counts.get(pid, 0) + 1
            if counts[pid] < 2:
                return ET_ReturnCode.ET_CALI_CONTINUE.value
            completed.add(pid)
            return ET_ReturnCode.ET_SUCCESS.value if len(completed) == n_pts else ET_ReturnCode.ET_CALI_NEXT_POINT.value

        pupil_io.calibration = fake_cali
        # Frame 1: continue (head -> prompt)
        # Frame 2: continue (prompt -> cali pt 0, sample 1 -> CONTINUE)
        # Frame 3: continue (confirm latched; sample 2 -> NEXT_POINT -> pt 1)
        # Frame 4: None (pt 1 starts sampling -> sample 1 CONTINUE)
        # Frame 5: None (sample 2 -> SUCCESS, waits for confirm)
        # Frame 6: continue (confirm final target -> exit)
        ui, backend = make_ui(
            actions=["continue", "continue", "continue", None, None, "continue", None],
            max_frames=20,
        )
        ui.draw(validate=False, manual=True)

        assert ui._exit is True
        assert backend.capped is False
        assert completed == set(range(n_pts))

    def test_manual_confirmation_advances_only_after_native_completion(self, make_ui, pupil_io):
        completed = set()
        sampled = []
        n_pts = len(pupil_io.calibration_points)
        orig_mode = pupil_io.config.cali_mode

        def fake_cali(pid):
            if int(pupil_io.config.cali_mode) == 0:
                return ET_ReturnCode.ET_SUCCESS.value
            sampled.append(pid)
            if pid in completed:
                return ET_ReturnCode.ET_SUCCESS.value if len(completed) == n_pts else ET_ReturnCode.ET_CALI_NEXT_POINT.value
            completed.add(pid)
            return ET_ReturnCode.ET_SUCCESS.value if len(completed) == n_pts else ET_ReturnCode.ET_CALI_NEXT_POINT.value

        pupil_io.calibration = fake_cali
        ui, backend = make_ui(actions=["continue", "continue", None, "continue", "quit"], max_frames=20)
        snapshots = []
        original_after = backend.after_draw

        def _after():
            if ui._manual and ui._phase_calibration:
                snapshots.append((ui._calibration_point_index, ui._manual_target_ready))
            original_after()

        backend.after_draw = _after
        try:
            ui.draw(validate=False, manual=True)
            # Target 0 completes on its first sample but stays on screen until the
            # operator confirms; only then does target 1 appear and start sampling.
            assert snapshots[0] == (0, True)
            assert snapshots[1] == (0, True)
            assert snapshots[2][0] == 1
            assert sampled == [0, 1]
        finally:
            pupil_io.set_calibration_mode(orig_mode)

    def test_manual_early_confirm_advances_when_sampling_completes(self, make_ui, pupil_io):
        calls = {}
        orig_mode = pupil_io.config.cali_mode

        def fake_cali(pid):
            if int(pupil_io.config.cali_mode) == 0:
                return ET_ReturnCode.ET_SUCCESS.value
            calls[pid] = calls.get(pid, 0) + 1
            if pid == 0 and calls[pid] >= 2:
                return ET_ReturnCode.ET_CALI_NEXT_POINT.value
            return ET_ReturnCode.ET_CALI_CONTINUE.value

        pupil_io.calibration = fake_cali
        ui, backend = make_ui(actions=["continue", "continue", "continue", None, "quit"], max_frames=20)
        indices = []
        original_after = backend.after_draw

        def _after():
            if ui._manual and ui._phase_calibration:
                indices.append(ui._calibration_point_index)
            original_after()

        backend.after_draw = _after
        try:
            ui.draw(validate=False, manual=True)
            # The confirm on frame 3 arrives while point 0 still needs one more
            # sample. It is remembered and released when point 0 completes on
            # that same frame, so target 1 starts without another keypress.
            assert indices[0] == 0
            assert indices[1] == 1
            assert calls.get(0) == 2
            assert calls.get(1, 0) >= 1
        finally:
            pupil_io.set_calibration_mode(orig_mode)

    def test_manual_confirm_is_not_dropped_inside_transition_grace(self, make_ui, pupil_io):
        completed = set()
        n_pts = len(pupil_io.calibration_points)
        orig_mode = pupil_io.config.cali_mode

        def fake_cali(pid):
            if int(pupil_io.config.cali_mode) == 0:
                return ET_ReturnCode.ET_SUCCESS.value
            if pid in completed:
                return ET_ReturnCode.ET_SUCCESS.value if len(completed) == n_pts else ET_ReturnCode.ET_CALI_NEXT_POINT.value
            completed.add(pid)
            return ET_ReturnCode.ET_SUCCESS.value if len(completed) == n_pts else ET_ReturnCode.ET_CALI_NEXT_POINT.value

        pupil_io.calibration = fake_cali
        ui, backend = make_ui(actions=["continue", "continue", "continue", None, "quit"], max_frames=20)
        original_check_action = backend.check_action
        original_after = backend.after_draw
        indices = []

        def _check_action():
            # Simulate a transition grace window at the moment target 0 is ready.
            if ui._manual and ui._phase_calibration and ui._manual_target_ready:
                ui._input_grace_until = time.time() + 5.0
            return original_check_action()

        def _after():
            if ui._manual and ui._phase_calibration:
                indices.append(ui._calibration_point_index)
            original_after()

        backend.check_action = _check_action
        backend.after_draw = _after
        try:
            ui.draw(validate=False, manual=True)
            # Frame 2: target 0 is ready. Frame 3 confirms inside the artificial
            # grace window; manual confirmation must not be discarded, so target 1
            # follows instead of leaving the session stuck on target 0.
            assert indices[0] == 0
            assert indices[1] == 1
        finally:
            pupil_io.set_calibration_mode(orig_mode)

    def test_manual_confirm_pending_draws_gradient_glow(self, make_ui, pupil_io):
        from pupilio.cali_graphics import COLOR_GREEN

        orig_cali = pupil_io.calibration
        orig_mode = pupil_io.config.cali_mode
        pupil_io.calibration = lambda pid: (
            ET_ReturnCode.ET_SUCCESS.value
            if int(pupil_io.config.cali_mode) == 0
            else ET_ReturnCode.ET_CALI_CONTINUE.value
        )
        try:
            ui, backend = make_ui(
                actions=["continue", "continue", "continue", None, "quit"],
                max_frames=20,
            )
            ui.draw(validate=False, manual=True)
            circles = [args for name, args in backend.calls if name == "draw_circle"]
            glow = [
                circle
                for circle in circles
                if len(circle[3]) == 4 and circle[3][:3] == COLOR_GREEN and circle[4] == 0
            ]
            assert glow
            assert 51 <= max(circle[2] for circle in glow) <= 66
            assert len({circle[3][3] for circle in glow}) >= 2
        finally:
            pupil_io.calibration = orig_cali
            pupil_io.set_calibration_mode(orig_mode)

    def test_manual_confirm_glow_scales_with_target_size(self, make_ui, pupil_io):
        from pupilio.cali_graphics import COLOR_GREEN

        ui, backend = make_ui()
        ui._manual = True
        ui._manual_confirm_pending = True

        ui._render_calibration_target(0.0)

        circles = [args for name, args in backend.calls if name == "draw_circle"]
        glow = [
            circle
            for circle in circles
            if len(circle[3]) == 4 and circle[3][:3] == COLOR_GREEN and circle[4] == 0
        ]
        assert min(circle[2] for circle in glow) == 15
        assert max(circle[2] for circle in glow) == 51

    def test_manual_confirm_pending_has_glow_without_bubbles(self, make_ui, pupil_io):
        from pupilio.cali_graphics import COLOR_GREEN

        ui, backend = make_ui()
        ui._manual = True
        ui._manual_confirm_pending = True

        ui._render_calibration_target(0.0)

        circles = [args for name, args in backend.calls if name == "draw_circle"]
        glow = [
            circle
            for circle in circles
            if len(circle[3]) == 4 and circle[3][:3] == COLOR_GREEN and circle[4] == 0
        ]
        assert glow
        assert not any(circle[4] == 2 for circle in circles)

    def test_manual_backspace_withdraws_early_confirm(self, make_ui, pupil_io):
        calls = []
        orig_mode = pupil_io.config.cali_mode

        def fake_cali(pid):
            if int(pupil_io.config.cali_mode) == 0:
                return ET_ReturnCode.ET_SUCCESS.value
            calls.append(pid)
            return ET_ReturnCode.ET_CALI_CONTINUE.value

        pupil_io.calibration = fake_cali
        ui, backend = make_ui(
            actions=["continue", "continue", "continue", "previous", None, "quit"],
            max_frames=20,
        )
        pending = []
        original_after = backend.after_draw

        def _after():
            if ui._manual and ui._phase_calibration:
                pending.append(ui._manual_confirm_pending)
            original_after()

        backend.after_draw = _after
        try:
            ui.draw(validate=False, manual=True)
            # False at target onset, True after the early confirm, False once
            # Backspace withdraws it; sampling keeps running on the same target.
            assert pending[:3] == [False, True, False]
            assert set(calls) == {0}
        finally:
            pupil_io.set_calibration_mode(orig_mode)

    def test_manual_backspace_steps_back_to_previous_target(self, make_ui, pupil_io):
        completed = set()
        n_pts = len(pupil_io.calibration_points)
        orig_mode = pupil_io.config.cali_mode

        def fake_cali(pid):
            if int(pupil_io.config.cali_mode) == 0:
                return ET_ReturnCode.ET_SUCCESS.value
            if pid in completed:
                return ET_ReturnCode.ET_SUCCESS.value if len(completed) == n_pts else ET_ReturnCode.ET_CALI_NEXT_POINT.value
            completed.add(pid)
            return ET_ReturnCode.ET_SUCCESS.value if len(completed) == n_pts else ET_ReturnCode.ET_CALI_NEXT_POINT.value

        pupil_io.calibration = fake_cali
        ui, backend = make_ui(
            actions=["continue", "continue", None, "continue", None, "previous", "quit"],
            max_frames=20,
        )
        states = []
        original_after = backend.after_draw

        def _after():
            if ui._manual and ui._phase_calibration:
                states.append((ui._calibration_point_index, ui._manual_target_ready))
            original_after()

        backend.after_draw = _after
        try:
            ui.draw(validate=False, manual=True)
            # target 0 ready -> confirm -> target 1 -> Backspace returns to
            # target 0, which the native tracker already considers complete.
            assert [state[0] for state in states[:5]] == [0, 0, 1, 1, 0]
            assert states[-1] == (0, True)
        finally:
            pupil_io.set_calibration_mode(orig_mode)

    @pytest.mark.parametrize(
        "cfg_flag, call_arg, expected",
        [
            (False, None, False),
            (True, None, True),
            (False, True, True),
            (True, False, False),
            (False, 1, True),
            (True, 0, False),
        ],
    )
    def test_manual_parameter_overrides_config_without_mutating_it(
        self, make_ui, pupil_io, cfg_flag, call_arg, expected
    ):
        orig_flag = pupil_io.config.manual_calibration
        orig_mode = pupil_io.config.cali_mode
        pupil_io.config.manual_calibration = cfg_flag
        try:
            ui, _ = make_ui(actions=["quit"], max_frames=10)
            # Check resolved mode right after draw starts (before fallback resets _manual)
            observed = []
            orig_check = ui.ui.check_action

            def _spy_check():
                if not observed:
                    observed.append(ui._manual)
                return orig_check()

            ui.ui.check_action = _spy_check
            ui.draw(validate=False, manual=call_arg)

            assert observed == [expected]
            assert pupil_io.config.manual_calibration is cfg_flag
        finally:
            pupil_io.config.manual_calibration = orig_flag
            pupil_io.set_calibration_mode(orig_mode)

    def test_hands_free_and_manual_conflict_raises_value_error(self, make_ui, pupil_io):
        orig_flag = pupil_io.config.manual_calibration
        try:
            ui, _ = make_ui(actions=["quit"])
            with pytest.raises(ValueError, match="hands_free"):
                ui.draw(validate=False, hands_free=True, manual=True)

            pupil_io.config.manual_calibration = True
            with pytest.raises(ValueError, match="hands_free"):
                ui.draw(validate=False, hands_free=True)
            with pytest.raises(ValueError, match="hands_free"):
                ui.draw_hands_free(validate=False)

            # Explicit manual=False overrides config.manual_calibration=True and succeeds
            ui2, _ = make_ui(actions=["quit"])
            orig_mode = pupil_io.config.cali_mode
            try:
                ui2.draw(validate=False, hands_free=True, manual=False)
                assert pupil_io.config.manual_calibration is True
            finally:
                pupil_io.set_calibration_mode(orig_mode)
        finally:
            pupil_io.config.manual_calibration = orig_flag

    def test_invalid_manual_argument_raises_type_error(self, make_ui):
        ui, _ = make_ui(actions=["quit"])
        with pytest.raises(TypeError, match="manual"):
            ui.draw(validate=False, manual="yes")


class TestDistanceBarAndSafeRange:
    def test_smiling_face_restores_original_safe_z_and_bar_keeps_50_to_70_cm(self):
        import pupilio.cali_graphics as cg

        # Original v1.5.2 smiling-face logic must remain untouched
        assert cg.K_Z_RADIUS == 1.0
        assert cg.Z_SAFE_MAX == -400.0
        assert cg.Z_SAFE_MIN == -600.0
        assert cg.Z_OPTIMAL_BASE == -500.0
        # Distance bar independently highlights the 50-70 cm range
        assert cg.DIST_OPTIMAL_MIN_CM == 50.0
        assert cg.DIST_OPTIMAL_MAX_CM == 70.0

    @pytest.mark.parametrize(
        "z_mm, expected_label",
        [
            (-600.0, "60 cm  (50-70 cm)"),
            (-500.0, "50 cm  (50-70 cm)"),
            (-700.0, "70 cm  (50-70 cm)"),
            (-450.0, "45 cm  (50-70 cm)"),
            (-780.0, "78 cm  (50-70 cm)"),
        ],
    )
    def test_lightweight_distance_bar_renders_compact_label_with_minimal_draws(
        self, make_ui, pupil_io, z_mm, expected_label
    ):
        pupil_io.face_position = lambda: (0, np.array([172.08, 80.0, z_mm], dtype=np.float32))
        ui, backend = make_ui()
        ui._hands_free = False
        ui._draw_distance_bar(z_mm, has_face=True)

        texts = backend.texts()
        assert expected_label in texts
        # Lightweight rendering: only 3 flat rects + 1 text, zero rounded rects or circles
        assert backend.names().count("draw_rect") == 3
        assert backend.names().count("draw_text") == 1
        assert "draw_rounded_rect" not in backend.names()
        assert "draw_circle" not in backend.names()

    def test_distance_bar_shows_placeholder_when_face_missing_and_resets_smoothing(
        self, make_ui, pupil_io
    ):
        ui, backend = make_ui()
        ui._hands_free = False
        ui._smoothed_distance_cm = 60.0
        pupil_io.face_position = lambda: (0, np.array([np.nan, np.nan, np.nan], dtype=np.float32))

        ui._draw_adjust_position()

        texts = backend.texts()
        assert "-- cm  (50-70 cm)" in texts
        assert ui._smoothed_distance_cm is None

    def test_hands_free_uses_original_smiling_face_safe_z_range(self, make_ui, pupil_io):
        from pupilio.misc import CameraMode

        optimal_y = 80.0 if pupil_io.camera_mode == CameraMode.CAMERA_MODE_SYNC_200 else (
            110.0 if pupil_io.config.sampling_rate == 200 else 130.0
        )
        for bad_z in (-350.0, -650.0):
            ui, _ = make_ui()
            ui._hands_free = True
            ui._hands_free_adjust_head_wait_time = 0
            ui._sound_pos = None
            pupil_io.face_position = lambda z=bad_z: (
                0,
                np.array([172.08, optimal_y, z], dtype=np.float32),
            )
            ui._draw_adjust_position()
            assert ui._phase_adjust_position is True


class TestManualValidation:
    def test_manual_validation_samples_from_target_onset(self, make_ui, pupil_io):
        orig_est = pupil_io.estimate_gaze
        est_calls = []

        def _spy_est():
            est_calls.append(1)
            l = np.zeros(14, dtype=np.float32)
            l[0], l[1], l[5], l[13] = 960.0, 540.0, -600.0, 1.0
            r = l.copy()
            b = np.zeros(10, dtype=np.float32)
            return ET_ReturnCode.ET_SUCCESS.value, l, r, b, 0, 0

        pupil_io.estimate_gaze = _spy_est
        try:
            ui, _ = make_ui()
            ui._manual = True
            ui._phase_validation = True
            ui._calibration_drawing_list = [0, 1]

            # Manual validation samples as soon as the target appears; the
            # keypress only confirms the target.
            ui._draw_validation_point()
            ui._draw_validation_point()
            assert len(est_calls) == 2
            assert ui._calibration_drawing_list == [0, 1]
            assert len(ui._validation_left_sample_store[1]) == 2
            assert len(ui._validation_right_sample_store[1]) == 2
        finally:
            pupil_io.estimate_gaze = orig_est

    def test_manual_validation_confirm_advances_immediately(self, make_ui, pupil_io):
        orig_est = pupil_io.estimate_gaze

        def _fake_est():
            l = np.zeros(14, dtype=np.float32)
            l[0], l[1], l[5], l[13] = 960.0, 540.0, -600.0, 1.0
            r = l.copy()
            b = np.zeros(10, dtype=np.float32)
            return ET_ReturnCode.ET_SUCCESS.value, l, r, b, 0, 0

        pupil_io.estimate_gaze = _fake_est
        try:
            ui, backend = make_ui(actions=[None, None, "continue"], max_frames=3)
            orig_init = ui.initialize_variables
            orig_after = backend.after_draw
            snapshots = []

            def _setup_val_state():
                orig_init()
                ui._phase_adjust_position = False
                ui._phase_validation = True
                ui._calibration_drawing_list = [0, 1]

            def _record_after():
                snapshots.append(
                    (
                        list(ui._calibration_drawing_list),
                        list(ui._validation_history),
                        ui._manual_val_collecting,
                    )
                )
                orig_after()

            ui.initialize_variables = _setup_val_state
            backend.after_draw = _record_after

            ui.draw(validate=False, manual=True)

            # The confirm on frame 3 completes the current target immediately;
            # target 0 starts sampling in the same frame, with no 1.5 s wait.
            assert snapshots[0] == ([0, 1], [], True)
            assert snapshots[1] == ([0, 1], [], True)
            assert snapshots[2] == ([0], [1], True)
        finally:
            pupil_io.estimate_gaze = orig_est

    def test_manual_validation_confirm_is_not_dropped_inside_transition_grace(
        self, make_ui, pupil_io
    ):
        orig_est = pupil_io.estimate_gaze
        pupil_io.estimate_gaze = lambda: (
            ET_ReturnCode.ET_SUCCESS.value,
            np.zeros(14, dtype=np.float32),
            np.zeros(14, dtype=np.float32),
            np.zeros(10, dtype=np.float32),
            0,
            0,
        )
        try:
            ui, backend = make_ui(actions=[None, "continue"], max_frames=2)
            orig_init = ui.initialize_variables
            orig_check = backend.check_action
            orig_after = backend.after_draw
            snapshots = []

            def _setup_val_state():
                orig_init()
                ui._phase_adjust_position = False
                ui._phase_validation = True
                ui._calibration_drawing_list = [0, 1]

            def _check():
                # Simulate a transition grace window at the moment validation is active.
                if ui._manual and ui._phase_validation and not ui._drawing_validation_result:
                    ui._input_grace_until = time.time() + 5.0
                return orig_check()

            def _record_after():
                if ui._manual and ui._phase_validation:
                    snapshots.append(
                        (list(ui._calibration_drawing_list), list(ui._validation_history))
                    )
                orig_after()

            ui.initialize_variables = _setup_val_state
            backend.check_action = _check
            backend.after_draw = _record_after

            ui.draw(validate=False, manual=True)

            # The confirm on frame 2 lands inside the artificial grace window but
            # must still complete target 1 immediately.
            assert snapshots[0] == ([0, 1], [])
            assert snapshots[1] == ([0], [1])
        finally:
            pupil_io.estimate_gaze = orig_est

    def test_manual_validation_backspace_restores_previous_point_from_history(self, make_ui, pupil_io):
        orig_est = pupil_io.estimate_gaze
        pupil_io.estimate_gaze = lambda: (
            ET_ReturnCode.ET_SUCCESS.value,
            np.zeros(14, dtype=np.float32),
            np.zeros(14, dtype=np.float32),
            np.zeros(10, dtype=np.float32),
            0,
            0,
        )
        try:
            # Capture state right after 'previous' is processed (before 'quit' triggers NO_CALI fallback)
            ui, backend = make_ui(actions=["previous", "quit"], max_frames=10)
            orig_init = ui.initialize_variables
            orig_after = backend.after_draw
            snapshots = []

            def _setup_val_state():
                orig_init()
                ui._phase_adjust_position = False
                ui._phase_validation = True
                ui._calibration_drawing_list = [0]
                ui._validation_history = [1]
                ui._validation_left_sample_store[1] = [[100.0, 200.0]]
                ui._validation_left_eye_distance_store[1] = [60.0]

            def _record_after():
                if not snapshots:
                    snapshots.append((
                        list(ui._calibration_drawing_list),
                        list(ui._validation_history),
                        list(ui._validation_left_sample_store[1]),
                    ))
                orig_after()

            ui.initialize_variables = _setup_val_state
            backend.after_draw = _record_after
            ui.draw(validate=True, manual=True)

            # Target 1 was restored to the top of drawing_list and its stale samples cleared
            assert snapshots[0] == ([0, 1], [], [])
        finally:
            pupil_io.estimate_gaze = orig_est

    def test_manual_mode_shows_dedicated_manual_instructions(self, make_ui, pupil_io):
        orig_lang = pupil_io.config._lang
        pupil_io.config.instruction_language("zh-CN")
        try:
            ui, backend = make_ui(actions=["continue", None, "quit"], max_frames=10)
            ui.draw(validate=False, manual=True)
            joined = "\n".join(backend.texts())
            assert "注视后" in joined
            assert "手动校准" in joined
        finally:
            pupil_io.config.instruction_language(orig_lang)


class TestValidationGazeCursor:
    @staticmethod
    def _estimate_with(left_xy, right_xy):
        def _estimate():
            left = np.zeros(14, dtype=np.float32)
            right = np.zeros(14, dtype=np.float32)
            left[0], left[1], left[5], left[13] = left_xy[0], left_xy[1], -600.0, 1.0
            right[0], right[1], right[5], right[13] = right_xy[0], right_xy[1], -600.0, 1.0
            return (
                ET_ReturnCode.ET_SUCCESS.value,
                left,
                right,
                np.zeros(10, dtype=np.float32),
                0,
                0,
            )

        return _estimate

    def test_validation_gaze_cursor_can_be_disabled(self, make_ui, pupil_io):
        pupil_io.config.show_validation_gaze_cursor = 0
        pupil_io.estimate_gaze = self._estimate_with((120.0, 240.0), (1300.0, 700.0))
        ui, backend = make_ui()
        ui._phase_validation = True
        ui._calibration_drawing_list = [0]
        ui._validation_timer = time.time()

        ui._draw_validation_point()

        assert "draw_circle" not in backend.names()
        assert "draw_line" not in backend.names()
        assert len(ui._validation_left_sample_store[0]) == 1

    def test_validation_gaze_cursor_draws_active_eye_positions(self, make_ui, pupil_io):
        from pupilio.cali_graphics import COLOR_CORAL, COLOR_CRIMSON

        pupil_io.estimate_gaze = self._estimate_with((120.0, 240.0), (1300.0, 700.0))
        ui, backend = make_ui()
        ui._phase_validation = True
        ui._calibration_drawing_list = [0]
        ui._validation_timer = time.time()

        ui._draw_validation_point()

        circles = [args for name, args in backend.calls if name == "draw_circle"]
        assert any(
            circle[0] == 120 and circle[1] == 240 and circle[2] == 32
            and circle[3] == COLOR_CRIMSON and circle[4] == 3
            for circle in circles
        )
        assert any(
            circle[0] == 1300 and circle[1] == 700 and circle[2] == 32
            and circle[3] == COLOR_CORAL and circle[4] == 3
            for circle in circles
        )
        lines = [args for name, args in backend.calls if name == "draw_line"]
        assert any(
            line[0] == 72 and line[1] == 240 and line[2] == 168 and line[3] == 240
            and line[4] == COLOR_CRIMSON and line[5] == 4
            for line in lines
        )
        assert any(
            line[0] == 120 and line[1] == 192 and line[2] == 120 and line[3] == 288
            and line[4] == COLOR_CRIMSON and line[5] == 4
            for line in lines
        )
        assert any(
            line[0] == 1252 and line[1] == 700 and line[2] == 1348 and line[3] == 700
            and line[4] == COLOR_CORAL and line[5] == 4
            for line in lines
        )
        assert any(
            line[0] == 1300 and line[1] == 652 and line[2] == 1300 and line[3] == 748
            and line[4] == COLOR_CORAL and line[5] == 4
            for line in lines
        )
        assert len(ui._validation_left_sample_store[0]) == 1
        assert len(ui._validation_right_sample_store[0]) == 1

    def test_validation_gaze_cursor_obeys_active_eye(self, make_ui, pupil_io):
        from pupilio.cali_graphics import COLOR_CORAL, COLOR_CRIMSON
        from pupilio.misc import ActiveEye

        pupil_io.config.show_validation_gaze_cursor = 1
        pupil_io.config.active_eye = ActiveEye.LEFT_EYE
        pupil_io.estimate_gaze = self._estimate_with((120.0, 240.0), (1300.0, 700.0))
        ui, backend = make_ui()
        ui._phase_validation = True
        ui._calibration_drawing_list = [0]
        ui._validation_timer = time.time()

        ui._draw_validation_point()

        circles = [args for name, args in backend.calls if name == "draw_circle"]
        assert any(circle[3] == COLOR_CRIMSON for circle in circles)
        assert not any(circle[3] == COLOR_CORAL for circle in circles)
        lines = [args for name, args in backend.calls if name == "draw_line"]
        assert any(line[4] == COLOR_CRIMSON for line in lines)
        assert not any(line[4] == COLOR_CORAL for line in lines)

    def test_validation_gaze_cursor_visible_during_manual_validation(self, make_ui, pupil_io):
        pupil_io.config.show_validation_gaze_cursor = 1
        pupil_io.estimate_gaze = self._estimate_with((120.0, 240.0), (1300.0, 700.0))
        ui, backend = make_ui()
        ui._manual = True
        ui._manual_val_collecting = False
        ui._phase_validation = True
        ui._calibration_drawing_list = [0]

        ui._draw_validation_point()

        assert "draw_circle" in backend.names()
        assert "draw_line" in backend.names()
        assert len(ui._validation_left_sample_store[0]) == 1
        assert len(ui._validation_right_sample_store[0]) == 1


class TestP0Regressions:
    def test_hands_free_is_initialized_before_draw(self, make_ui, pupil_io):
        # Regression test: _draw_adjust_position called before draw() used to
        # fail with AttributeError because _hands_free was unset in __init__.
        ui, _ = make_ui()
        assert ui._hands_free is False
        pupil_io.face_position = lambda: (0, np.array([172.08, 80.0, -600.0], dtype=np.float32))
        ui._draw_adjust_position()

    def test_cali_param_loaded_skips_recalibration_on_draw_entry(self, make_ui, pupil_io):
        # Regression test: entering draw() with pre-loaded calibration params
        # must not silently wipe them via _recalibration().
        orig_mode = pupil_io.config.cali_mode
        orig_recal = pupil_io._recalibration
        recal_calls = []

        def _spy_recal():
            recal_calls.append(1)
            return orig_recal()

        pupil_io.set_calibration_mode(0)
        pupil_io._cali_param_loaded = True
        pupil_io._recalibration = _spy_recal
        try:
            ui, _ = make_ui(actions=["quit"], max_frames=5)
            ui.draw(validate=False)
            assert recal_calls == []
            assert pupil_io.cali_param_loaded is True

            # Explicit recalibrate() clears the loaded flag
            pupil_io._recalibration = orig_recal
            pupil_io.recalibrate()
            assert pupil_io.cali_param_loaded is False
        finally:
            pupil_io._recalibration = orig_recal
            pupil_io._cali_param_loaded = False
            pupil_io.set_calibration_mode(orig_mode)

    def test_manual_beep_plays_on_target_onset_not_on_confirm(self, make_ui, pupil_io):
        # In manual mode the target is cued as soon as it appears and sampling
        # starts then too. The operator's keypress is only a confirmation and
        # must not replay the beep.
        orig_cali = pupil_io.calibration
        orig_mode = pupil_io.config.cali_mode
        pupil_io.calibration = lambda pid: (
            ET_ReturnCode.ET_SUCCESS.value
            if int(pupil_io.config.cali_mode) == 0
            else ET_ReturnCode.ET_CALI_CONTINUE.value
        )
        try:
            ui, backend = make_ui(
                actions=[
                    "continue",  # adjust -> cali prep
                    "continue",  # cali prep -> target 0 (beep)
                    None,        # sampling continues
                    "continue",  # early confirm: remembered, no extra beep
                    None,
                    "quit",
                ],
                max_frames=30,
            )
            played = []
            ui.play_sound = lambda s: played.append(s)

            ui.draw(validate=False, manual=True)

            beep_plays = [s for s in played if s is ui._sound_beep]
            assert len(beep_plays) == 1
        finally:
            pupil_io.calibration = orig_cali
            pupil_io.set_calibration_mode(orig_mode)

    def test_manual_r_key_resets_and_calls_recalibration(self, make_ui, pupil_io):
        orig_cali = pupil_io.calibration
        orig_recal = pupil_io._recalibration
        orig_mode = pupil_io.config.cali_mode
        recal_calls = []

        def _spy_recal():
            recal_calls.append(1)
            return orig_recal()

        pupil_io._recalibration = _spy_recal
        pupil_io.calibration = lambda pid: (
            ET_ReturnCode.ET_SUCCESS.value
            if int(pupil_io.config.cali_mode) == 0
            else ET_ReturnCode.ET_CALI_CONTINUE.value
        )
        try:
            # Enter prompt -> enter pt 0 -> press R (recalibrate & restart) -> quit
            ui, _ = make_ui(
                actions=["continue", "continue", "recali", "quit"],
                max_frames=20,
            )
            ui.draw(validate=False, manual=True)
            # Initial draw entry + explicit R reset + restarted draw entry >= 2
            assert len(recal_calls) >= 2
        finally:
            pupil_io.calibration = orig_cali
            pupil_io._recalibration = orig_recal
            pupil_io.set_calibration_mode(orig_mode)


class TestP1Regressions:
    @pytest.mark.parametrize("size", [(800, 600), (1280, 720), (1366, 768), (1920, 1080)])
    def test_small_viewport_layout_prevents_head_box_and_card_overlap(self, pupil_io, size):
        from pupilio.cali_graphics import CalibrationUI

        backend = FakeUIBackend(screen_size=size)
        ui = CalibrationUI(pupil_io=pupil_io, ui_backend=backend)
        box_cx, box_cy, boundary_r, best_r, card_w, card_h, card_y = ui._head_box_layout()

        assert box_cy - boundary_r >= 0
        assert box_cy + boundary_r < card_y, (
            f"Head box bottom {box_cy + boundary_r} overlaps distance card top {card_y} on {size}"
        )
        assert card_y + card_h <= size[1], f"Card bottom {card_y + card_h} exceeds height {size[1]}"
        assert card_w <= size[0]

    @pytest.mark.parametrize("bg", [128, [20, 20, 20], np.array([240, 240, 240]), (100, 255)])
    def test_non_tuple_bg_color_is_normalized(self, make_ui, pupil_io, bg):
        ui, _ = make_ui(actions=["quit"])
        ui._bg_color = bg
        ui._draw_distance_bar(-600.0, True)

    def test_recalibrate_calls_ui_cleanup_only_once(self, make_ui, pupil_io):
        orig_cali = pupil_io.calibration
        orig_mode = pupil_io.config.cali_mode
        pupil_io.calibration = lambda pid: (
            ET_ReturnCode.ET_SUCCESS.value
            if int(pupil_io.config.cali_mode) == 0
            else ET_ReturnCode.ET_CALI_CONTINUE.value
        )
        try:
            ui, backend = make_ui(actions=["continue", "continue", "recali", "quit"], max_frames=25)
            cleanup_calls = []
            backend.cleanup = lambda: cleanup_calls.append(1)

            ui.draw(validate=False, manual=True)
            assert len(cleanup_calls) == 1
        finally:
            pupil_io.calibration = orig_cali
            pupil_io.set_calibration_mode(orig_mode)

    def test_validation_result_json_saved_when_enabled(self, make_ui, pupil_io, tmp_path, monkeypatch):
        import json

        monkeypatch.chdir(tmp_path)
        orig_save = pupil_io.config.enable_validation_result_saving
        pupil_io.config.enable_validation_result_saving = 1
        try:
            ui, _ = make_ui()
            ui._calibration_drawing_list = []
            ui._n_validation = 2
            for idx, pt in enumerate(ui._validation_points):
                ui._validation_left_sample_store[idx] = [[float(pt[0]), float(pt[1])]] * 10
                ui._validation_left_eye_distance_store[idx] = [60.0] * 10
                ui._validation_right_sample_store[idx] = [[float(pt[0]), float(pt[1])]] * 10
                ui._validation_right_eye_distance_store[idx] = [60.0] * 10

            ui._draw_validation_point()

            json_files = list((tmp_path / "calibration").rglob("validation_*.json"))
            assert len(json_files) == 1
            data = json.loads(json_files[0].read_text(encoding="utf-8"))
            assert len(data["points"]) == 5
        finally:
            pupil_io.config.enable_validation_result_saving = orig_save
