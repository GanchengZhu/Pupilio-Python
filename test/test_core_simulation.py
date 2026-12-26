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


