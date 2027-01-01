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
#
# DESCRIPTION:
# Default configuration file

# Author: GC Zhu
# Email: zhugc2016@gmail.com
# date: 2024/12/13
# Last updated: 2026/10/01 by Zhiguo Wang

import os
import warnings
from pathlib import Path
from .callback import CalibrationListener
from .misc import CalibrationMode, ActiveEye


class DefaultConfig:
    """
    Default configuration class containing various parameters required for program execution.
    Includes settings for file paths, hyperparameters, and resources like images and audio.

    Attributes:

        Filter Hyperparameters:
            `look_ahead` (int): Look-ahead steps for predicting target position.

        Calibration Resources:
            `cali_target_beep` (str): Path to the beep sound used during calibration.
            `cali_frowning_face_img` (str): Path to the frowning face image used during calibration.
            `cali_smiling_face_img` (str): Path to the smiling face image used during calibration.
            `cali_target_img` (str): Path to the windmill image used as the calibration target.

        Calibration Target Settings:
            `cali_target_img_maximum_size` (int): Maximum size of the calibration target image.
            `cali_target_img_minimum_size` (int): Minimum size of the calibration target image.
            `cali_target_animation_frequency` (int): Frequency of the calibration target animation (in Hz).

        Calibration Mode:
            `cali_mode` (CalibrationMode): Specifies the calibration mode.
                Supported: NO_CALI, TWO_POINTS, FIVE_POINTS, NINE_POINTS.
                FOUR_POINTS is deprecated and will be treated as FIVE_POINTS.
                Default is TWO_POINTS.

        Kappa Angle Verification:
            `enable_kappa_verification` (int): Verification of the kappa angle after calibration.
                Default is 1 (enabled). When this value is 0, the verification of the kappa
                angle after calibration is disabled, suitable for users with strabismus.

        Debug Settings:
            - `enable_debug_logging` (int): Toggle for enabling debug logging. Disabled by default (0).
            - `log_directory` (str): Directory path for storing debug logs.

        Calibration Instructions:
            - `instruction_face_far` (str): Instruction when the face is too close.
            - `instruction_face_near` (str): Instruction when the face is too far.
            - `instruction_head_center` (str): Instruction to align the head to the center of the frame.
            - `instruction_enter_calibration` (str): Instruction for entering calibration.
            - `instruction_hands_free_calibration` (str): Instruction for hands-free calibration.

        Validation Instructions:
            - `instruction_enter_validation` (str): Instruction for entering validation.

        Validation Legends:
            - `legend_target` (str): Legend for target points.
            - `legend_left_eye` (str): Legend for left eye gaze.
            - `legend_right_eye` (str): Legend for right eye gaze.
            - `instruction_calibration_over` (str): Instruction for continuing after validation.
            - `instruction_recalibration` (str): Instruction for initiating recalibration.
            - `show_validation_gaze_cursor` (bool): When True, a live gaze (x, y) cursor
                is drawn over each validation target for each active eye. Default is True.

        Calibration Previewing:
            - `face_previewing` (int): Whether show calibration previewing,default is 1.

        Active Eye:
            - `active_eye` (str): Which one or two eyes you want to track.`

        Simulation mode:
            - `simulation_mode` (bool): Switch of simulation mode. If true, use your mouse to replace the eye position.
                Default is false.

        Manual Calibration:
            - `manual_calibration` (bool): When True, each calibration and validation target starts
                sampling as soon as it appears. After the participant has looked at it, the operator
                presses Space/Enter (or left-clicks) to confirm and advance immediately. Backspace
                steps back or restarts the current target, and R restarts calibration.
                Default is False.

        LabStreamingLayer (LSL) Settings:
            - `enable_lsl` (bool): Enable real-time streaming to LabStreamingLayer. Default is False.
            - `lsl_gaze_stream_name` (str): Name of the continuous gaze stream in LSL. Default is "Pupilio_Gaze".
            - `lsl_marker_stream_name` (str): Name of the discrete marker/event stream in LSL. Default is "Pupilio_Markers".
            - `lsl_stream_mode` (str): Gaze stream mode, either "standard" (12 channels) or "full" (39 channels). Default is "standard".
    """

    def __init__(self):
        # Get the absolute path of the current file's directory
        self._current_dir = os.path.abspath(os.path.dirname(__file__))

        # Default calibration instructions in English
        self._lang = "en-US"

        # Filter hyperparameters
        self.look_ahead: int = 2  # Look-ahead steps for predicting target position

        # Calibration resource file paths
        # calibration instruction wav file
        self.calibration_instruction_sound_path = os.path.join(
            self._current_dir,
            "asset",
            "calibration_instruction.wav")  # Path to the calibration instruction wav file

        # Sound file for target beep during calibration
        self.cali_target_beep = os.path.join(
            self._current_dir,
            "asset",
            "beep.wav")  # Path to the calibration target beep sound

        # Calibration face images
        self.cali_frowning_face_img = os.path.join(
            self._current_dir,
            "asset",
            "frowning-face.png")  # Path to frowning face image

        self.cali_smiling_face_img = os.path.join(
            self._current_dir,
            "asset",
            "smiling-face.png")  # Path to smiling face image

        # Calibration target image
        self.cali_target_img = os.path.join(
            self._current_dir,
            "asset",
            "windmill.png")  # Path to windmill image used as calibration target

        # Calibration target image size limits
        self.cali_target_img_maximum_size = 60  # Maximum size of the calibration target image
        self.cali_target_img_minimum_size = 30  # Minimum size of the calibration target image

        # Calibration target animation frequency
        self.cali_target_animation_frequency = 3  # Frequency of the calibration target animation (in Hz)

        # Calibration mode (0, 2, 5, or 9; 4 is deprecated -> 5), 0 = NO_CALI, skip calibration.
        # Assigning cali_mode also populates all instruction_* and legend_* attributes
        # for the default language (self._lang = "en-US").
        self.cali_mode = CalibrationMode.TWO_POINTS

        # Optional path to a saved DeepGaze 2.4.7+ calibration parameter file (e.g. cali.bin)
        # If set and the file exists, Pupilio will load it before init to skip recalibration.
        self.cali_param_path = None

        # Verification of the kappa angle after calibration. Default is 1 (enabled).
        # When this value is 0, the verification of the kappa angle after calibration
        # is disabled, allowing calibration for users with strabismus.
        self.enable_kappa_verification = 1

        # calibration listener
        self.calibration_listener: CalibrationListener = CalibrationListener()

        # save validation result
        self.enable_validation_result_saving = 1

        # show a live gaze (x, y) cursor during validation targets (0=no, 1=yes)
        self.show_validation_gaze_cursor = 1

        # debug parameters
        self.enable_debug_logging = 0
        self.log_directory = str(Path.home().absolute() / "Pupilio" / "native_log")

        # show preview? 0=no, 1=yes
        self.face_previewing = 1

        self.active_eye = ActiveEye.BINO_EYE

        self._simulation_mode = False
        self._manual_calibration = False

        # 0 means "auto-select the highest supported rate at init time" — see
        # Pupilio.__init__ in core.py, which resolves it against HARDWARE_RATES.
        self._sampling_rate = 0

        # LabStreamingLayer (LSL) settings
        self.enable_lsl: bool = False
        self.lsl_gaze_stream_name: str = "Pupilio_Gaze"
        self.lsl_marker_stream_name: str = "Pupilio_Markers"
        self._lsl_stream_mode: str = "standard"

    @property
    def sampling_rate(self):
        return self._sampling_rate

    @sampling_rate.setter
    def sampling_rate(self, sampling_rate):
        # Reject bool explicitly — True/False are ints in Python.
        if isinstance(sampling_rate, bool) or not isinstance(sampling_rate, int):
            raise TypeError(
                "sampling_rate must be an int: 0 for auto-select, "
                "or one of [200, 400]."
            )

        if sampling_rate == 0:
            # Auto-select; core.py resolves this against HARDWARE_RATES.
            self._sampling_rate = 0
            return

        if sampling_rate not in (200, 400):
            raise ValueError(
                f"sampling_rate must be 0 (auto) or one of [200, 400], "
                f"got {sampling_rate}."
            )
        self._sampling_rate = sampling_rate

    @property
    def cali_mode(self):
        return self._cali_mode

    @cali_mode.setter
    def cali_mode(self, mode):
        # Reject bool before the ActiveEnum / int checks so True doesn't fall
        # through to `mode == 1`.
        if isinstance(mode, bool):
            raise TypeError("cali_mode must not be a bool.")

        if isinstance(mode, CalibrationMode):
            if mode == CalibrationMode.FOUR_POINTS:
                warnings.warn(
                    "4-point calibration is deprecated. Using 5-point calibration instead.",
                    DeprecationWarning,
                    stacklevel=2,
                )
                self._cali_mode = CalibrationMode.FIVE_POINTS
            else:
                self._cali_mode = mode
        elif mode == 0:
            self._cali_mode = CalibrationMode.NO_CALI
        elif mode == 2:
            self._cali_mode = CalibrationMode.TWO_POINTS
        elif mode == 4:
            warnings.warn(
                "4-point calibration is deprecated. Using 5-point calibration instead.",
                DeprecationWarning,
                stacklevel=2,
            )
            self._cali_mode = CalibrationMode.FIVE_POINTS
        elif mode == 5:
            self._cali_mode = CalibrationMode.FIVE_POINTS
        elif mode == 9:
            self._cali_mode = CalibrationMode.NINE_POINTS
        else:
            raise ValueError(
                "Invalid calibration mode. Must be 0, 2, 5, 9, "
                "or a CalibrationMode instance. "
                "(4 is deprecated and will be treated as 5.)"
            )

        # Update instructions when mode changes
        self.instruction_language(self._lang)  # Re-generate instructions with new mode

    @property
    def active_eye(self):
        return self._active_eye

    @active_eye.setter
    def active_eye(self, mode):
        # Reject bool — True == 1 in Python and would otherwise select the right eye.
        if isinstance(mode, bool):
            raise TypeError("active_eye must not be a bool.")

        if isinstance(mode, ActiveEye):
            self._active_eye = mode
        elif mode == -1:
            self._active_eye = ActiveEye.LEFT_EYE
        elif mode == 1:
            self._active_eye = ActiveEye.RIGHT_EYE
        elif mode == "left":
            self._active_eye = ActiveEye.LEFT_EYE
        elif mode == "right":
            self._active_eye = ActiveEye.RIGHT_EYE
        elif mode == 0:
            self._active_eye = ActiveEye.BINO_EYE
        elif mode == "bino":
            self._active_eye = ActiveEye.BINO_EYE
        else:
            raise ValueError(
                "Invalid tracking mode. Must be 0 (bino), -1 (left eye), "
                "1 (right eye), left, right, or bino."
            )

    @property
    def simulation_mode(self):
        return self._simulation_mode

    @simulation_mode.setter
    def simulation_mode(self, value):
        if isinstance(value, bool):
            coerced = value
        elif isinstance(value, int) and value in (0, 1):
            coerced = bool(value)  # tolerate 0/1 as documented
        else:
            raise TypeError(
                f"simulation_mode must be a bool or 0/1, "
                f"got {type(value).__name__}"
            )
        self._simulation_mode = coerced

    @property
    def manual_calibration(self):
        return self._manual_calibration

    @manual_calibration.setter
    def manual_calibration(self, value):
        if isinstance(value, bool):
            coerced = value
        elif isinstance(value, int) and value in (0, 1):
            coerced = bool(value)
        else:
            raise TypeError(
                f"manual_calibration must be a bool or 0/1, "
                f"got {type(value).__name__}"
            )
        self._manual_calibration = coerced

    @property
    def lsl_stream_mode(self) -> str:
        """Mode of the LSL gaze stream: 'standard' (12 channels) or 'full' (39 channels)."""
        return self._lsl_stream_mode

    @lsl_stream_mode.setter
    def lsl_stream_mode(self, mode: str):
        if not isinstance(mode, str):
            raise TypeError("lsl_stream_mode must be a string ('standard' or 'full').")
        mode = mode.lower()
        if mode not in ("standard", "full"):
            raise ValueError(
                f"Invalid lsl_stream_mode '{mode}'. Supported modes are "
                f"'standard' (12 channels) and 'full' (39 channels)."
            )
        self._lsl_stream_mode = mode

    def instruction_language(self, lang='zh-CN'):
        """
        Update the instructions and legends based on the specified language.

        Language codes are matched by prefix, so regional variants such as ``en-GB``,
        ``fr-CA``, or ``es-MX`` are accepted alongside the canonical forms.

        Args:
            lang (str): The language to update to. Supported prefixes are:
                - 'zh-CN', 'zh-SG': Simplified Chinese
                - 'zh-HK', 'zh-TW', 'zh-MO': Traditional Chinese
                - 'en-*': English
                - 'fr-*': French
                - 'es-*': Spanish
                - 'jp-*' or 'ja-*': Japanese
                - 'ko-*': Korean

        Raises:
            ValueError: If an unsupported language is specified. ``self._lang`` is not
                modified in that case, so the previous language stays in effect.
        """
        # Resolve the handler first so an invalid lang doesn't leave _lang pointing
        # at a code we don't support.
        if not isinstance(lang, str):
            raise ValueError(f"Unsupported language: {lang!r}")

        lang_lower = lang.lower()
        if lang_lower in ('zh', 'zh-cn', 'zh-sg'):
            handler = self.simplified_chinese
        elif lang_lower in ('zh-hk', 'zh-tw', 'zh-mo'):
            handler = self.traditional_chinese
        elif lang_lower.startswith('en'):
            handler = self.english
        elif lang_lower.startswith('fr'):
            handler = self.french
        elif lang_lower.startswith('es'):
            handler = self.spanish
        elif lang_lower.startswith('jp') or lang_lower.startswith('ja'):
            handler = self.japanese
        elif lang_lower.startswith('ko'):
            handler = self.korean
        else:
            raise ValueError(f"Unsupported language: {lang}")

        self._lang = lang
        handler()

    def simplified_chinese(self):
        """
        Update all instructions and legends to Simplified Chinese.
        """
        # Calibration preview instructions
        self.instruction_face_far = "请后移一些"
        self.instruction_face_near = "请靠近一些"
        self.instruction_head_center = "请将头移动到方框中央"

        # Calibration entry instructions
        points = {2: "两", 5: "五", 9: "九"}.get(self.cali_mode, "几")
        self.instruction_enter_calibration = f"屏幕上会出现{points}个点，请依次注视这些点\n" \
                                             "按回车键或鼠标左键(或触击屏幕)开始校准"
        self.instruction_manual_calibration = (
            f"屏幕上会依次出现{points}个点，请注视目标点\n"
            "目标出现后会自动采集数据，注视后请按空格/回车/左键确认\n"
            "确认后切换到下一点（退格键回退，R键重校）\n"
            "按回车键或鼠标左键开始手动校准"
        )

        self.instruction_hands_free_calibration = (
            "倒计时结束后屏幕上会出现几个点，请依次注视这些点"
        )

        # Validation entry instructions
        self.instruction_enter_validation = (
            "屏幕上会出现五个点，请依次注视这些点\n"
            "按回车键或鼠标左键(或触击屏幕)开始验证"
        )
        self.instruction_manual_validation = (
            "屏幕上会依次出现五个验证点，请注视目标点\n"
            "目标出现后会自动采集数据，注视后请按空格/回车/左键确认\n"
            "确认后切换到下一点（退格键回退，R键重校）\n"
            "按回车键或鼠标左键开始手动验证"
        )

        # Validation result legends
        self.legend_target = "目标点"
        self.legend_left_eye = "左眼注视点"
        self.legend_right_eye = "右眼注视点"
        self.instruction_calibration_over = (
            "按\"回车键\"或鼠标左键(触击屏幕)继续"
        )
        self.instruction_recalibration = (
            "按\"R\"键或鼠标右键(长按屏幕)重新校准"
        )
        self.instruction_calibration_failed = (
            "校准结果未达到精度要求。"
        )

    def english(self):
        """
        Update all instructions and legends to English.

        The calibration prompt names the number of targets, so it follows the current
        ``cali_mode``.
        """
        # Calibration preview instructions
        self.instruction_face_far = "Move farther back"
        self.instruction_face_near = "Move closer"
        self.instruction_head_center = "Move your head to the center of the box"

        # Calibration entry instructions
        points = {2: "Two", 5: "Five", 9: "Nine"}.get(self.cali_mode, "Several")
        self.instruction_enter_calibration = f"{points} points will appear on screen, please look at them in sequence\n" \
                                             "Press Enter or left-click the mouse (or touch the screen) to start calibration"
        self.instruction_manual_calibration = (
            f"{points} points will appear one by one. Please look at the target.\n"
            "Sampling starts automatically when the target appears. After you look\n"
            "at the point, press Space/Enter/Click to confirm and continue\n"
            "(BackSpace: back, R: restart).\n"
            "Press Enter or left-click to start manual calibration."
        )

        self.instruction_hands_free_calibration = (
            "Following the countdown, several points will appear on screen, please look at them in sequence"
        )

        # Validation entry instructions
        self.instruction_enter_validation = (
            "Five points will appear on screen, please look at them in sequence\n"
            "Press Enter or left-click the mouse (or touch the screen) to start validation."
        )
        self.instruction_manual_validation = (
            "Five validation points will appear one by one. Please look at the target.\n"
            "Sampling starts automatically when the target appears. After you look\n"
            "at the point, press Space/Enter/Click to confirm and continue\n"
            "(BackSpace: back, R: restart).\n"
            "Press Enter or left-click to start manual validation."
        )

        # Validation result legends
        self.legend_target = "Target"
        self.legend_left_eye = "Left Eye Gaze"
        self.legend_right_eye = "Right Eye Gaze"
        self.instruction_calibration_over = (
            "Press \"Enter\" or left-click (click the screen) to continue."
        )
        self.instruction_recalibration = (
            "Press \"R\" or right-click (long press the screen) to recalibrate."
        )
        self.instruction_calibration_failed = (
            "Calibration did not meet the accuracy requirement."
        )

    def french(self):
        """
        Update all instructions and legends to French.

        The calibration prompt names the number of targets, so it follows the current
        ``cali_mode``.
        """
        # Calibration preview instructions
        self.instruction_face_far = "Veuillez vous éloigner"
        self.instruction_face_near = "Veuillez vous rapprocher"
        self.instruction_head_center = "Veuillez centrer votre tête dans l'image"

        # Calibration entry instructions
        points = {2: "Deux", 5: "Cinq", 9: "Neuf"}.get(self.cali_mode, "Plusieurs")
        self.instruction_enter_calibration = f"{points} points apparaîtront à l'écran, veuillez les regarder dans l'ordre\n" \
                                             "Appuyez sur Entrée ou cliquez à gauche (cliquez sur l'écran) pour commencer l'étalonnage"
        self.instruction_manual_calibration = (
            f"{points} points apparaîtront un par un. Regardez le point cible.\n"
            "L'acquisition démarre dès que le point apparaît. Après l'avoir regardé,\n"
            "appuyez sur Espace/Entrée/Clic pour confirmer et passer au suivant\n"
            "(Retour arrière: revenir, R: recommencer).\n"
            "Appuyez sur Entrée ou cliquez à gauche pour commencer l'étalonnage manuel."
        )

        self.instruction_hands_free_calibration = (
            "Après le compte à rebours, plusieurs points apparaîtront à l'écran, veuillez les regarder dans l'ordre."
        )

        # Validation entry instructions
        self.instruction_enter_validation = (
            "Cinq points apparaîtront à l'écran, veuillez les regarder.\n"
            "Appuyez sur Entrée ou cliquez sur l'écran (ou cliquez à gauche) pour commencer la validation."
        )
        self.instruction_manual_validation = (
            "Cinq points de validation apparaîtront un par un. Regardez la cible.\n"
            "L'acquisition démarre dès que le point apparaît. Après l'avoir regardé,\n"
            "appuyez sur Espace/Entrée/Clic pour confirmer et passer au suivant\n"
            "(Retour arrière: revenir, R: recommencer).\n"
            "Appuyez sur Entrée ou cliquez à gauche pour commencer la validation manuelle."
        )

        # Validation result legends
        self.legend_target = "Point cible"
        self.legend_left_eye = "Point de focus œil gauche"
        self.legend_right_eye = "Point de focus œil droit"
        self.instruction_calibration_over = (
            "Appuyez sur \"Entrée\" ou cliquez à gauche (cliquez sur l'écran) pour continuer."
        )
        self.instruction_recalibration = (
            "Appuyez sur \"R\" ou cliquez à droite (maintenez l'écran) pour recalibrer."
        )
        self.instruction_calibration_failed = (
            "L'étalonnage n'a pas atteint la précision requise."
        )

    def spanish(self):
        """
        Update all instructions and legends to Spanish.

        The calibration prompt names the number of targets, so it follows the current
        ``cali_mode``.
        """
        # Calibration preview instructions
        self.instruction_face_far = "Por favor, retroceda"
        self.instruction_face_near = "Por favor, acérquese"
        self.instruction_head_center = "Por favor, centre su cabeza en la pantalla"

        # Calibration entry instructions
        points = {2: "dos", 5: "cinco", 9: "nueve"}.get(self.cali_mode, "varios")
        self.instruction_enter_calibration = \
            (f"Aparecerán {points} puntos en la pantalla, por favor mírelos en orden\n"
             "Presione Enter o haga clic con el botón izquierdo "
             "(haga clic en la pantalla) para comenzar la calibración")
        self.instruction_manual_calibration = (
            f"Aparecerán {points} puntos uno por uno. Mire el objetivo.\n"
            "La captura comienza en cuanto aparece el punto. Después de mirarlo,\n"
            "presione Espacio/Enter/Clic para confirmar y pasar al siguiente\n"
            "(Retroceso: volver, R: reiniciar).\n"
            "Presione Enter o haga clic izquierdo para iniciar la calibración manual."
        )

        self.instruction_hands_free_calibration = (
            "Después de la cuenta regresiva, aparecerán varios puntos en la pantalla, por favor mírelos en orden."
        )

        # Validation entry instructions
        self.instruction_enter_validation = (
            "Aparecerán cinco puntos en la pantalla, por favor mírelos.\n"
            "Presione Enter o haga clic en la pantalla (o haga clic con el botón izquierdo) para comenzar la validación."
        )
        self.instruction_manual_validation = (
            "Aparecerán cinco puntos de validación uno por uno. Mire el objetivo.\n"
            "La captura comienza en cuanto aparece el punto. Después de mirarlo,\n"
            "presione Espacio/Enter/Clic para confirmar y pasar al siguiente\n"
            "(Retroceso: volver, R: reiniciar).\n"
            "Presione Enter o haga clic izquierdo para iniciar la validación manual."
        )

        # Validation result legends
        self.legend_target = "Punto objetivo"
        self.legend_left_eye = "Punto de enfoque ojo izquierdo"
        self.legend_right_eye = "Punto de enfoque ojo derecho"
        self.instruction_calibration_over = (
            "Presione \"Enter\" o haga clic con el botón \nizquierdo (haga clic en la pantalla) para continuar."
        )
        self.instruction_recalibration = (
            "Presione \"R\" o haga clic con el botón derecho \n(mantenga presionada la pantalla) para recalibrar."
        )
        self.instruction_calibration_failed = (
            "La calibración no alcanzó la precisión requerida."
        )

    def traditional_chinese(self):
        """
        Update all instructions and legends to Traditional Chinese.

        The calibration prompt names the number of targets, so it follows the current
        ``cali_mode``.
        """
        # Calibration preview instructions
        self.instruction_face_far = "請後移一些"
        self.instruction_face_near = "請靠近一些"
        self.instruction_head_center = "請將頭移到畫面中央"

        # Calibration entry instructions
        points = {2: "兩", 5: "五", 9: "九"}.get(self.cali_mode, "幾")
        self.instruction_enter_calibration = f"畫面上會出現{points}個點，請按順序注視這些點\n" \
                                             "按下回車鍵或鼠標左鍵(點擊螢幕)開始校準"
        self.instruction_manual_calibration = (
            f"畫面上會依次出現{points}個點，請注視目標點\n"
            "目標出現後會自動採集資料，注視後請按空格/回車/左鍵確認\n"
            "確認後切換到下一點（退格鍵回退，R鍵重校）\n"
            "按下回車鍵或鼠標左鍵開始手動校準"
        )

        self.instruction_hands_free_calibration = (
            "倒數計時後畫面會顯示幾個點，請按順序注視這些點。"
        )

        # Validation entry instructions
        self.instruction_enter_validation = (
            "畫面上會出現五個點，請注視這些點。\n"
            "按下回車鍵或點擊螢幕（或者鼠標左鍵）開始驗證。"
        )
        self.instruction_manual_validation = (
            "畫面上會依次出現五個驗證點，請注視目標點\n"
            "目標出現後會自動採集資料，注視後請按空格/回車/左鍵確認\n"
            "確認後切換到下一點（退格鍵回退，R鍵重校）\n"
            "按下回車鍵或鼠標左鍵開始手動驗證"
        )

        # Validation result legends
        self.legend_target = "目標點"
        self.legend_left_eye = "左眼注視點"
        self.legend_right_eye = "右眼注視點"
        self.instruction_calibration_over = (
            "按下\"回車鍵\"或鼠標左鍵(點擊螢幕)繼續。"
        )
        self.instruction_recalibration = (
            "按下\"R\"鍵或鼠標右鍵(長按螢幕)重新校準。"
        )
        self.instruction_calibration_failed = (
            "校準結果未達到精度要求。"
        )

    def japanese(self):
        """
        Update all instructions and legends to Japanese.

        The calibration prompt names the number of targets, so it follows the current
        ``cali_mode``.
        """
        # Calibration preview instructions
        self.instruction_face_far = "もっと後ろに移動してください"
        self.instruction_face_near = "もっと近づいてください"
        self.instruction_head_center = "画面の中央に頭を移動してください"

        # Calibration entry instructions
        points = {2: "2", 5: "5", 9: "9"}.get(self.cali_mode, "いくつか")
        self.instruction_enter_calibration = f"画面に{points}つの点が表示されますので、その順番で注視してください\n" \
                                             "Enterキーまたは左クリック（画面をクリック）でキャリブレーションを開始します"
        self.instruction_manual_calibration = (
            f"画面に{points}つの点が順番に表示されます。目標点を注視してください\n"
            "点が表示されると自動的にデータの取得を開始します。注視した後に\n"
            "Space/Enter/左クリックで確認すると次の点に切り替わります\n"
            "（BackSpaceで戻る、Rキーでやり直し）\n"
            "Enterキーまたは左クリックで手動キャリブレーションを開始します"
        )
        self.instruction_hands_free_calibration = (
            "カウントダウン後、画面にいくつかの点が表示されますので、その順番で注視してください。"
        )

        # Validation entry instructions
        self.instruction_enter_validation = (
            "画面に5つの点が表示されますので、それらを注視してください。\n"
            "Enterキーまたは左クリック（画面をクリック）で検証を開始します。"
        )
        self.instruction_manual_validation = (
            "画面に5つの検証点が順番に表示されます。目標点を注視してください\n"
            "点が表示されると自動的にデータの取得を開始します。注視した後に\n"
            "Space/Enter/左クリックで確認すると次の点に切り替わります\n"
            "（BackSpaceで戻る、Rキーでやり直し）\n"
            "Enterキーまたは左クリックで手動検証を開始します"
        )

        # Validation result legends
        self.legend_target = "ターゲットポイント"
        self.legend_left_eye = "左目の注視点"
        self.legend_right_eye = "右目の注視点"
        self.instruction_calibration_over = (
            "「Enterキー」または左クリック（画面をクリック）で続行します。"
        )
        self.instruction_recalibration = (
            "「R」キーまたは右クリック（画面を長押し）で再キャリブレーションします。"
        )
        self.instruction_calibration_failed = (
            "キャリブレーションが精度要件を満たしませんでした。"
        )

    def korean(self):
        """
        Update all instructions and legends to Korean.

        The calibration prompt names the number of targets, so it follows the current
        ``cali_mode``.
        """
        # Calibration preview instructions
        self.instruction_face_far = "조금 더 뒤로 가주세요"
        self.instruction_face_near = "조금 더 가까이 가세요"
        self.instruction_head_center = "화면 중앙에 머리를 위치시켜 주세요"

        # Calibration entry instructions
        points = {2: "두", 5: "다섯", 9: "아홉"}.get(self.cali_mode, "여러")
        self.instruction_enter_calibration = f"화면에 {points} 개의 점이 나타나면 순서대로 주시하세요\n" \
                                             "Enter 키 또는 왼쪽 클릭(화면 클릭)으로 교정 시작"
        self.instruction_manual_calibration = (
            f"화면에 {points} 개의 점이 하나씩 나타납니다. 목표 점을 주시하세요.\n"
            "점이 나타나면 자동으로 데이터를 수집합니다. 주시한 후\n"
            "Space/Enter/클릭으로 확인하면 다음 점으로 넘어갑니다\n"
            "(BackSpace: 이전 점, R: 다시 시작)\n"
            "Enter 키 또는 왼쪽 클릭으로 수동 교정을 시작합니다."
        )

        self.instruction_hands_free_calibration = (
            "카운트다운 후 화면에 여러 점이 나타납니다. 순서대로 주시해주세요."
        )

        # Validation entry instructions
        self.instruction_enter_validation = (
            "화면에 다섯 개의 점이 나타납니다. 그 점들을 주시해주세요.\n"
            "Enter 키 또는 왼쪽 클릭(화면 클릭)으로 검증을 시작합니다."
        )
        self.instruction_manual_validation = (
            "화면에 다섯 개의 검증 점이 하나씩 나타납니다. 목표 점을 주시하세요.\n"
            "점이 나타나면 자동으로 데이터를 수집합니다. 주시한 후\n"
            "Space/Enter/클릭으로 확인하면 다음 점으로 넘어갑니다\n"
            "(BackSpace: 이전 점, R: 다시 시작)\n"
            "Enter 키 또는 왼쪽 클릭으로 수동 검증을 시작합니다."
        )

        # Validation result legends
        self.legend_target = "목표 점"
        self.legend_left_eye = "왼쪽 눈 주시점"
        self.legend_right_eye = "오른쪽 눈 주시점"
        self.instruction_calibration_over = (
            "「Enter 키」 또는 왼쪽 클릭(화면 클릭)으로 계속 진행합니다."
        )
        self.instruction_recalibration = (
            "「R」 키 또는 오른쪽 클릭(화면 길게 누르기)으로 재교정합니다."
        )
        self.instruction_calibration_failed = (
            "보정 결과가 정확도 요건을 충족하지 못했습니다."
        )
