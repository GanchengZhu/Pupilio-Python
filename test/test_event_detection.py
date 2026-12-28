# _*_ coding: utf-8 _*_
# Tests for EventDetection argument validation.
#
# These cover the checks that run before the native library is called, so they
# assert on behaviour the Python layer owns.
#
# NOTE: The exact validation contract (which values are accepted, what
# exception types are raised, whether the output directory is created before or
# after the native call) is defined in pupilio/event_detection.py. If that
# module changes its validation, these tests must change with it. The
# ``test_event_detection_imports_cleanly`` test exists so an import-time break
# (e.g. a renamed symbol in pupilio.misc) surfaces as one clear failure rather
# than as an opaque error in every fixture-dependent test.

import pytest
from conftest import windows_only

pytestmark = windows_only


@pytest.fixture
def detector():
    from pupilio.event_detection import EventDetection

    return EventDetection(simulation_mode=True)


@pytest.fixture
def data_file(tmp_path):
    path = tmp_path / "gaze.csv"
    path.write_text("timestamp,x,y\n0,100,100\n", encoding="utf-8")
    return str(path)


class TestImports:
    def test_event_detection_imports_cleanly(self):
        # Guards against a symbol rename in pupilio.misc (e.g. StrEnum ->
        # _StrEnum) breaking the module at import time. Without this, the
        # fixture used by every other test in the file is the first thing to
        # fail, and the error is reported against the wrong test.
        import pupilio.event_detection  # noqa: F401

        from pupilio.event_detection import EventDetection

        assert EventDetection is not None

    def test_default_event_detection_constructs_without_camera_drivers(self):
        from pupilio.event_detection import EventDetection

        det = EventDetection()
        assert det is not None


class TestDetectValidation:
    def test_missing_input_file_is_rejected(self, detector, tmp_path):
        with pytest.raises(ValueError, match="not found"):
            detector.detect(
                data_path=str(tmp_path / "does_not_exist.csv"),
                output_dir=str(tmp_path),
                which_eye="left",
            )

    @pytest.mark.parametrize("which_eye", ["both", "LEFT", "", "binocular"])
    def test_unknown_eye_string_is_rejected(self, detector, data_file, tmp_path, which_eye):
        with pytest.raises(ValueError, match="which_eye"):
            detector.detect(
                data_path=data_file,
                output_dir=str(tmp_path),
                which_eye=which_eye,
            )

    def test_none_eye_is_rejected(self, detector, data_file, tmp_path):
        # Separated from the string cases because a validator that calls
        # .lower() / .strip() on its argument would raise AttributeError for
        # None before any membership check runs. Either ValueError (clean
        # rejection) or TypeError (attribute error surfaced) is acceptable —
        # what matters is that the call does not silently succeed.
        with pytest.raises((ValueError, TypeError)):
            detector.detect(
                data_path=data_file,
                output_dir=str(tmp_path),
                which_eye=None,
            )

    @pytest.mark.parametrize("which_eye", ["left", "right", "bino"])
    def test_documented_eyes_pass_validation(self, detector, data_file, tmp_path, which_eye):
        # The native call may still fail on this stub CSV. What this test cares
        # about is that validation does not reject a documented value. We treat
        # any non-validation exception as "validation passed, native failed" —
        # but we explicitly check the failure is not a validation error that
        # happened to be wrapped in a runtime exception.
        try:
            detector.detect(
                data_path=data_file,
                output_dir=str(tmp_path),
                which_eye=which_eye,
            )
        except ValueError as exc:
            pytest.fail(f"'{which_eye}' should be accepted, but raised: {exc}")
        except Exception as exc:
            # Native-side failure. Confirm the message isn't a validation error.
            message = str(exc).lower()
            assert "which_eye" not in message, (
                f"'{which_eye}' was rejected, but the error was raised as "
                f"{type(exc).__name__} instead of ValueError: {exc}"
            )

    @pytest.mark.parametrize("duration", [0, -1, -100])
    def test_non_positive_duration_is_rejected(self, detector, data_file, tmp_path, duration):
        with pytest.raises(ValueError, match="minimum_duration"):
            detector.detect(
                data_path=data_file,
                output_dir=str(tmp_path),
                which_eye="left",
                minimum_duration=duration,
            )

    @pytest.mark.parametrize("threshold", [0, -0.5, -10.0])
    def test_non_positive_dispersion_is_rejected(self, detector, data_file, tmp_path, threshold):
        with pytest.raises(ValueError, match="dispersion_threshold"):
            detector.detect(
                data_path=data_file,
                output_dir=str(tmp_path),
                which_eye="left",
                dispersion_threshold=threshold,
            )

    def test_missing_output_directory_is_created(self, detector, data_file, tmp_path):
        # Unlike the input path, a missing output directory is created rather
        # than rejected, so results can be written to a fresh folder per run.
        #
        # Caveat: this asserts that mkdir happens before whatever step fails on
        # the stub CSV. If the implementation moves mkdir after the native call,
        # this test will need to change with it.
        output_dir = tmp_path / "new" / "nested"

        try:
            detector.detect(
                data_path=data_file,
                output_dir=str(output_dir),
                which_eye="left",
            )
        except Exception:
            # Native failure is expected with the stub CSV; we only care about
            # the mkdir side effect.
            pass

        assert output_dir.is_dir()


class TestMonocularDataFixup:
    def test_monocular_inactive_eye_does_not_wipe_bino_gaze(self, detector, tmp_path):
        # Regression test (PupilioNative P0-4): in monocular mode (e.g. left-eye only),
        # the inactive eye emits repeated (0, 0, 0) with valid=0. detect_stuck_gaze()
        # must ignore rows where valid != 1 so it does not wipe valid bino_eye_* rows.
        header = (
            "timestamp,left_eye_gaze_position_x,left_eye_gaze_position_y,left_eye_pupil_diameter_mm,"
            "left_eye_pupil_position_x,left_eye_pupil_position_y,left_eye_pupil_position_z,"
            "left_eye_visual_angle_theta,left_eye_visual_angle_phi,"
            "left_eye_visual_angle_vector_x,left_eye_visual_angle_vector_y,"
            "left_eye_visual_angle_vector_z,left_eye_pixels_per_degree_x,left_eye_pixels_per_degree_y,"
            "left_eye_valid,right_eye_gaze_position_x,right_eye_gaze_position_y,right_eye_pupil_diameter_mm,"
            "right_eye_pupil_position_x,right_eye_pupil_position_y,right_eye_pupil_position_z,"
            "right_eye_visual_angle_theta,right_eye_visual_angle_phi,right_eye_visual_angle_vector_x,"
            "right_eye_visual_angle_vector_y,right_eye_visual_angle_vector_z,right_eye_pixels_per_degree_x,"
            "right_eye_pixels_per_degree_y,right_eye_valid,"
            "bino_eye_gaze_position_x,bino_eye_gaze_position_y,bino_eye_valid,"
            "trigger\n"
        )
        rows = [header]
        # 120 samples at 200 Hz (5 ms = 5,000,000 ns apart -> 600 ms fixation;
        # Pupilio native CSV timestamps are in nanoseconds).
        for i in range(120):
            ts = 1_000_000_000 + i * 5_000_000
            gx = 960.0 + (0.2 if i % 2 == 0 else -0.2)
            gy = 540.0 + (0.2 if i % 3 == 0 else -0.2)
            pupil = 4.0 + (0.01 * (i % 5))
            # Left eye valid, right eye completely inactive (valid=0, all zeros), bino valid
            rows.append(
                f"{ts},{gx:.2f},{gy:.2f},{pupil:.3f},172.0,96.0,-600.0,0.0,0.0,0.0,0.0,-1.0,40.0,40.0,1,"
                f"0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0,"
                f"{gx:.2f},{gy:.2f},1,0\n"
            )

        csv_path = tmp_path / "mono.csv"
        csv_path.write_text("".join(rows), encoding="utf-8")
        out_dir = tmp_path / "out"

        ok = detector.detect(
            data_path=str(csv_path),
            output_dir=str(out_dir),
            which_eye="bino",
            minimum_duration=80,
            dispersion_threshold=1.5,
        )
        assert ok is True

        fix_file = out_dir / "FIX_mono.csv"
        assert fix_file.is_file(), f"Missing fixation output: {list(out_dir.iterdir())}"
        fix_lines = [ln for ln in fix_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert len(fix_lines) >= 2, f"Expected at least 1 bino fixation, got: {fix_lines}"


class TestEdgeCaseHardeningP1:
    _HEADER = (
        "timestamp,left_eye_gaze_position_x,left_eye_gaze_position_y,left_eye_pupil_diameter_mm,"
        "left_eye_pupil_position_x,left_eye_pupil_position_y,left_eye_pupil_position_z,"
        "left_eye_visual_angle_theta,left_eye_visual_angle_phi,"
        "left_eye_visual_angle_vector_x,left_eye_visual_angle_vector_y,"
        "left_eye_visual_angle_vector_z,left_eye_pixels_per_degree_x,left_eye_pixels_per_degree_y,"
        "left_eye_valid,right_eye_gaze_position_x,right_eye_gaze_position_y,right_eye_pupil_diameter_mm,"
        "right_eye_pupil_position_x,right_eye_pupil_position_y,right_eye_pupil_position_z,"
        "right_eye_visual_angle_theta,right_eye_visual_angle_phi,right_eye_visual_angle_vector_x,"
        "right_eye_visual_angle_vector_y,right_eye_visual_angle_vector_z,right_eye_pixels_per_degree_x,"
        "right_eye_pixels_per_degree_y,right_eye_valid,"
        "bino_eye_gaze_position_x,bino_eye_gaze_position_y,bino_eye_valid,"
        "trigger\n"
    )

    def test_single_row_and_duplicate_timestamp_csv_succeed_without_missing_vel_crash(self, detector, tmp_path):
        row = (
            "1000000000,960.0,540.0,4.0,172,96,-600,0,0,0,0,-1,40,40,1,"
            "960.0,540.0,4.0,172,96,-600,0,0,0,0,-1,40,40,1,"
            "960.0,540.0,1,0\n"
        )
        single = tmp_path / "single.csv"
        single.write_text(self._HEADER + row, encoding="utf-8")
        assert detector.detect(str(single), str(tmp_path / "out_single"), "bino", 80, 1.0) is True

        dup_ts = tmp_path / "dupts.csv"
        dup_ts.write_text(self._HEADER + row * 5, encoding="utf-8")
        assert detector.detect(str(dup_ts), str(tmp_path / "out_dupts"), "bino", 80, 1.0) is True

    def test_duplicate_header_and_negative_timestamp_rejected(self, detector, tmp_path):
        dup_hdr = tmp_path / "dup_hdr.csv"
        dup_hdr.write_text("timestamp,timestamp\n1000,2000\n", encoding="utf-8")
        with pytest.raises(RuntimeError):
            detector.detect(str(dup_hdr), str(tmp_path / "out1"), "bino", 80, 1.0)

        neg_ts = tmp_path / "neg_ts.csv"
        neg_ts.write_text(
            self._HEADER
            + "-1,960.0,540.0,4.0,172,96,-600,0,0,0,0,-1,40,40,1,"
            + "960.0,540.0,4.0,172,96,-600,0,0,0,0,-1,40,40,1,"
            + "960.0,540.0,1,0\n",
            encoding="utf-8",
        )
        with pytest.raises(RuntimeError):
            detector.detect(str(neg_ts), str(tmp_path / "out2"), "bino", 80, 1.0)

    @pytest.mark.parametrize("bad_thresh", [float("nan"), float("inf"), float("-inf")])
    def test_non_finite_dispersion_threshold_rejected(self, detector, data_file, tmp_path, bad_thresh):
        with pytest.raises(ValueError, match="dispersion_threshold"):
            detector.detect(data_file, str(tmp_path), "bino", 80, bad_thresh)

    def test_output_dir_as_existing_file_rejected(self, detector, data_file, tmp_path):
        not_a_dir = tmp_path / "regular_file.txt"
        not_a_dir.write_text("occupied", encoding="utf-8")
        with pytest.raises(ValueError, match="not a directory"):
            detector.detect(data_file, str(not_a_dir), "bino", 80, 1.0)
