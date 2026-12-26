# _*_ coding: utf-8 _*_
# Copyright (c) 2024, Hangzhou DeepGaze Science and Technology Co., Ltd
# All Rights Reserved
#
# For use by  Hangzhou DeepGaze Science and Technology Co., Ltd licencees only.
# Redistribution and use in source and binary forms, with or without
# modification, are NOT permitted.
#
# Redistributions in binary form must reproduce the above copyright
# notice, this list of conditions and the following disclaimer in
# the documentation and/or other materials provided with the distribution.
#
# Neither name of  Hangzhou DeepGaze Science and Technology Co., Ltd nor the name of
# contributors may be used to endorse or promote products derived from
# this software without specific prior written permission.
#
# THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS ``AS
# IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED
# TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A
# PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE REGENTS OR
# CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL,
# EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
# PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR
# PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF
# LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING
# NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
# SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.

# Author: GC Zhu
# Email: zhugc2016@gmail.com
import ctypes
import logging
import math
import os
import platform
import sys

from .misc import ET_ReturnCode

logger = logging.getLogger(__name__)


def _encode_native_path(path) -> bytes:
    """Encode a filesystem path for the native C/C++ API."""
    path_str = os.fspath(path)
    encoding = 'mbcs' if sys.platform == 'win32' else 'utf-8'
    return path_str.encode(encoding)


class EventDetection:
    """
    Detect fixations and saccades using the I-DT (Identification by Dispersion Threshold) algorithm.
    The I-DT algorithm identifies fixations as groups of consecutive samples where the
    dispersion (sum of x and y ranges) remains below a specified threshold for a minimum duration.

    Please see Salvucci, D. D., & Goldberg, J. H. (2000, November). Identifying fixations and saccades in eye-tracking
    protocols. In Proceedings of the 2000 symposium on Eye tracking research & applications (pp. 71-78).
    """

    def __init__(self, simulation_mode: bool = False):
        """Initialize EventDetection by loading PupilioET.dll (or DummyPupilioET.dll) depending on platform."""
        self._dll_dir_handle = None
        if platform.system().lower() == 'windows':
            _current_dir = os.path.abspath(os.path.dirname(__file__))
            _lib_dir = os.path.join(_current_dir, "lib")

            # Add DLL search path (for dependencies) and keep the handle alive
            self._dll_dir_handle = os.add_dll_directory(_lib_dir)
            path_entries = os.environ.get('PATH', '').split(os.pathsep)
            if _lib_dir not in path_entries:
                os.environ['PATH'] = (
                    _lib_dir + os.pathsep + os.environ.get('PATH', '')
                    if os.environ.get('PATH') else _lib_dir
                )

            # I-DT event detection is pure offline CSV processing shared identically
            # by PupilioET.dll and DummyPupilioET.dll. When simulation_mode=False,
            # prefer PupilioET.dll, but fall back to DummyPupilioET.dll if hardware
            # camera driver dependencies (e.g. MVSDKmd.dll) are absent on an
            # offline analysis machine or CI runner.
            if simulation_mode:
                _dll_path = os.path.join(_lib_dir, 'DummyPupilioET.dll')
                if not os.path.exists(_dll_path):
                    raise FileNotFoundError(f"DLL not found: {_dll_path}")
                self._et_native_lib = ctypes.CDLL(_dll_path, winmode=0)
            else:
                _primary_path = os.path.join(_lib_dir, 'PupilioET.dll')
                _fallback_path = os.path.join(_lib_dir, 'DummyPupilioET.dll')
                if os.path.exists(_primary_path):
                    try:
                        self._et_native_lib = ctypes.CDLL(_primary_path, winmode=0)
                    except OSError as exc:
                        if os.path.exists(_fallback_path):
                            logger.info(
                                "PupilioET.dll unavailable (%s); using DummyPupilioET.dll "
                                "for offline I-DT event detection.",
                                exc,
                            )
                            self._et_native_lib = ctypes.CDLL(_fallback_path, winmode=0)
                        else:
                            raise
                elif os.path.exists(_fallback_path):
                    self._et_native_lib = ctypes.CDLL(_fallback_path, winmode=0)
                else:
                    raise FileNotFoundError(f"DLL not found: {_primary_path}")
        else:
            raise RuntimeError(f"Unsupported platform: {platform.system()}")

        # Define argument and return types
        # int pupil_io_event_detection(const char*, const char*, const char*, int, float)
        self._et_native_lib.pupil_io_event_detection.argtypes = [
            ctypes.c_char_p,  # data_path
            ctypes.c_char_p,  # output_dir
            ctypes.c_char_p,  # which_eye
            ctypes.c_int,  # minimum_duration
            ctypes.c_float  # dispersion_threshold
        ]
        self._et_native_lib.pupil_io_event_detection.restype = ctypes.c_int
        if hasattr(self._et_native_lib, 'pupil_io_get_last_error'):
            self._et_native_lib.pupil_io_get_last_error.argtypes = []
            self._et_native_lib.pupil_io_get_last_error.restype = ctypes.c_char_p

    def _get_last_error(self) -> str:
        if hasattr(self._et_native_lib, 'pupil_io_get_last_error'):
            raw = self._et_native_lib.pupil_io_get_last_error()
            if raw:
                return raw.decode('utf-8', errors='replace')
        return ""

    def detect(self, data_path, output_dir, which_eye: str,
               minimum_duration: int = 80, dispersion_threshold: float = 1.0) -> bool:
        """
        Run event detection on a gaze data CSV file.

        Args:
            data_path (str | os.PathLike): Path to the gaze data CSV file.
            output_dir (str | os.PathLike): Directory to save detection results.
            which_eye (str): "left", "right", or "bino".
            minimum_duration (int): Minimum fixation duration (> 0, in ms).
            dispersion_threshold (float): Dispersion threshold (> 0, in degrees).

        Returns:
            bool: True if detection succeeded, otherwise raises an exception.

        Raises:
            ValueError: For invalid input parameters.
            RuntimeError: For detection errors returned from the DLL.
        """
        # ===== Parameter validation =====
        data_path_str = os.fspath(data_path)
        output_dir_str = os.fspath(output_dir)

        if not os.path.isfile(data_path_str):
            raise ValueError(f"Input file not found: {data_path_str}")
        if not isinstance(which_eye, str) or which_eye not in ("left", "right", "bino"):
            raise ValueError(f"Invalid which_eye: {which_eye}")
        if isinstance(minimum_duration, bool) or not isinstance(minimum_duration, int) or minimum_duration <= 0:
            raise ValueError("minimum_duration must be a positive integer (> 0)")
        if (
            isinstance(dispersion_threshold, bool)
            or not isinstance(dispersion_threshold, (int, float))
            or not math.isfinite(dispersion_threshold)
            or dispersion_threshold <= 0
        ):
            raise ValueError("dispersion_threshold must be a positive finite number (> 0)")

        if os.path.exists(output_dir_str) and not os.path.isdir(output_dir_str):
            raise ValueError(f"Output path exists and is not a directory: {output_dir_str}")
        if not os.path.exists(output_dir_str):
            os.makedirs(output_dir_str, exist_ok=True)

        # ===== Call C++ DLL =====
        ret = self._et_native_lib.pupil_io_event_detection(
            _encode_native_path(data_path_str),
            _encode_native_path(output_dir_str),
            which_eye.encode("ascii"),
            ctypes.c_int(minimum_duration),
            ctypes.c_float(dispersion_threshold)
        )

        # ===== Return code handling =====
        if ret == ET_ReturnCode.ET_SUCCESS:
            return True

        detail = self._get_last_error()
        suffix = f" ({detail})" if detail else ""
        if ret == ET_ReturnCode.ET_INVALID_PATH:
            raise RuntimeError(f"Invalid file or output directory path.{suffix}")
        elif ret == ET_ReturnCode.ET_INVALID_PARAM:
            raise RuntimeError(f"Invalid parameter passed to event detection.{suffix}")
        elif ret == ET_ReturnCode.ET_EXCEPTION:
            raise RuntimeError(f"An internal exception occurred during event detection.{suffix}")
        else:
            raise RuntimeError(f"Unknown return code: {ret}{suffix}")
