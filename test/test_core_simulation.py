# _*_ coding: utf-8 _*_
# Integration tests driving a real Pupilio against the simulation DLL.
#
# These exercise the ctypes bindings end to end, which is where signature and
# return-type mistakes actually surface.

import warnings

import numpy as np
import pytest

from conftest import windows_only
from pupilio.misc import ActiveEye, CalibrationMode, CameraMode, ET_ReturnCode

pytestmark = windows_only


class TestConstruction:
    def test_reports_the_camera_mode_and_roi(self, pupil_io):
        assert pupil_io._camera_mode in list(CameraMode)
        assert len(pupil_io.left_roi) == 4
        assert len(pupil_io.right_roi) == 4

    def test_image_dimensions_follow_the_roi(self, pupil_io):
        assert pupil_io.LEFT_IMG_WIDTH == int(pupil_io.left_roi[2])
        assert pupil_io.LEFT_IMG_HEIGHT == int(pupil_io.left_roi[3])
        assert pupil_io.RIGHT_IMG_WIDTH == int(pupil_io.right_roi[2])
        assert pupil_io.RIGHT_IMG_HEIGHT == int(pupil_io.right_roi[3])

    def test_sampling_rate_is_resolved_to_a_supported_value(self, pupil_io):
        assert pupil_io.config.sampling_rate in pupil_io.query_support_sampling_rate()

    def test_calibration_points_match_the_configured_mode(self, simulation_config):
        from pupilio import Pupilio

        simulation_config.cali_mode = CalibrationMode.FIVE_POINTS
        tracker = Pupilio(config=simulation_config)
        try:
            assert tracker.calibration_points.shape == (5, 2)
        finally:
            tracker.release()

    def test_look_ahead_outside_the_valid_range_is_rejected(self, simulation_config):
        from pupilio import Pupilio

        simulation_config.look_ahead = 99
        with pytest.raises(ValueError, match="look_ahead"):
            Pupilio(config=simulation_config)

    def test_get_version_returns_non_empty_string(self, pupil_io):
        version = pupil_io.get_version()
        assert isinstance(version, str)
        assert len(version) > 0

    def test_recalibrate_returns_known_status(self, pupil_io):
        assert pupil_io.recalibrate() in list(ET_ReturnCode)


class TestCameraMode:
    def test_supported_rates_are_ascending_and_non_empty(self, pupil_io):
        rates = pupil_io.query_support_sampling_rate()

        assert rates
        assert rates == sorted(rates)
        assert 200 in rates

    def test_get_camera_mode_agrees_with_the_cached_mode(self, pupil_io):
        mode, left_roi, right_roi = pupil_io.get_camera_mode()

        assert mode == pupil_io._camera_mode
        assert np.array_equal(left_roi, pupil_io.left_roi)
        assert np.array_equal(right_roi, pupil_io.right_roi)


class TestSessionLifecycle:
    def test_create_session_succeeds(self, pupil_io):
        assert pupil_io.create_session("test_session") == ET_ReturnCode.ET_SUCCESS

    def test_session_name_is_timestamped_for_uniqueness(self, pupil_io):
        pupil_io.create_session("my_session")

        assert pupil_io._session_name.startswith("my_session_")
        assert pupil_io._session_name != "my_session"

    @pytest.mark.parametrize("name", ["with space", "with/slash", "with:colon", "with*star", "bad?name"])
    def test_invalid_session_names_are_rejected(self, pupil_io, name):
        with pytest.raises(RuntimeError, match="invalid"):
            pupil_io.create_session(name)

    @pytest.mark.parametrize("name", ["CON", "PRN", "NUL", "COM1", "LPT1", "com1"])
    def test_windows_reserved_names_are_rejected(self, pupil_io, name):
        # These cannot be used as file names on Windows, and the session name
        # becomes a directory name.
        with pytest.raises(RuntimeError, match="invalid"):
            pupil_io.create_session(name)

    @pytest.mark.parametrize("name", ["session1", "my_session", "test-run", "run+1", "trial(1)"])
    def test_documented_name_characters_are_accepted(self, pupil_io, name):
        assert pupil_io.create_session(name) == ET_ReturnCode.ET_SUCCESS


class TestSampling:
    def test_not_sampling_before_start(self, pupil_io):
        assert pupil_io.get_sampling_status() is False

    def test_start_then_stop(self, pupil_io):
        pupil_io.create_session("sampling_test")

        pupil_io.start_sampling()
        assert pupil_io.get_sampling_status() is True

        pupil_io.stop_sampling()
        assert pupil_io.get_sampling_status() is False

    def test_stopping_when_idle_is_a_no_op(self, pupil_io):
        # stop_sampling is idempotent. The native call would dereference a null
        # sampling thread if we let it through, so the guard still fires — but
        # it now returns ET_SUCCESS instead of raising, matching start_sampling.
        assert pupil_io.stop_sampling() == ET_ReturnCode.ET_SUCCESS

    def test_starting_twice_is_a_no_op(self, pupil_io):
        pupil_io.create_session("double_start")
        pupil_io.start_sampling()
        try:
            # Second start is idempotent: returns ET_SUCCESS, no raise.
            assert pupil_io.start_sampling() == ET_ReturnCode.ET_SUCCESS
            assert pupil_io.get_sampling_status() is True
        finally:
            pupil_io.stop_sampling()

    def test_calibration_is_refused_while_sampling(self, pupil_io):
        # Calibrating mid-recording would corrupt the recording, so the guard
        # matters.
        pupil_io.create_session("cali_guard")
        pupil_io.start_sampling()
        try:
            assert pupil_io.calibration(0) == ET_ReturnCode.ET_FAILED
        finally:
            pupil_io.stop_sampling()


class TestEstimation:
    def test_face_position_returns_three_coordinates(self, pupil_io):
        status, position = pupil_io.face_position()

        assert status in list(ET_ReturnCode)
        assert position.shape == (3,)
        assert position.dtype == np.float32

    def test_estimate_gaze_returns_the_documented_shapes(self, pupil_io):
        status, left, right, bino, timestamp, trigger = pupil_io.estimate_gaze()

        assert status in list(ET_ReturnCode)
        assert left.shape == (14,)
        assert right.shape == (14,)
        assert bino.shape == (10,)
        assert isinstance(timestamp, int)
        assert trigger == 0

    def test_estimate_gaze_full_returns_the_documented_shapes(self, pupil_io):
        status, pt_full, timestamp = pupil_io.estimate_gaze_full()

        assert status in list(ET_ReturnCode)
        assert pt_full.shape == (38,)
        assert pt_full.dtype == np.float32
        assert isinstance(timestamp, int)

    def test_estimation_lr_returns_the_documented_shapes(self, pupil_io):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            status, left, right, timestamp, trigger = pupil_io.estimation_lr()

        assert status in list(ET_ReturnCode)
        assert left.shape == (14,)
        assert right.shape == (14,)

    def test_estimation_binds_an_exported_symbol(self, pupil_io):
        # Regression test: this used to call pupil_io_gaze_est, which the DLL
        # does not export, so every call raised AttributeError.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            status, pt, timestamp, trigger = pupil_io.estimation()

        assert status in list(ET_ReturnCode)
        assert pt.shape == (11,)

    def test_get_current_gaze_returns_three_arrays(self, pupil_io):
        left, right, bino = pupil_io.get_current_gaze()

        for gaze in (left, right, bino):
            assert gaze.shape == (3,)
            assert gaze.dtype == np.float32


class TestTrigger:
    @pytest.mark.parametrize("trigger", [1, 100, 65535])
    def test_valid_triggers_are_accepted(self, pupil_io, trigger):
        pupil_io.create_session("trigger_test")
        pupil_io.start_sampling()
        try:
            assert pupil_io.set_trigger(trigger) == ET_ReturnCode.ET_SUCCESS
        finally:
            pupil_io.stop_sampling()

    @pytest.mark.parametrize("trigger", [0, -1, 65536, 100000])
    def test_out_of_range_triggers_are_rejected(self, pupil_io, trigger):
        with pytest.raises(ValueError, match="between 1 and 65535"):
            pupil_io.set_trigger(trigger)

    @pytest.mark.parametrize("trigger", ["1", 1.5, None, True, False])
    def test_non_integer_triggers_are_rejected(self, pupil_io, trigger):
        # bool is a subclass of int in Python; the validator must reject it
        # explicitly so True doesn't silently become trigger code 1.
        with pytest.raises(TypeError, match="integer"):
            pupil_io.set_trigger(trigger)


class TestDataOutput:
    def test_save_data_writes_a_file(self, pupil_io, tmp_path):
        pupil_io.create_session("save_test")
        pupil_io.start_sampling()
        pupil_io.stop_sampling()

        target = tmp_path / "gaze_data.csv"
        assert pupil_io.save_data(str(target)) == ET_ReturnCode.ET_SUCCESS
        assert target.exists()

    def test_saving_into_a_missing_directory_raises(self, pupil_io, tmp_path):
        with pytest.raises(RuntimeError, match="not exist"):
            pupil_io.save_data(str(tmp_path / "missing" / "data.csv"))

    def test_clear_cache_returns_a_known_status(self, pupil_io):
        pupil_io.create_session("clear_test")
        assert pupil_io.clear_cache() in list(ET_ReturnCode)


class TestFilterAndPreview:
    @pytest.mark.parametrize("status", [True, False])
    def test_filter_can_be_toggled(self, pupil_io, status):
        assert pupil_io.set_filter_enable(status) in list(ET_ReturnCode)

    def test_preview_images_have_the_documented_shape(self, pupil_io):
        # get_preview_images returns None when the native call fails (e.g. a
        # dummy DLL that doesn't implement pupil_io_get_previewer). Skip rather
        # than fail in that case — the shape contract still holds when frames
        # are available.
        images = pupil_io.get_preview_images()
        if images is None:
            pytest.skip("native previewer unavailable in this build")

        assert images.shape == (2, 1280, 1280, 3)
        assert images.dtype == np.uint8

    def test_previewer_rejects_a_malformed_host(self, pupil_io):
        with pytest.raises(ValueError, match="Invalid IP address"):
            pupil_io.previewer_start("not-an-ip", 5000)


class TestDeprecatedApi:
    def test_subscribe_sample_warns_and_raises(self, pupil_io):
        # The decorator fires the DeprecationWarning first, then the method
        # body raises NotImplementedError. Both must happen.
        with pytest.warns(DeprecationWarning), pytest.raises(NotImplementedError):
            pupil_io.subscribe_sample(lambda sample: None)

    def test_unsubscribe_sample_warns_and_raises(self, pupil_io):
        with pytest.warns(DeprecationWarning), pytest.raises(NotImplementedError):
            pupil_io.unsubscribe_sample(lambda sample: None)

    def test_subscribe_event_warns_and_raises(self, pupil_io):
        with pytest.warns(DeprecationWarning), pytest.raises(NotImplementedError):
            pupil_io.subscribe_event(lambda event: None)

    def test_unsubscribe_event_warns_and_raises(self, pupil_io):
        with pytest.warns(DeprecationWarning), pytest.raises(NotImplementedError):
            pupil_io.unsubscribe_event(lambda event: None)

    @pytest.mark.parametrize("name", ["sample_subscriber_lock", "sample_subscribers"])
    def test_removed_properties_read_as_none(self, pupil_io, name):
        # Regression test: with @deprecated stacked above @property these
        # returned a bound method instead of the property value.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            assert getattr(pupil_io, name) is None


class TestActiveEyeModes:
    @pytest.mark.parametrize(
        "eye", [ActiveEye.LEFT_EYE, ActiveEye.RIGHT_EYE, ActiveEye.BINO_EYE]
    )
    def test_each_eye_mode_initialises(self, simulation_config, eye):
        from pupilio import Pupilio

        simulation_config.active_eye = eye
        tracker = Pupilio(config=simulation_config)
        try:
            assert tracker.config.active_eye == eye
        finally:
            tracker.release()


class TestArbitraryOrderAndManualCalibration:
    def test_dummy_calibration_supports_arbitrary_point_order_and_skips_completed(self, simulation_config):
        from pupilio import Pupilio

        simulation_config.cali_mode = CalibrationMode.TWO_POINTS
        tracker = Pupilio(config=simulation_config)
        try:
            assert tracker.recalibrate() == ET_ReturnCode.ET_SUCCESS

            # Complete point 1 BEFORE point 0 (reverse order)
            statuses_p1 = [tracker.calibration(1) for _ in range(100)]
            assert all(s == ET_ReturnCode.ET_CALI_CONTINUE for s in statuses_p1[:-1])
            assert statuses_p1[-1] == ET_ReturnCode.ET_CALI_NEXT_POINT

            # Repeating completed point 1 must not re-sample; returns NEXT_POINT immediately
            assert tracker.calibration(1) == ET_ReturnCode.ET_CALI_NEXT_POINT

            # Completing point 0 finishes all points and returns ET_SUCCESS
            statuses_p0 = [tracker.calibration(0) for _ in range(100)]
            assert all(s == ET_ReturnCode.ET_CALI_CONTINUE for s in statuses_p0[:-1])
            assert statuses_p0[-1] == ET_ReturnCode.ET_SUCCESS

            # After recalibrate(), point 1 requires sampling again
            assert tracker.recalibrate() == ET_ReturnCode.ET_SUCCESS
            assert tracker.calibration(1) == ET_ReturnCode.ET_CALI_CONTINUE
        finally:
            tracker.release()

    def test_cali_param_validation_returns_bad_cali_data(self, pupil_io):
        assert pupil_io.get_cali_param_size() == 168
        blob = pupil_io.get_cali_param()
        assert len(blob) == 168
        assert pupil_io.set_cali_param(b"BADDATA!") == ET_ReturnCode.ET_BAD_CALI_DATA
        assert pupil_io.set_cali_param(blob) == ET_ReturnCode.ET_SUCCESS
        # Restore clean calibration state for other tests sharing the session fixture
        assert pupil_io.recalibrate() == ET_ReturnCode.ET_SUCCESS

    def test_calibration_draw_rejects_hands_free_with_manual(self, pupil_io):
        orig_flag = pupil_io.config.manual_calibration
        try:
            with pytest.raises(ValueError, match="hands_free"):
                pupil_io.calibration_draw(hands_free=True, manual=True)

            pupil_io.config.manual_calibration = True
            with pytest.raises(ValueError, match="hands_free"):
                pupil_io.calibration_draw(hands_free=True)
        finally:
            pupil_io.config.manual_calibration = orig_flag


class TestNativeAndCoreP0Regressions:
    def test_get_current_gaze_normalizes_validity_and_bino_flag(self, pupil_io):
        left, right, bino = pupil_io.get_current_gaze()
        assert float(left[0]) in (0.0, 1.0)
        assert float(right[0]) in (0.0, 1.0)
        assert float(bino[0]) in (-1.0, 0.0, 1.0)
        assert float(bino[0]) == 1.0

    def test_cali_param_size_query_and_invalid_arg_codes(self, pupil_io):
        import ctypes

        dll = pupil_io._et_native_lib
        # Clear any stale error via a benign query
        size_out = ctypes.c_int(0)
        ret_query = dll.pupil_io_get_cali_param(None, ctypes.byref(size_out))
        assert ret_query == 4  # PUPILIO_ET_BUFFER_TOO_SMALL
        assert size_out.value == 168
        err = pupil_io.get_last_error()
        assert "[ERROR]" not in err

        # Negative buffer size with non-null buffer must return INVALID_ARG (3), not BUFFER_TOO_SMALL (4)
        buf = (ctypes.c_ubyte * 168)()
        neg_sz = ctypes.c_int(-1)
        ret_bad = dll.pupil_io_get_cali_param(buf, ctypes.byref(neg_sz))
        assert ret_bad == 3  # PUPILIO_ET_INVALID_ARG

        # Null buffer to set_cali_param must return INVALID_ARG (3)
        assert dll.pupil_io_set_cali_param(None, ctypes.c_int(168)) == 3

    def test_cali_param_loaded_lifecycle_from_config(self, simulation_config, tmp_path):
        from pupilio import Pupilio

        # First save a valid calibration blob from a calibrated dummy tracker
        cali_file = tmp_path / "saved_cali.bin"
        src = Pupilio(config=simulation_config)
        try:
            assert src.save_cali_param(str(cali_file)) == ET_ReturnCode.ET_SUCCESS
        finally:
            src.release()

        # Re-open with cali_param_path -> cali_param_loaded must be True until recalibrate()
        simulation_config.cali_param_path = str(cali_file)
        loaded = Pupilio(config=simulation_config)
        try:
            assert loaded.cali_param_loaded is True
            assert loaded.recalibrate() == ET_ReturnCode.ET_SUCCESS
            assert loaded.cali_param_loaded is False
        finally:
            loaded.release()

    def test_desktop_strict_false_allows_windowed_non_1080p(self):
        import ctypes
        from types import SimpleNamespace
        from pupilio.display import Desktop

        hwnd = ctypes.windll.user32.GetDesktopWindow()
        fake_win = SimpleNamespace(
            size=(1280, 720),
            pos=(50, 50),
            fullscr=False,
            backend=SimpleNamespace(winHandle=SimpleNamespace(_hwnd=hwnd)),
        )

        desktop = Desktop(strict=False)
        vp = desktop.viewport(fake_win)
        assert (vp.width, vp.height) == (1280, 720)
        assert (vp.left, vp.top) == (0, 0)


class TestP1Regressions:
    def test_set_calibration_mode_rejects_bool_and_maps_deprecated_4_to_5(self, pupil_io):
        orig_mode = pupil_io.config.cali_mode
        try:
            with pytest.raises(TypeError, match="bool"):
                pupil_io.set_calibration_mode(False)
            with pytest.raises(TypeError, match="bool"):
                pupil_io.set_calibration_mode(True)
            with pytest.warns(DeprecationWarning, match="4-point"):
                ret = pupil_io.set_calibration_mode(4)
            assert ret == ET_ReturnCode.ET_SUCCESS
            assert pupil_io.config.cali_mode == CalibrationMode.FIVE_POINTS
            assert pupil_io.calibration_points.shape == (5, 2)
        finally:
            pupil_io.set_calibration_mode(orig_mode)

    def test_process_images_bgr_red_warning_nan_safety_and_monocular(self, pupil_io):
        orig_eye = pupil_io.config.active_eye
        img = np.full((1024, 1280), 128, dtype=np.uint8)
        try:
            # NaN rect must not raise ValueError and must render BGR red (0, 0, 255) warning border
            pupil_io.config.active_eye = ActiveEye.BINO_EYE
            nan_rects = np.array([np.nan] * 16, dtype=np.float32)
            zeros8 = np.zeros(8, dtype=np.float32)
            out = pupil_io._process_images(img, img, nan_rects, zeros8, zeros8)
            b, g, r = [int(v) for v in out[0, 0, 0]]
            assert (b, g, r) == (0, 0, 255), f"Expected BGR red warning (0,0,255), got {(b, g, r)}"

            # Monocular left-eye: valid left eye (patch 0), invalid right eye (patch 1 masked) -> green border!
            pupil_io.config.active_eye = ActiveEye.LEFT_EYE
            rects = np.array([
                100, 100, 80, 60,  -10, -10, 0, 0,
                100, 100, 80, 60,  -10, -10, 0, 0,
            ], dtype=np.float32)
            pupils = np.array([140, 130, 0, 0, 140, 130, 0, 0], dtype=np.float32)
            glints = np.array([145, 132, 0, 0, 145, 132, 0, 0], dtype=np.float32)
            out_mono = pupil_io._process_images(img, img, rects, pupils, glints)
            b2, g2, r2 = [int(v) for v in out_mono[0, 0, 0]]
            assert (b2, g2, r2) == (0, 255, 0), f"Masked inactive eye triggered warning: {(b2, g2, r2)}"
        finally:
            pupil_io.config.active_eye = orig_eye

    def test_rapid_back_to_back_triggers_not_dropped_and_recorded(self, pupil_io, tmp_path):
        import time

        pupil_io.create_session("rapid_trigger_test")
        pupil_io.start_sampling()
        try:
            for code in (11, 22, 33, 44, 55):
                assert pupil_io.set_trigger(code) == ET_ReturnCode.ET_SUCCESS
            time.sleep(0.15)
        finally:
            pupil_io.stop_sampling()

        out_csv = tmp_path / "rapid_triggers.csv"
        assert pupil_io.save_data(str(out_csv)) == ET_ReturnCode.ET_SUCCESS
        text = out_csv.read_text(encoding="utf-8")
        recorded = {line.rsplit(",", 1)[-1].strip() for line in text.splitlines()[1:] if line.strip()}
        for code in ("11", "22", "33", "44", "55"):
            assert code in recorded, f"Trigger {code} missing from saved CSV; found {recorded}"

    def test_clear_cache_guards_sampling_and_succeeds_when_idle(self, pupil_io):
        pupil_io.create_session("clear_cache_p1")
        pupil_io.start_sampling()
        try:
            assert pupil_io.clear_cache() == ET_ReturnCode.ET_FAILED
        finally:
            pupil_io.stop_sampling()
        assert pupil_io.clear_cache() == ET_ReturnCode.ET_SUCCESS

    def test_dummy_monocular_eye_mode_zeroes_inactive_eye(self, simulation_config):
        from pupilio import Pupilio

        simulation_config.active_eye = ActiveEye.LEFT_EYE
        tracker = Pupilio(config=simulation_config)
        try:
            status, left, right, bino, ts, _ = tracker.estimate_gaze()
            assert status == ET_ReturnCode.ET_SUCCESS
            assert float(left[13]) == 1.0
            assert float(right[13]) == 0.0
            assert float(bino[2]) == 1.0
        finally:
            tracker.release()

    def test_release_is_idempotent_and_closes_dll_handle(self, simulation_config):
        from pupilio import Pupilio

        tracker = Pupilio(config=simulation_config)
        assert tracker.release() == ET_ReturnCode.ET_SUCCESS
        assert tracker._dll_dir_handle is None
        assert tracker.release() == ET_ReturnCode.ET_SUCCESS

    def test_get_sampling_status_before_session_does_not_spam_warnings(self, simulation_config, caplog):
        import logging
        from pupilio import Pupilio

        tracker = Pupilio(config=simulation_config)
        try:
            with caplog.at_level(logging.WARNING, logger="pupilio.core"):
                assert tracker.get_sampling_status() is False
            assert not any("pupil_io_sampling_status" in r.message for r in caplog.records)
        finally:
            tracker.release()


