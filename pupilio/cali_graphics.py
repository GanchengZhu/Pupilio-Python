#!/usr/bin/env python
# _*_ coding: utf-8 _*_

# Copyright (c) 2026, Hangzhou DeepGaze Science and Technology Co., Ltd
# All Rights Reserved
#
# For use by Hangzhou DeepGaze Science and Technology Co., Ltd customers
# only. Redistribution and use in source and binary forms, with or without
# modification, are NOT permitted.
#
# Redistributions in binary form must reproduce the above copyright
# notice, this list of conditions and the following disclaimer in
# the documentation and/or other materials provided with the distribution.
#
# Neither name of Hangzhou DeepGaze Sci & Tech Ltd nor the name of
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
#
# DESCRIPTION:
# UI calibration routines

# Author: Gancheng Zhu
# Email: zhugc2016@gmail.com
# Last updated: 2026/10/01 by Zhiguo Wang


import cv2
from .display import Viewport, calibration_pixels, require_visible_targets
import os
import time
import math
import random
import logging
from datetime import datetime
from pathlib import Path
import json
import pygame
import numpy as np
from .misc import ET_ReturnCode, Calculator, CameraMode
from .callback import CalibrationListener
logger = logging.getLogger(__name__)
SCREEN_CENTER_X = 960.0
SCREEN_CENTER_Y = 540.0
SCALE_X = 7.0
SCALE_Y = 10.0
BEST_RANGE_R = 80.0
BOUNDARY_R = 320.0
K_Z_RADIUS = 1.0
PREVIEW_FPS = 20
MIN_FACE_R = 10.0
Z_OPTIMAL_BASE = -500.0
Z_SAFE_MIN = -600.0
Z_SAFE_MAX = -400.0
DIST_BAR_MIN_CM = 30.0
DIST_BAR_MAX_CM = 90.0
DIST_OPTIMAL_MIN_CM = 50.0
DIST_OPTIMAL_MAX_CM = 70.0
DIST_CAUTION_MARGIN_CM = 8.0
DIST_SMOOTH_ALPHA = 0.25
LINE_THICK_BOUND = 6
LINE_THICK_BEST = 3
COLOR_GREEN = (0, 255, 0)
COLOR_RED = (255, 0, 0)
COLOR_YELLOW = (255, 255, 0)
COLOR_BLACK = (0, 0, 0)
COLOR_CRIMSON = (255, 90, 120)
COLOR_CORAL = (255, 165, 165)

# Grace period (seconds) during which non-quit actions are ignored after a
# phase transition. Prevents a single Enter press (plus OS autorepeat) from
# skipping straight past a screen the participant was meant to read.
INPUT_GRACE_SECONDS = 0.4

class CalibrationUI:
    """
    Backend-agnostic calibration and validation routine.

    Owns the whole participant-facing flow: head-position adjustment with an optional live
    camera preview, the animated calibration targets, and an optional validation pass that
    reports per-point accuracy in degrees of visual angle. All drawing goes through a
    :class:`~pupilio.ui_backend.UIBackend`, so the same routine runs under Pygame and
    PsychoPy. Audio is always played through ``pygame.mixer`` so cues sound identical on
    either backend.

    The flow is a state machine advanced by :meth:`draw`, whose phases are tracked by the
    ``_phase_*`` and ``_*_preparing`` flags reset in :meth:`initialize_variables`.
    """

    def __init__(self, pupil_io, ui_backend):
        """
        Prepare the calibration UI for a single run.

        Loads the audio cues, measures the screen through the backend, and shuffles the four
        peripheral validation targets so participants cannot anticipate the order; the
        central target is always validated last.

        Args:
            pupil_io (Pupilio): Connected tracker instance to calibrate.
            ui_backend (UIBackend): Drawing and input backend to render through.
        """
        self._pupil_io = pupil_io
        self.ui = ui_backend
        self.config = self._pupil_io.config
        try:
            pygame.mixer.init()
            self._sound_beep = pygame.mixer.Sound(self.config.cali_target_beep)
            self._sound_ins = pygame.mixer.Sound(self.config.calibration_instruction_sound_path)
            self._sound_pos = pygame.mixer.Sound(os.path.join(self.config._current_dir, 'asset', 'adjust_position.wav'))
        except pygame.error:
            logger.warning('Failed to initialize pygame.mixer (e.g. no audio device). Audio cues disabled.')
            self._sound_beep = None
            self._sound_ins = None
            self._sound_pos = None
        self._just_pos_sound_once = False
        if self._sound_pos is not None:
            self._default_hands_free_wait_time = self._sound_pos.get_length()
        else:
            self._default_hands_free_wait_time = 11
        self._hands_free_adjust_head_wait_time = self._default_hands_free_wait_time
        self._screen_width, self._screen_height = self.ui.get_screen_size()
        self._cali_mode = getattr(self.config, 'cali_mode', 2)
        import platform
        self._font_name = 'Microsoft YaHei UI' if platform.system().lower() == 'windows' else 'Arial'
        self._calculator = Calculator(screen_width=self._screen_width, screen_height=self._screen_height, physical_screen_width=34.13, physical_screen_height=19.32)
        self._validation_points = [[0.5, 0.08], [0.08, 0.5], [0.92, 0.5], [0.5, 0.92]]
        random.shuffle(self._validation_points)
        self._validation_points.append([0.5, 0.5])
        for p in self._validation_points:
            p[0] = int(p[0] * self._screen_width)
            p[1] = int(p[1] * self._screen_height)
        self.initialize_variables()
        self.preview_fps = float(getattr(self.config, 'preview_fps', PREVIEW_FPS))
        if not 1 <= self.preview_fps <= 30:
            raise ValueError('Preview rate must be between 1 and 30 Hz')
        self._next_preview_at = 0
        self._preview_warning = False
        if hasattr(self.ui, 'viewport'):
            strict_viewport = getattr(getattr(self.ui, 'desktop', None), 'strict', True)
            if int(self._cali_mode) > 0:
                points = calibration_pixels(pupil_io.calibration_points, self.ui.get_screen_size())
                if strict_viewport:
                    radius = self.config.cali_target_img_maximum_size / 2 + 1
                    require_visible_targets(points, self.ui.viewport, radius)
                    self.ui._calibration_points = points
                else:
                    self.ui._calibration_points = None
            else:
                points = []
                self.ui._calibration_points = None
            previous = [list(p) for p in self._validation_points]
            pupil_io._calibration_display_info = dict(native_targets=points, validation_original=previous, validation_actual=self._validation_points, viewport=self.ui.viewport.__dict__)

    def initialize_variables(self):
        """
        Reset the state machine to its starting phase.

        Called before each run so a recalibration begins from head adjustment with empty
        sample stores rather than inheriting the previous attempt's state.
        """
        self._exit = False
        self._phase_adjust_position = True
        self._calibration_preparing = False
        self._validation_preparing = False
        self._phase_calibration = False
        self._phase_validation = False
        self._phase_calibration_failed = False
        self._calibration_completed = False
        self._need_validation = False
        self._drawing_validation_result = False
        self._calibration_drawing_list = [0, 1, 2, 3, 4]
        self._calibration_point_index = 0
        self._calibration_timer = 0
        self._validation_timer = 0
        self._validation_left_sample_store = [[] for _ in range(5)]
        self._validation_right_sample_store = [[] for _ in range(5)]
        self._validation_left_eye_distance_store = [[] for _ in range(5)]
        self._validation_right_eye_distance_store = [[] for _ in range(5)]
        self._validation_left_timestamp_store = [[] for _ in range(5)]
        self._validation_right_timestamp_store = [[] for _ in range(5)]
        self._n_validation = 0
        self._error_threshold = 2
        self._hands_free_adjust_head_wait_time = getattr(self, '_default_hands_free_wait_time', 11)
        self._hands_free_start_timestamp = 0
        self._validation_finished_timer = 0
        self._validation_results_cache = None
        self._validation_result_saved = False
        self._preparing_hands_free_start = 0
        # Grace window: any non-quit action is discarded while time.time() is
        # still below this value. Refreshed on every phase transition so a
        # single Enter press cannot skip through two screens back-to-back.
        self._input_grace_until = 0.0
        self._clear_frames_remaining = 0
        self._fallback_to_no_cali_mode = False
        self._hands_free = False
        self._skip_pos_adjust = False
        self._manual = False
        self._manual_collecting = False
        # Manual calibration samples from target onset; the operator's keypress
        # confirms that the target has been viewed and advances only afterwards.
        self._manual_target_ready = False
        self._manual_confirm_pending = False
        self._manual_ready_result = None
        self._manual_val_collecting = False
        self._beep_played_for_target = False
        self._beep_played_for_val_target = False
        self._calibration_completed_points = set()
        self._validation_history = []
        self._bg_color = (255, 255, 255)
        self._smoothed_distance_cm = None
        self._just_pos_sound_once = False
        self._hands_free_preparing_wait_time = 3
        self._preview_imgs = None
        self._preview_timestamp = 0.0

    def play_sound(self, snd):
        """
        Play an audio cue, ignoring failures.

        Audio is a non-essential cue, so a missing device or busy mixer must not abort
        calibration.

        Args:
            snd (pygame.mixer.Sound): The cue to play.
        """
        if snd is None:
            return
        try:
            snd.play()
        except Exception:
            logger.debug('Failed to play calibration sound.', exc_info=True)

    def stop_sound(self, snd):
        """
        Stop an audio cue, ignoring failures.

        Args:
            snd (pygame.mixer.Sound): The cue to stop.
        """
        if snd is None:
            return
        try:
            snd.stop()
        except Exception:
            logger.debug('Failed to stop calibration sound.', exc_info=True)

    def _draw_text_center(self, text, x_offset=0, y_offset=0):
        """
        Draw multi-line text centred on screen.

        Args:
            text (str): Text to draw; ``\\n`` starts a new line, stacked 40 px apart.
            x_offset (int): Horizontal shift from screen centre, in pixels.
            y_offset (int): Vertical shift from screen centre, in pixels.
        """
        lines = text.split('\n')
        shift = 0
        cx = self._screen_width // 2 + x_offset
        cy = self._screen_height // 2 + y_offset
        bg = self._normalize_bg_color(getattr(self, '_bg_color', (255, 255, 255)))
        lum = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
        text_color = (240, 240, 240) if lum < 120.0 else COLOR_BLACK
        box_w = min(1400, max(800, self._screen_width - 80))
        start_y = cy - (len(lines) - 1) * 32 if y_offset == 0 and len(lines) > 2 else cy
        for t in lines:
            self.ui.draw_text(t, self._font_name, 32, text_color, (cx - box_w // 2, start_y + shift - 40, box_w, 40))
            shift += 64

    def _distance_bar_labels(self):
        """Return localized (title, optimal, too_close, too_far, no_face) strings."""
        lang = str(getattr(self.config, '_lang', 'en-US') or 'en-US').lower()
        if lang in ('zh', 'zh-cn', 'zh-sg'):
            return ('屏幕距离', '距离合适', '距离过近 · 请后移', '距离过远 · 请靠近', '未检测到人脸')
        if lang in ('zh-tw', 'zh-hk', 'zh-mo'):
            return ('螢幕距離', '距離合適', '距離過近 · 請後移', '距離過遠 · 請靠近', '未檢測到人臉')
        if lang.startswith('jp') or lang.startswith('ja'):
            return ('画面距離', '距離適切', '近すぎます', '遠すぎます', '顔未検出')
        if lang.startswith('ko'):
            return ('화면 거리', '적정 거리', '너무 가까움', '너무 멂', '얼굴 미감지')
        if lang.startswith('fr'):
            return ('Distance écran', 'Optimale', 'Trop proche', 'Trop loin', 'Aucun visage')
        if lang.startswith('es'):
            return ('Distancia', 'Óptima', 'Muy cerca', 'Muy lejos', 'Sin rostro')
        return ('Screen Distance', 'Optimal', 'Too Close', 'Too Far', 'No Face')

    @staticmethod
    def _normalize_bg_color(bg_color):
        """Normalize scalar, grayscale+alpha, list/ndarray, or RGB(A) color to an RGB 3-tuple."""
        if bg_color is None:
            return (255, 255, 255)
        if isinstance(bg_color, (int, float, np.integer, np.floating)):
            v = int(max(0, min(255, round(float(bg_color)))))
            return (v, v, v)
        try:
            vals = list(bg_color)
        except TypeError:
            return (255, 255, 255)
        if len(vals) == 0:
            return (255, 255, 255)
        if len(vals) in (1, 2):
            v = int(max(0, min(255, round(float(vals[0])))))
            return (v, v, v)
        return tuple(int(max(0, min(255, round(float(c))))) for c in vals[:3])

    def _head_box_layout(self):
        """
        Compute responsive head-box and distance-bar geometry.

        Preserves the exact 1920x1080 head-box geometry on full-HD+ panels while
        scaling gracefully on smaller displays so the distance bar never overlaps
        the head box.
        """
        w = float(self._screen_width)
        h = float(self._screen_height)
        if h >= 960.0 and w >= 1440.0:
            boundary_r = float(BOUNDARY_R)
            best_r = float(BEST_RANGE_R)
            box_cx = w / 2.0
            box_cy = h / 2.0
            card_h = 56
            card_w = min(520, max(360, int(w * 0.30)))
            card_y = min(int(box_cy + boundary_r + 28), int(h) - card_h - 20)
        else:
            card_h = 52
            bottom_gap = 12
            gap_between = 14
            top_margin = 16
            max_box_h = max(160.0, h - card_h - bottom_gap - gap_between - top_margin)
            boundary_r = min(float(BOUNDARY_R), max_box_h / 2.0, w * 0.36)
            scale = boundary_r / float(BOUNDARY_R)
            best_r = max(36.0, float(BEST_RANGE_R) * scale)
            box_cx = w / 2.0
            box_cy = top_margin + max_box_h / 2.0
            card_w = min(520, max(320, min(int(w - 32), int(w * 0.50))))
            card_y = min(int(box_cy + boundary_r + gap_between), int(h) - card_h - bottom_gap)
        return box_cx, box_cy, boundary_r, best_r, card_w, card_h, card_y

    def _draw_distance_bar(self, face_mm_z, has_face):
        """
        Render a lightweight, high-FPS 50-70 cm distance bar below the head box.

        Uses only 3 flat rectangles and 1 cached integer-cm label per frame so
        refresh rate stays at full display FPS on both Pygame and PsychoPy.
        """
        bg = self._normalize_bg_color(getattr(self, '_bg_color', (255, 255, 255)))
        lum = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
        is_dark = lum < 120.0

        if has_face and np.isfinite(face_mm_z) and face_mm_z != 0:
            raw_cm = abs(float(face_mm_z)) / 10.0
            if self._smoothed_distance_cm is None:
                self._smoothed_distance_cm = raw_cm
            else:
                self._smoothed_distance_cm = (
                    DIST_SMOOTH_ALPHA * raw_cm + (1.0 - DIST_SMOOTH_ALPHA) * self._smoothed_distance_cm
                )
            dist_cm = self._smoothed_distance_cm
            has_valid_dist = True
        else:
            self._smoothed_distance_cm = None
            dist_cm = None
            has_valid_dist = False

        track_bg = (64, 72, 84) if is_dark else (216, 222, 230)
        safe_zone_bg = (34, 197, 94) if is_dark else (22, 163, 74)
        neutral_text = (203, 213, 225) if is_dark else (71, 85, 105)

        if not has_valid_dist:
            accent = (148, 163, 184)
            label_color = neutral_text
            label_txt = '-- cm  (50-70 cm)'
        elif DIST_OPTIMAL_MIN_CM <= dist_cm <= DIST_OPTIMAL_MAX_CM:
            accent = (16, 185, 129)
            label_color = (52, 211, 153) if is_dark else (21, 128, 61)
            label_txt = f'{int(round(dist_cm))} cm  (50-70 cm)'
        elif (
            DIST_OPTIMAL_MIN_CM - DIST_CAUTION_MARGIN_CM <= dist_cm < DIST_OPTIMAL_MIN_CM
            or DIST_OPTIMAL_MAX_CM < dist_cm <= DIST_OPTIMAL_MAX_CM + DIST_CAUTION_MARGIN_CM
        ):
            accent = (245, 158, 11)
            label_color = (251, 191, 36) if is_dark else (180, 83, 9)
            label_txt = f'{int(round(dist_cm))} cm  (50-70 cm)'
        else:
            accent = (239, 68, 68)
            label_color = (248, 113, 113) if is_dark else (220, 38, 38)
            label_txt = f'{int(round(dist_cm))} cm  (50-70 cm)'

        _, _, _, _, bar_w, _, bar_top_y = self._head_box_layout()
        track_x = int(self._screen_width / 2.0 - bar_w / 2.0)
        track_h = 10
        track_y = int(bar_top_y + 30)
        span_cm = DIST_BAR_MAX_CM - DIST_BAR_MIN_CM

        # 1. Single compact readout line above track (integer cm avoids per-frame text re-raster)
        self.ui.draw_text(
            label_txt,
            self._font_name,
            18,
            label_color,
            (track_x, int(bar_top_y), int(bar_w), 24),
            align='center',
        )

        # 2. Flat track bar + flat 50-70 cm optimal segment
        self.ui.draw_rect((track_x, track_y, int(bar_w), track_h), track_bg, 0)
        opt_x0 = track_x + int(round(bar_w * (DIST_OPTIMAL_MIN_CM - DIST_BAR_MIN_CM) / span_cm))
        opt_x1 = track_x + int(round(bar_w * (DIST_OPTIMAL_MAX_CM - DIST_BAR_MIN_CM) / span_cm))
        self.ui.draw_rect((opt_x0, track_y, max(4, opt_x1 - opt_x0), track_h), safe_zone_bg, 0)

        # 3. Flat vertical marker at live distance
        if has_valid_dist:
            clamped = max(DIST_BAR_MIN_CM, min(DIST_BAR_MAX_CM, dist_cm))
            ratio = (clamped - DIST_BAR_MIN_CM) / span_cm
            marker_x = track_x + int(round(ratio * bar_w))
            self.ui.draw_rect((marker_x - 3, track_y - 5, 6, track_h + 10), accent, 0)

    def _draw_adjust_position(self):
        """
        Draw the head-positioning guide for one frame.

        Maps the tracked face onto screen as a circle whose size follows viewing distance and
        whose colour fades green to red as the participant leaves the optimal range, inside a
        boundary box that turns red when the face drifts out of the head box. In hands-free
        mode, holding a good position for the countdown advances to calibration automatically;
        drifting out resets the countdown.
        """
        if not self._just_pos_sound_once:
            if self._hands_free:
                self.play_sound(self._sound_pos)
            self._just_pos_sound_once = True
        center_x, center_y, boundary_r, best_r, _, _, _ = self._head_box_layout()
        box_scale = boundary_r / float(BOUNDARY_R)
        _status, _face_position = self._pupil_io.face_position()
        face_mm_z = _face_position[2] if _face_position is not None else np.nan
        has_face = (
            _face_position is not None
            and np.isfinite(face_mm_z)
            and face_mm_z != 0
            and np.isfinite(_face_position[0])
            and np.isfinite(_face_position[1])
        )
        if not has_face:
            self.ui.draw_rect((int(center_x - boundary_r), int(center_y - boundary_r), int(boundary_r * 2), int(boundary_r * 2)), COLOR_RED, LINE_THICK_BOUND)
            self.ui.draw_circle(center_x, center_y, best_r, COLOR_YELLOW, LINE_THICK_BEST)
            instruction_text = self.config.instruction_head_center
            self._draw_text_center(instruction_text, x_offset=0, y_offset=int(center_y - self._screen_height / 2.0 + best_r + 20))
            self._draw_distance_bar(face_mm_z, has_face=False)
            if self._hands_free:
                self._hands_free_start_timestamp = 0
            return
        face_x_offset = 32.0 if self._pupil_io.config.active_eye in [-1, 'left'] else -32.0 if self._pupil_io.config.active_eye in [1, 'right'] else 0.0
        face_px_x = center_x + (_face_position[0] - 172.08 + face_x_offset) * (SCALE_X * box_scale)
        y_offset = 110.0 if self._pupil_io.config.sampling_rate == 200 else 130.0
        if self._pupil_io.camera_mode == CameraMode.CAMERA_MODE_SYNC_200:
            y_offset = 80
        face_px_y = center_y + (_face_position[1] - y_offset) * (SCALE_Y * box_scale)
        instruction_text = ''
        if face_mm_z > Z_SAFE_MAX or face_mm_z < Z_SAFE_MIN:
            instruction_text = self.config.instruction_face_far if face_mm_z > Z_SAFE_MAX else self.config.instruction_face_near
        face_radius = max((BEST_RANGE_R + (face_mm_z - Z_OPTIMAL_BASE) * K_Z_RADIUS) * box_scale, MIN_FACE_R * box_scale)
        dx = face_px_x - center_x
        dy = face_px_y - center_y
        is_inside_bound = np.sqrt(dx ** 2 + dy ** 2) + face_radius <= boundary_r
        if not is_inside_bound and (not instruction_text):
            instruction_text = self.config.instruction_head_center
        bound_color = COLOR_GREEN if is_inside_bound else COLOR_RED
        self.ui.draw_rect((int(center_x - boundary_r), int(center_y - boundary_r), int(boundary_r * 2), int(boundary_r * 2)), bound_color, LINE_THICK_BOUND)
        face_img = self.config.cali_frowning_face_img if face_mm_z > Z_SAFE_MAX or face_mm_z < Z_SAFE_MIN or (not is_inside_bound) else self.config.cali_smiling_face_img
        r_size = int(face_radius * 3)
        self.ui.draw_image(face_img, (int(face_px_x - r_size // 2), int(face_px_y - r_size // 2), r_size, r_size))
        self.ui.draw_circle(center_x, center_y, best_r, COLOR_YELLOW, LINE_THICK_BEST)
        if instruction_text:
            self._draw_text_center(instruction_text, x_offset=int(face_px_x - self._screen_width / 2.0), y_offset=int(face_px_y + face_radius + 20 - self._screen_height / 2.0))
        self._draw_distance_bar(face_mm_z, has_face=True)
        if self._hands_free:
            safe_z_range = Z_SAFE_MIN <= face_mm_z <= Z_SAFE_MAX
            audio_done = self._sound_pos is None or self._sound_pos.get_num_channels() == 0
            if safe_z_range and is_inside_bound and (self._hands_free_adjust_head_wait_time <= 0) and audio_done:
                self._phase_adjust_position = False
                if self._cali_mode > 0:
                    self._calibration_preparing = True
                else:
                    self._phase_calibration = True
                    if hasattr(self.config, 'calibration_listener') and self.config.calibration_listener:
                        self.config.calibration_listener.on_calibration_target_onset(self._calibration_point_index)
            elif safe_z_range and is_inside_bound:
                if self._hands_free_start_timestamp == 0:
                    self._hands_free_start_timestamp = time.time()
                else:
                    now = time.time()
                    self._hands_free_adjust_head_wait_time -= now - self._hands_free_start_timestamp
                    self._hands_free_start_timestamp = now
            else:
                self._hands_free_start_timestamp = 0

    def _draw_previewer(self):
        now = time.perf_counter()
        if now >= self._next_preview_at:
            self._next_preview_at = now + 1 / self.preview_fps
            preview = self._pupil_io.get_preview_images()
            if preview is not None:
                if len(preview) != 2 or any((not isinstance(a, np.ndarray) or a.dtype != np.uint8 or a.ndim != 3 or (a.shape[2] != 3) or (min(a.shape[:2]) == 0) for a in preview)):
                    raise ValueError('SDK returned malformed binocular preview')
                self._preview_imgs = tuple((cv2.resize(a, (512, 512)).copy() for a in preview))
            elif not self._preview_warning:
                logger.warning('Preview frames unavailable from eye tracker (get_preview_images returned None).')
                self._preview_warning = True
        if self._preview_imgs is None:
            return
        box_cx, box_cy, boundary_r, _, _, _, _ = self._head_box_layout()
        if self._screen_width >= 1820:
            prev_size = 512
            left_x = 79
            right_x = self._screen_width - 591
        else:
            avail_side = max(120, int(box_cx - boundary_r - 24))
            prev_size = min(512, avail_side)
            margin = max(12, int((box_cx - boundary_r - prev_size) / 2.0))
            left_x = margin
            right_x = self._screen_width - margin - prev_size
        self.ui.draw_texture(self._preview_imgs[0], (left_x, int(box_cy - prev_size / 2.0), prev_size, prev_size))
        self.ui.draw_texture(self._preview_imgs[1], (right_x, int(box_cy - prev_size / 2.0), prev_size, prev_size))

    def _clear_pending_input(self):
        """
        Drop buffered key presses and clicks.

        Called when a screen that waits for a response appears, so input the participant made
        during the previous phase cannot dismiss it before they have seen it.
        """
        self.ui.clear_events()

    def _should_prompt_on_calibration_failure(self):
        """
        Decide whether a failed calibration should ask the participant what to do.

        The prompt is skipped in hands-free mode, where nobody can answer it, and when kappa
        verification is disabled, since the failure it reports is the one being ignored.

        Returns:
            bool: True if the retry-or-skip screen should be shown.
        """
        return not self._hands_free and bool(self.config.enable_kappa_verification)

    def _finish_calibration(self):
        """
        Leave the calibration phase for validation, or exit when validation is not wanted.
        """
        self._calibration_completed = True
        self._phase_calibration = False
        self._phase_calibration_failed = False
        if self._need_validation:
            self._validation_preparing = not self._hands_free
            self._phase_validation = self._hands_free
            self._clear_pending_input()
            if not self._hands_free:
                # Give the validation instruction screen a grace window so a
                # stale Enter (from the last calibration press or OS autorepeat)
                # cannot dismiss it before the participant has read it.
                self._input_grace_until = time.time() + INPUT_GRACE_SECONDS
        else:
            self._exit = True

    def _draw_calibration_failed(self):
        """
        Ask the participant whether to recalibrate or continue after a failed calibration.

        Shown when the tracker rejects the calibration, typically because the estimated kappa
        angle failed verification. The routine waits here until the participant chooses.
        """
        self._draw_text_center(f'{self.config.instruction_calibration_failed}\n{self.config.instruction_recalibration}\n{self.config.instruction_calibration_over}')

    def _resolve_manual_mode(self, manual):
        """Resolve effective manual calibration flag: explicit argument overrides config."""
        if manual is None:
            return bool(getattr(self.config, 'manual_calibration', False))
        if isinstance(manual, bool):
            return manual
        if isinstance(manual, int) and manual in (0, 1):
            return bool(manual)
        raise TypeError(f'manual must be None, bool, or 0/1, got {type(manual).__name__}')

    def _select_next_calibration_point(self, n_points):
        """Choose the next calibration point index, or None when all targets are done."""
        if not self._manual:
            next_idx = self._calibration_point_index + 1
            return next_idx if next_idx < n_points else None
        for idx in range(self._calibration_point_index + 1, n_points):
            if idx not in self._calibration_completed_points:
                return idx
        for idx in range(0, self._calibration_point_index):
            if idx not in self._calibration_completed_points:
                return idx
        return None

    def _render_calibration_target(self, time_elapsed):
        """Render the current calibration target with size animation."""
        if int(self._cali_mode) == 0:
            return
        _point = self._pupil_io.calibration_points[self._calibration_point_index]
        cx = int(_point[0] * self._screen_width) if _point[0] <= 1.0 else int(_point[0])
        cy = int(_point[1] * self._screen_height) if _point[1] <= 1.0 else int(_point[1])
        freq = getattr(self.config, 'cali_target_animation_frequency', 3)
        if freq and freq > 0:
            anim_idx = int(time_elapsed // (1 / (freq * 10))) % 20
            anim_idx = anim_idx if anim_idx < 10 else 19 - anim_idx
        else:
            anim_idx = 0
        _max, _min = (self.config.cali_target_img_maximum_size, self.config.cali_target_img_minimum_size)
        size = int(_min + (_max - _min) * anim_idx / 9)
        if self._manual and self._manual_confirm_pending:
            self._draw_manual_confirm_glow(cx, cy, size)
        self.ui.draw_image(self.config.cali_target_img, (cx - size // 2, cy - size // 2, size, size))

    def _draw_manual_confirm_glow(self, cx, cy, target_size):
        """Draw the layered green glow behind a target awaiting confirmation."""
        # Scale every glow layer with the animated target so the halo hugs the
        # target at both its smallest and largest size.
        target_radius = max(1, int(target_size) // 2)
        for offset, alpha in (
            (36, 8),
            (30, 14),
            (24, 22),
            (18, 32),
            (12, 44),
            (6, 54),
            (0, 66),
        ):
            self.ui.draw_circle(cx, cy, target_radius + offset, (0, 255, 0, alpha), 0)

    def _advance_after_calibration_target(self, status):
        """
        Move to the next target (or finish) after the native tracker completes a point.

        ``status`` is the value returned by :meth:`~pupilio.core.Pupilio.calibration`
        for the completed point (``ET_CALI_NEXT_POINT`` or ``ET_SUCCESS``). Automatic
        mode calls this immediately; manual mode calls it once the operator confirms
        the target after viewing it.
        """
        self._manual_collecting = False
        self._manual_target_ready = False
        self._manual_confirm_pending = False
        self._manual_ready_result = None
        if status == ET_ReturnCode.ET_SUCCESS.value:
            self.stop_sound(self._sound_beep)
            self._finish_calibration()
            return
        next_idx = self._select_next_calibration_point(len(self._pupil_io.calibration_points))
        if next_idx is None:
            self.stop_sound(self._sound_beep)
            self._finish_calibration()
            return
        self._calibration_point_index = next_idx
        self._calibration_timer = 0
        self._beep_played_for_target = False
        self.stop_sound(self._sound_beep)
        # Always flush all keyboard/mouse events and arm grace window when presenting the next target
        self._clear_pending_input()
        self._clear_frames_remaining = 3
        self._input_grace_until = time.time() + INPUT_GRACE_SECONDS
        if hasattr(self.config, 'calibration_listener') and self.config.calibration_listener:
            self.config.calibration_listener.on_calibration_target_onset(self._calibration_point_index)

    def _draw_calibration_point(self):
        """
        Show the current calibration target and feed samples to the tracker.

        Draws the target with a ping-pong size animation that draws the eye to it, and calls
        :meth:`~pupilio.core.Pupilio.calibration` each frame while the target is visible.
        In manual mode sampling therefore covers the period while the participant looks at
        the target; the operator presses Space/Enter or left-clicks *after* viewing it to
        confirm and advance. If that confirmation arrives before the native tracker has
        enough samples, it is remembered and the target advances as soon as sampling
        completes. Advances to the next target or ends the calibration phase according to
        the returned status code, notifying ``config.calibration_listener`` whenever a new
        target appears.
        """
        if self._calibration_timer == 0:
            # Cue the target on appearance in both modes: in manual mode the
            # keypress is the confirmation after looking, not the sampling trigger.
            if int(self._cali_mode) > 0 and not self._beep_played_for_target:
                self.stop_sound(self._sound_beep)
                self.play_sound(self._sound_beep)
                self._beep_played_for_target = True
            if self._manual and int(self._cali_mode) > 0:
                # Start native sampling as soon as the target appears so the
                # samples cover the time the participant spends looking at it.
                self._manual_collecting = True
                self._manual_target_ready = False
                self._manual_confirm_pending = False
                self._manual_ready_result = None
            self._calibration_timer = time.time()
        time_elapsed = time.time() - self._calibration_timer
        if self._manual and int(self._cali_mode) > 0 and not self._manual_collecting:
            self._render_calibration_target(time_elapsed)
            return
        _status = self._pupil_io.calibration(self._calibration_point_index)
        if _status in (ET_ReturnCode.ET_CALI_NEXT_POINT.value, ET_ReturnCode.ET_SUCCESS.value):
            if _status == ET_ReturnCode.ET_CALI_NEXT_POINT.value:
                self._calibration_completed_points.add(self._calibration_point_index)
            self._manual_collecting = False
            if self._manual and int(self._cali_mode) > 0:
                # Keep showing the target until the operator confirms it. A
                # confirmation that arrived during sampling releases immediately.
                self._manual_target_ready = True
                self._manual_ready_result = _status
                if self._manual_confirm_pending:
                    self._manual_confirm_pending = False
                    self._advance_after_calibration_target(_status)
                    if self._phase_calibration:
                        self._render_calibration_target(time_elapsed)
                else:
                    self._render_calibration_target(time_elapsed)
                return
            self._advance_after_calibration_target(_status)
            if self._phase_calibration:
                self._render_calibration_target(time_elapsed)
            return
        elif _status == ET_ReturnCode.ET_FAILED.value:
            self._manual_collecting = False
            self._manual_target_ready = False
            self._manual_confirm_pending = False
            self._manual_ready_result = None
            logger.info('Calibration reported ET_FAILED; restarting from instructions if kappa verification is enabled.')
            self.stop_sound(self._sound_beep)
            self._phase_calibration = False
            if self._should_prompt_on_calibration_failure():
                self._phase_calibration_failed = True
                self._clear_pending_input()
                # Grace window so a stale Enter cannot dismiss the failure
                # prompt in the same frame it appears.
                self._input_grace_until = time.time() + INPUT_GRACE_SECONDS
            else:
                self._finish_calibration()
            return
        self._render_calibration_target(time_elapsed)

    def draw(self, validate=False, bg_color=(255, 255, 255), hands_free=False, skip_pos_adjust=False, manual=None):
        """
        Run the calibration routine, blocking until it finishes.

        Args:
            validate (bool): Whether to run validation and show the accuracy report.
                Ignored (forced to False) when ``config.cali_mode == 0``.
            bg_color (tuple): Background colour as RGB 0-255.
            hands_free (bool): When True, phases advance on timers rather than waiting for
                participant input.
            skip_pos_adjust (bool): When True, skip the head-adjustment phase and go
                straight into calibration (or the calibration-preparing screen, depending
                on ``cali_mode``). Used when re-entering after the participant has already
                been positioned once, which also means the camera preview is not drawn.
            manual (bool | None): Override ``config.manual_calibration`` for this call.
                When ``None`` (default), falls back to ``config.manual_calibration`` without
                mutating ``config``. In manual mode sampling starts when each target
                appears and the operator presses Space/Enter or left-clicks after looking
                at it to confirm and advance. Mutually exclusive with ``hands_free=True``.

        Raises:
            TypeError: If ``manual`` is not ``None``, ``bool``, or ``0``/``1``.
            ValueError: If both ``hands_free`` and effective ``manual`` are enabled.
        """
        effective_manual = self._resolve_manual_mode(manual)
        if hands_free and effective_manual:
            raise ValueError('Cannot enable both hands_free and manual calibration.')
        self.initialize_variables()
        bg_color = self._normalize_bg_color(bg_color)
        self._bg_color = bg_color
        self._hands_free = hands_free
        self._manual = effective_manual
        self._skip_pos_adjust = skip_pos_adjust
        self._cali_mode = getattr(self.config, 'cali_mode', 2)
        if self._cali_mode == 0:
            validate = False
        self._need_validation = validate
        if self._skip_pos_adjust:
            self._phase_adjust_position = False
            if self._cali_mode > 0:
                self._calibration_preparing = True
            else:
                self._phase_calibration = True
                if hasattr(self.config, 'calibration_listener') and self.config.calibration_listener:
                    self.config.calibration_listener.on_calibration_target_onset(self._calibration_point_index)
        self._clear_pending_input()
        self._input_grace_until = time.time() + INPUT_GRACE_SECONDS
        self._clear_frames_remaining = 5
        self.ui.set_mouse_visible(bool(getattr(self.config, 'simulation_mode', False)))
        # Preserve an imported cali.bin parameter blob until user explicitly recalibrates (R)
        if not getattr(self._pupil_io, '_cali_param_loaded', False):
            self._pupil_io._recalibration()
        fallback_requested = False
        recalibrate_requested = False
        try:
            while not self._exit:
                self.ui.before_draw(bg_color)
                if self._clear_frames_remaining > 0:
                    self._clear_pending_input()
                    self._clear_frames_remaining -= 1
                action = self.ui.check_action()
                # Discard non-quit actions during the grace window so the same
                # Enter press (or its OS autorepeat) cannot advance two screens
                # back-to-back before the participant has seen the second one.
                if action != 'quit' and time.time() < self._input_grace_until:
                    # Manual target confirmation is the exception: the operator
                    # confirms a calibration or validation target deliberately
                    # after it has appeared. Dropping that press makes the target
                    # look stuck, so let it through. The prompt-dismiss press was
                    # already consumed and its pending events flushed in the
                    # previous frame.
                    manual_confirm = (
                        action == 'continue'
                        and self._manual
                        and int(self._cali_mode) > 0
                        and (
                            self._phase_calibration
                            or (
                                self._phase_validation
                                and not self._drawing_validation_result
                            )
                        )
                    )
                    if not manual_confirm:
                        action = None
                if action == 'quit':
                    # Before calibration finishes, Escape/q abandons the calibration
                    # and falls back to no-calibration mode. Once calibration is
                    # complete, Escape/q during validation must preserve it and just
                    # return to the caller instead of discarding the calibration.
                    if self._cali_mode > 0 and not self._calibration_completed:
                        self._fallback_to_no_cali_mode = True
                    self._exit = True
                    self.ui.after_draw()
                    break
                elif action == 'continue':
                    if self._phase_adjust_position:
                        self._phase_adjust_position = False
                        if self._cali_mode > 0:
                            self._calibration_preparing = True
                            # Arm the grace window so the participant can actually
                            # read the instruction screen before it is dismissible.
                            self._input_grace_until = time.time() + INPUT_GRACE_SECONDS
                        else:
                            self._phase_calibration = True
                            if hasattr(self.config, 'calibration_listener') and self.config.calibration_listener:
                                self.config.calibration_listener.on_calibration_target_onset(self._calibration_point_index)
                        self._clear_pending_input()
                    elif self._calibration_preparing:
                        self._calibration_preparing = False
                        self._phase_calibration = True
                        self._clear_pending_input()
                        if self._manual:
                            self._clear_frames_remaining = 3
                            self._input_grace_until = time.time() + INPUT_GRACE_SECONDS
                        if hasattr(self.config, 'calibration_listener') and self.config.calibration_listener:
                            self.config.calibration_listener.on_calibration_target_onset(self._calibration_point_index)
                    elif self._phase_calibration and self._manual and int(self._cali_mode) > 0:
                        if self._manual_target_ready:
                            # Confirmation after viewing: advance now.
                            self._manual_confirm_pending = False
                            self._advance_after_calibration_target(self._manual_ready_result)
                        elif self._manual_collecting:
                            # Confirmation arrived while samples were still being
                            # acquired. Remember it and advance once the native
                            # tracker reports the point complete.
                            self._manual_confirm_pending = True
                        self._clear_pending_input()
                    elif self._phase_calibration_failed:
                        self._clear_pending_input()
                        self._finish_calibration()
                    elif self._validation_preparing:
                        self._validation_preparing = False
                        self._phase_validation = True
                        self._manual_val_collecting = False
                        self._beep_played_for_val_target = False
                        self._clear_pending_input()
                        if self._manual:
                            self._clear_frames_remaining = 3
                            self._input_grace_until = time.time() + INPUT_GRACE_SECONDS
                    elif (
                        self._phase_validation
                        and not self._drawing_validation_result
                        and self._manual
                        and self._calibration_drawing_list
                    ):
                        # Manual validation samples from target onset; the
                        # keypress confirms the viewed target and advances now.
                        self._complete_validation_target()
                    elif self._phase_validation and self._drawing_validation_result:
                        self._phase_validation = False
                        self._clear_pending_input()
                elif action == 'previous':
                    if self._phase_calibration and self._manual and int(self._cali_mode) > 0:
                        if self._manual_confirm_pending:
                            # Withdraw an early confirmation; keep viewing the target.
                            self._manual_confirm_pending = False
                            self._clear_pending_input()
                        elif self._calibration_point_index > 0:
                            self._calibration_point_index -= 1
                            self._calibration_timer = 0
                            self._beep_played_for_target = False
                            self.stop_sound(self._sound_beep)
                            self._clear_pending_input()
                            self._clear_frames_remaining = 3
                            self._input_grace_until = time.time() + INPUT_GRACE_SECONDS
                            if hasattr(self.config, 'calibration_listener') and self.config.calibration_listener:
                                self.config.calibration_listener.on_calibration_target_onset(self._calibration_point_index)
                    elif self._phase_validation and not self._drawing_validation_result and self._manual and self._calibration_drawing_list:
                        current_idx = self._calibration_drawing_list[-1]
                        self._clear_validation_target_samples(current_idx)
                        if self._validation_history:
                            prev_idx = self._validation_history.pop()
                            self._clear_validation_target_samples(prev_idx)
                            self._calibration_drawing_list.append(prev_idx)
                        self._manual_val_collecting = False
                        self._validation_timer = 0
                        self._beep_played_for_val_target = False
                        self.stop_sound(self._sound_beep)
                        self._clear_pending_input()
                        self._clear_frames_remaining = 3
                        self._input_grace_until = time.time() + INPUT_GRACE_SECONDS
                elif action == 'toggle_preview':
                    if self._phase_adjust_position and (not self._skip_pos_adjust):
                        self.config.face_previewing = not getattr(self.config, 'face_previewing', True)
                elif action == 'recali' and (
                    self._drawing_validation_result
                    or self._phase_calibration_failed
                    or (self._phase_calibration and self._manual and int(self._cali_mode) > 0)
                    or (self._phase_validation and self._manual)
                ):
                    self._phase_validation = False
                    self._drawing_validation_result = False
                    self._phase_calibration_failed = False
                    self._pupil_io._recalibration()
                    recalibrate_requested = True
                    self._exit = True
                    self.ui.after_draw()
                    break
                if self._phase_adjust_position:
                    if self.config.face_previewing and (not self._skip_pos_adjust):
                        self._draw_previewer()
                    self._draw_adjust_position()
                elif self._calibration_preparing:
                    if self._hands_free:
                        self._draw_text_center(getattr(self.config, 'instruction_hands_free_calibration', self.config.instruction_enter_calibration))
                        if self._preparing_hands_free_start == 0:
                            self.play_sound(self._sound_ins)
                            self._preparing_hands_free_start = time.time()
                        else:
                            audio_done = self._sound_ins is None or self._sound_ins.get_num_channels() == 0
                            time_done = time.time() - self._preparing_hands_free_start > self._hands_free_preparing_wait_time
                            if audio_done and time_done:
                                self.stop_sound(self._sound_ins)
                                self._preparing_hands_free_start = 0
                                self._calibration_preparing = False
                                self._phase_calibration = True
                                self._clear_pending_input()
                                if hasattr(self.config, 'calibration_listener') and self.config.calibration_listener:
                                    self.config.calibration_listener.on_calibration_target_onset(self._calibration_point_index)
                    else:
                        if self._manual:
                            cali_prompt = getattr(self.config, 'instruction_manual_calibration', self.config.instruction_enter_calibration)
                        else:
                            cali_prompt = self.config.instruction_enter_calibration
                        self._draw_text_center(cali_prompt)
                elif self._phase_calibration:
                    self._draw_calibration_point()
                elif self._phase_calibration_failed:
                    self._draw_calibration_failed()
                elif self._validation_preparing:
                    if self._manual:
                        val_prompt = getattr(self.config, 'instruction_manual_validation', self.config.instruction_enter_validation)
                    else:
                        val_prompt = self.config.instruction_enter_validation
                    self._draw_text_center(val_prompt)
                elif self._phase_validation:
                    self._draw_validation_point()
                else:
                    self._exit = True
                self.ui.after_draw()
            fallback_requested = self._fallback_to_no_cali_mode
        finally:
            self.ui.set_mouse_visible(True)
            self.stop_sound(self._sound_beep)
            self.stop_sound(self._sound_ins)
            self.stop_sound(self._sound_pos)
            if not fallback_requested and not recalibrate_requested:
                self.ui.cleanup()
        if recalibrate_requested:
            self.draw(self._need_validation, bg_color, self._hands_free, manual=self._manual)
            return
        if fallback_requested:
            logger.info('Calibration aborted with cali_mode > 0; switching to no-calibration mode and restarting calibration (no tracker reinit).')
            try:
                ret = self._pupil_io.set_calibration_mode(0)
                logger.info(f'[FALLBACK] set_calibration_mode(0) -> ret={ret}')
            except Exception:
                logger.exception('set_calibration_mode(0) failed; cannot switch modes.')
                self.ui.cleanup()
                return
            if ret != ET_ReturnCode.ET_SUCCESS.value:
                logger.error(f'set_calibration_mode(0) returned non-success code {ret}; aborting fallback.')
                self.ui.cleanup()
                return
            self._cali_mode = 0
            self._need_validation = False
            if hasattr(self.ui, '_calibration_points'):
                self.ui._calibration_points = None
            self.draw(validate=False, bg_color=bg_color, hands_free=self._hands_free, skip_pos_adjust=True, manual=False)
            return

    def draw_hands_free(self, validate=False, bg_color=(255, 255, 255), skip_pos_adjust=False):
        """
        Run the calibration routine without requiring any input from the participant.

        Phases advance on timers instead of key presses or clicks, for participants who
        cannot operate an input device.

        Args:
            validate (bool): Whether to run validation and show the accuracy report.
            bg_color (tuple): Background colour as RGB 0-255.
            skip_pos_adjust (bool): When True, skip the head-adjustment phase and go
                straight into calibration.
        """
        self.draw(validate, bg_color, hands_free=True, skip_pos_adjust=skip_pos_adjust)

    def _draw_error_line(self, ground_truth_point, estimated_point, error_color):
        if estimated_point is None:
            return
        gt_x, gt_y = (int(ground_truth_point[0]), int(ground_truth_point[1]))
        es_x, es_y = (int(estimated_point[0]), int(estimated_point[1]))
        self.ui.draw_text('+', self._font_name, 32, COLOR_GREEN, (gt_x - 20, gt_y - 20, 40, 40))
        self.ui.draw_text('+', self._font_name, 32, error_color, (es_x - 20, es_y - 20, 40, 40))
        self.ui.draw_line(gt_x, gt_y, es_x, es_y, COLOR_BLACK, 1)

    def _draw_error_text(self, min_error, ground_truth_point, is_left=True):
        error_degrees = min_error
        height_position = 1
        if is_left:
            error_text = f'L: {error_degrees:.2f}°'
        else:
            error_text = f'R: {error_degrees:.2f}°'
            height_position += 1
        gt_x, gt_y = (int(ground_truth_point[0]), int(ground_truth_point[1]))
        text_h = 24
        y_offset = text_h * height_position
        self.ui.draw_text(error_text, self._font_name, 20, COLOR_BLACK, (gt_x - 100, gt_y + y_offset, 200, 20))

    def _draw_recali_and_continue_tips(self):
        legend_texts = [getattr(self.config, 'instruction_calibration_over', "Press 'Enter' to continue"), getattr(self.config, 'instruction_recalibration', "Press 'R' to recalibrate")]
        lang = str(getattr(self.config, '_lang', 'en-US') or 'en-US').lower()
        x = max(20, self._screen_width - 720)
        y = self._screen_height - (144 if lang.startswith('es') else 96)
        width = max(200, self._screen_width - x - 20)
        for content in legend_texts:
            for split_text in content.split('\n'):
                self.ui.draw_text(split_text, self._font_name, 20, COLOR_BLACK, (x, y - 10, width, 20), align='left')
                y += 20 + 3

    def _draw_legend(self):
        legend_texts = [getattr(self.config, 'legend_target', 'Target'), getattr(self.config, 'legend_left_eye', 'Left Eye'), getattr(self.config, 'legend_right_eye', 'Right Eye')]
        color_list = [COLOR_GREEN, COLOR_CRIMSON, COLOR_CORAL]
        x = 128
        y = self._screen_height - 128
        for n, content in enumerate(legend_texts):
            self.ui.draw_text('+', self._font_name, 20, color_list[n], (x - 10, y - 10, 20, 20))
            _x = x + 15
            self.ui.draw_text(content, self._font_name, 20, COLOR_BLACK, (_x, y - 10, 400, 20), align='left')
            y += 20 + 3

    def _draw_validation_gaze_cursor(self, status, left_sample, right_sample):
        """
        Draw the live gaze (x, y) cursor(s) over the current validation target.

        Only active eyes with a valid, finite, on-screen sample are drawn. Colours match
        the validation result legend: crimson for the left eye, coral for the right eye.
        """
        if status != ET_ReturnCode.ET_SUCCESS.value:
            return
        active_eye = self._pupil_io.config.active_eye
        eyes = []
        if active_eye in [-1, 'left', 0, 'bino']:
            eyes.append((left_sample, COLOR_CRIMSON))
        if active_eye in [1, 'right', 0, 'bino']:
            eyes.append((right_sample, COLOR_CORAL))
        for sample, color in eyes:
            try:
                if int(sample[13]) != 1:
                    continue
                x = float(sample[0])
                y = float(sample[1])
            except (IndexError, TypeError, ValueError):
                continue
            if not (math.isfinite(x) and math.isfinite(y)):
                continue
            if not (0 <= x < self._screen_width and 0 <= y < self._screen_height):
                continue
            x = int(round(x))
            y = int(round(y))
            self.ui.draw_circle(x, y, 32, color, 3)
            self.ui.draw_line(x - 48, y, x + 48, y, color, 4)
            self.ui.draw_line(x, y - 48, x, y + 48, color, 4)

    def _clear_validation_target_samples(self, idx):
        """Discard the stored gaze samples for one validation target."""
        self._validation_left_sample_store[idx].clear()
        self._validation_left_eye_distance_store[idx].clear()
        self._validation_left_timestamp_store[idx].clear()
        self._validation_right_sample_store[idx].clear()
        self._validation_right_eye_distance_store[idx].clear()
        self._validation_right_timestamp_store[idx].clear()

    def _complete_validation_target(self):
        """Finish the current validation target immediately and advance."""
        done_idx = self._calibration_drawing_list.pop()
        self._validation_history.append(done_idx)
        self._manual_val_collecting = False
        self._validation_timer = 0
        self._beep_played_for_val_target = False
        self.stop_sound(self._sound_beep)
        # Always flush all keyboard/mouse events and arm grace window when presenting the next target
        self._clear_pending_input()
        self._clear_frames_remaining = 3
        self._input_grace_until = time.time() + INPUT_GRACE_SECONDS
        if not self._calibration_drawing_list:
            self._n_validation += 1
            self._validation_results_cache = None

    def _draw_validation_point(self):
        """
        Show the current validation target, or the accuracy report once all are done.

        While targets remain, displays each for 1.5 s and stores the valid gaze samples and
        viewing distances collected during that window. Once the list is exhausted, the
        first pass hands off to :meth:`_repeat_calibration_point` to re-run any target that
        failed its accuracy threshold; the second pass draws the report, showing per-eye
        error in degrees and a line from each target to the measured gaze position.
        """
        if not self._calibration_drawing_list:
            if self._n_validation == 1:
                self._repeat_calibration_point()
            else:
                if self._hands_free and (not self._validation_finished_timer):
                    self._validation_finished_timer = time.time()
                elif self._hands_free and time.time() - self._validation_finished_timer > 3:
                    self._phase_validation = False
                if self._validation_results_cache is None:
                    cached_results = []
                    for idx in range(len(self._validation_points)):
                        gt_pt = self._validation_points[idx]
                        left_res = None
                        right_res = None
                        if self._pupil_io.config.active_eye in [-1, 'left', 0, 'bino']:
                            res = self._calculator.calculate_error_by_d3(
                                gt_pt,
                                self._validation_left_sample_store[idx],
                                self._validation_left_eye_distance_store[idx],
                                timestamps=self._validation_left_timestamp_store[idx],
                            )
                            if res and res['min_error'] < float('inf'):
                                left_res = res
                        if self._pupil_io.config.active_eye in [1, 'right', 0, 'bino']:
                            res = self._calculator.calculate_error_by_d3(
                                gt_pt,
                                self._validation_right_sample_store[idx],
                                self._validation_right_eye_distance_store[idx],
                                timestamps=self._validation_right_timestamp_store[idx],
                            )
                            if res and res['min_error'] < float('inf'):
                                right_res = res
                        cached_results.append((gt_pt, left_res, right_res))
                    self._validation_results_cache = cached_results
                    if getattr(self.config, 'enable_validation_result_saving', False) and not self._validation_result_saved:
                        self._save_validation_summary(cached_results)
                        self._validation_result_saved = True
                for gt_pt, left_res, right_res in self._validation_results_cache:
                    if left_res is not None:
                        self._draw_error_line(gt_pt, left_res['min_error_es_point'], COLOR_CRIMSON)
                        self._draw_error_text(left_res['min_error'], gt_pt, is_left=True)
                    if right_res is not None:
                        self._draw_error_line(gt_pt, right_res['min_error_es_point'], COLOR_CORAL)
                        self._draw_error_text(right_res['min_error'], gt_pt, is_left=False)
                self._draw_legend()
                if not self._hands_free:
                    self._draw_recali_and_continue_tips()
                if not self._drawing_validation_result:
                    self._clear_pending_input()
                self._drawing_validation_result = True
        else:
            if self._validation_timer == 0:
                # Cue the target on appearance in both modes. Manual validation
                # samples from onset; the keypress only confirms the target.
                if not self._beep_played_for_val_target:
                    self.stop_sound(self._sound_beep)
                    self.play_sound(self._sound_beep)
                    self._beep_played_for_val_target = True
                if self._manual:
                    self._manual_val_collecting = True
                self._validation_timer = time.time()
            time_elapsed = time.time() - self._validation_timer
            idx = self._calibration_drawing_list[-1]
            pt = self._validation_points[idx]
            freq = getattr(self.config, 'cali_target_animation_frequency', 3)
            if freq and freq > 0:
                anim_idx = int(time_elapsed // (1 / (freq * 10))) % 20
                anim_idx = anim_idx if anim_idx < 10 else 19 - anim_idx
            else:
                anim_idx = 0
            _max, _min = (self.config.cali_target_img_maximum_size, self.config.cali_target_img_minimum_size)
            size = int(_min + (_max - _min) * anim_idx / 9)
            show_gaze_cursor = bool(getattr(self.config, 'show_validation_gaze_cursor', True))

            if not self._manual and time_elapsed > 1.5:
                self._complete_validation_target()
            else:
                _status, _l_samp, _r_samp, _, _timestamp, _ = self._pupil_io.estimate_gaze()
                self.ui.draw_image(self.config.cali_target_img, (int(pt[0] - size // 2), int(pt[1] - size // 2), size, size))
                if show_gaze_cursor:
                    self._draw_validation_gaze_cursor(_status, _l_samp, _r_samp)
                if _status == ET_ReturnCode.ET_SUCCESS.value:
                    sample_time = float(_timestamp) / 1e9 if _timestamp else 0.0
                    if _l_samp[13] == 1 and math.isfinite(float(_l_samp[0])) and math.isfinite(float(_l_samp[1])) and math.isfinite(float(_l_samp[5])):
                        left_timestamps = self._validation_left_timestamp_store[idx]
                        if sample_time <= 0 or not left_timestamps or left_timestamps[-1] != sample_time:
                            self._validation_left_sample_store[idx].append([float(_l_samp[0]), float(_l_samp[1])])
                            self._validation_left_eye_distance_store[idx].append(math.fabs(float(_l_samp[5])) / 10.0)
                            left_timestamps.append(sample_time)
                    if _r_samp[13] == 1 and math.isfinite(float(_r_samp[0])) and math.isfinite(float(_r_samp[1])) and math.isfinite(float(_r_samp[5])):
                        right_timestamps = self._validation_right_timestamp_store[idx]
                        if sample_time <= 0 or not right_timestamps or right_timestamps[-1] != sample_time:
                            self._validation_right_sample_store[idx].append([float(_r_samp[0]), float(_r_samp[1])])
                            self._validation_right_eye_distance_store[idx].append(math.fabs(float(_r_samp[5])) / 10.0)
                            right_timestamps.append(sample_time)

    def _repeat_calibration_point(self):
        """
        Queue validation targets that need a second attempt.

        A target is repeated when a tracked eye collected too few samples or its error
        exceeds ``_error_threshold`` degrees, which usually means a blink or a look away
        rather than a genuinely bad calibration. Repeated targets have their stored samples
        cleared first. When nothing needs repeating, validation is marked complete so the
        report can be drawn.
        """
        for idx in range(len(self._validation_points)):
            l_sam, r_sam = (self._validation_left_sample_store[idx], self._validation_right_sample_store[idx])
            trk_l = self._pupil_io.config.active_eye in [-1, 'left', 0, 'bino']
            trk_r = self._pupil_io.config.active_eye in [1, 'right', 0, 'bino']
            needs_repeat = False
            if len(l_sam) <= 5 and trk_l or (len(r_sam) <= 5 and trk_r):
                needs_repeat = True
            else:
                if trk_l:
                    res = self._calculator.calculate_error_by_d3(
                        self._validation_points[idx],
                        l_sam,
                        self._validation_left_eye_distance_store[idx],
                        timestamps=self._validation_left_timestamp_store[idx],
                    )
                    if res['min_error'] > self._error_threshold:
                        needs_repeat = True
                if trk_r:
                    res = self._calculator.calculate_error_by_d3(
                        self._validation_points[idx],
                        r_sam,
                        self._validation_right_eye_distance_store[idx],
                        timestamps=self._validation_right_timestamp_store[idx],
                    )
                    if res['min_error'] > self._error_threshold:
                        needs_repeat = True
            if needs_repeat:
                self._clear_validation_target_samples(idx)
                self._calibration_drawing_list.append(idx)
        if not self._calibration_drawing_list:
            self._n_validation = 2

    def _save_validation_summary(self, cached_results):
        """Persist validation accuracy metrics as JSON when enabled in config."""
        import json
        from datetime import datetime
        try:
            sess = str(getattr(self._pupil_io, '_session_name', '') or '').strip() or 'default_session'
            out_dir = os.path.join(os.getcwd(), 'calibration', sess)
            os.makedirs(out_dir, exist_ok=True)
            out_path = os.path.join(out_dir, f"validation_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
            points_payload = []
            for gt_pt, left_res, right_res in cached_results:
                points_payload.append({
                    'target': [float(gt_pt[0]), float(gt_pt[1])],
                    'left_error_deg': float(left_res['min_error']) if left_res is not None else None,
                    'right_error_deg': float(right_res['min_error']) if right_res is not None else None,
                })
            payload = {
                'session_name': sess,
                'cali_mode': int(self._cali_mode),
                'active_eye': int(self.config.active_eye.value) if hasattr(self.config.active_eye, 'value') else self.config.active_eye,
                'screen_width_pix': int(self._screen_width),
                'screen_height_pix': int(self._screen_height),
                'points': points_payload,
            }
            with open(out_path, 'w', encoding='utf-8') as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
        except Exception:
            logger.warning('Failed to save validation summary JSON.', exc_info=True)
