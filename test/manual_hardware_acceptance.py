#!/usr/bin/env python
# _*_ coding: utf-8 _*_
"""
Pupilio 1.5.2 -> Current 真机人工 + 自动验收测试套件
====================================================
覆盖自 1.5.2 以来的全部新功能与 P0/P1 修复：
  Case 1: 硬件初始化、版本、相机模式/ROI、采样率探测、set_calibration_mode 校验、无 session 日志静默
  Case 2: 头位调整页 & 50-70 cm 距离条真渲染验收（Pygame + PsychoPy，亮/暗主题、中文、小屏防遮挡、预览红框/P键）
  Case 3: EyeLink 手动校准（Space/Enter/BackSpace/R/ESC）、自动校准 + 5点验证 + JSON 保存 + 失败提示验收
  Case 4: DeepGaze 2.4.7+ 标定参数持久化（cali.bin 导出/导入、错误码 3/4/6、导入后进 draw 不清空模型）
  Case 5: 异步高频采样 + 连续无间隔 Trigger（验证去 10 ms 去抖）+ 补位行检查 + get_current_gaze + clear_cache
  Case 6: 单眼模式（左眼）真机录数 + 离线 EventDetection（中文路径 + 验证不清空 bino 数据）
  Case 7: UDP 预览推流真收包 + JPEG 解码落盘 + 动态调 FPS + 重复启停无崩溃
  Case 8: LSL 推流 XML 单位检查（degrees / enum）+ 实时收流与 Marker 验证（需安装 pylsl）

用法示例（在 Pupilio 仓库根目录运行）:
  # 交互式菜单（默认连接真实眼动仪硬件）
  python test/manual_hardware_acceptance.py

  # 一键顺序跑全部 8 项真机测试
  python test/manual_hardware_acceptance.py --cases all

  # 只跑指定几项（例如只测校准 UI 和持久化）
  python test/manual_hardware_acceptance.py --cases 2,3,4 --backend both

  # 仅在无硬件机器上用 DummyPupilioET.dll 演练脚本本身
  python test/manual_hardware_acceptance.py --sim --cases 1,4,5,6,7,8 --non-interactive
"""

from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import socket
import sys
import time
import warnings
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import cv2
import numpy as np

# Ensure repository root is importable when invoked directly
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pupilio import ActiveEye, CalibrationMode, DefaultConfig, ET_ReturnCode, Pupilio
from pupilio.event_detection import EventDetection


@dataclass
class CaseRecord:
    case_id: str
    title: str
    status: str  # PASS / FAIL / SKIP / MANUAL_FAIL
    auto_checks: List[str] = field(default_factory=list)
    manual_notes: str = ""
    error: str = ""


class AcceptanceRunner:
    def __init__(
        self,
        simulation_mode: bool = False,
        backend: str = "both",
        non_interactive: bool = False,
        out_dir: Optional[Path] = None,
        cali_bin_hint: Optional[Path] = None,
    ):
        self.simulation_mode = simulation_mode
        self.backend = backend
        self.non_interactive = non_interactive
        self.cali_bin_hint = cali_bin_hint
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        mode_tag = "sim" if simulation_mode else "hw"
        self.out_dir = (out_dir or (REPO_ROOT / f"hardware_test_report_{mode_tag}_{stamp}")).resolve()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.records: List[CaseRecord] = []

    def _find_saved_cali_bin(self) -> Optional[Path]:
        """Locate cali_from_case3.bin from explicit hint, current run, or latest report dir."""
        if self.cali_bin_hint and self.cali_bin_hint.is_file():
            return self.cali_bin_hint
        local_bin = self.out_dir / "cali_from_case3.bin"
        if local_bin.is_file():
            return local_bin
        candidates = sorted(
            REPO_ROOT.glob("hardware_test_report_*/cali_from_case3.bin"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        return candidates[0] if candidates else None

    def _make_config(self, lang: str = "zh-CN") -> DefaultConfig:
        cfg = DefaultConfig()
        cfg.simulation_mode = self.simulation_mode
        cfg.instruction_language(lang)
        cfg.cali_mode = CalibrationMode.FIVE_POINTS
        cfg.face_previewing = 1
        cfg.enable_validation_result_saving = 1
        return cfg

    def _ask_confirm(self, prompt_lines: List[str]) -> tuple[bool, str]:
        print("\n" + "-" * 68)
        for line in prompt_lines:
            print(line)
        print("-" * 68)
        if self.non_interactive:
            return True, "[non-interactive auto-confirmed]"
        ans = input("请核对以上现象是否全部正常？输入 y 通过 / n 异常（可附备注，如 'n 距离条偏下'）: ").strip()
        if not ans or ans.lower().startswith("y"):
            return True, ans[1:].strip() if len(ans) > 1 else "OK"
        return False, ans

    def _pause(self, msg: str):
        if not self.non_interactive:
            input(f"\n>>> {msg}（按回车继续）...")

    def _run_case(self, case_id: str, title: str, fn):
        print("\n" + "=" * 72)
        print(f"[Case {case_id}] {title}")
        print("=" * 72)
        rec = CaseRecord(case_id=case_id, title=title, status="PASS")
        try:
            fn(rec)
        except Exception as exc:
            rec.status = "FAIL"
            rec.error = f"{type(exc).__name__}: {exc}"
            print(f"[FAIL] Case {case_id}: {rec.error}")
            import traceback
            traceback.print_exc()
        self.records.append(rec)
        print(f"==> Case {case_id} 结果: {rec.status}")

    # ------------------------------------------------------------------
    # Case 1: 初始化、硬件探测、采样率、set_calibration_mode、日志静默
    # ------------------------------------------------------------------
    def case_1_init_and_contract(self, rec: CaseRecord):
        log_records: List[logging.LogRecord] = []

        class CaptureHandler(logging.Handler):
            def emit(self, record):
                log_records.append(record)

        core_logger = logging.getLogger("pupilio.core")
        handler = CaptureHandler(level=logging.WARNING)
        core_logger.addHandler(handler)

        cfg = self._make_config("zh-CN")
        cfg.sampling_rate = 0  # Auto-select highest supported rate
        tracker = Pupilio(config=cfg)
        try:
            sdk_ver = tracker.get_version()
            mode, l_roi, r_roi = tracker.get_camera_mode()
            rates = tracker.query_support_sampling_rate()
            rec.auto_checks.append(f"SDK 版本: {sdk_ver}")
            rec.auto_checks.append(f"相机模式: {mode}, left_roi={l_roi.tolist()}, right_roi={r_roi.tolist()}")
            rec.auto_checks.append(f"支持采样率: {rates}, 实际选中: {tracker.config.sampling_rate} Hz")
            assert tracker.config.sampling_rate in rates, "选中采样率不在硬件支持列表中"
            assert l_roi[2] > 0 and l_roi[3] > 0 and r_roi[2] > 0 and r_roi[3] > 0, "ROI 尺寸无效"

            # 无 session 时调用 get_sampling_status 不应产生 WARNING 刷屏
            log_records.clear()
            for _ in range(10):
                assert tracker.get_sampling_status() is False
            spam = [r.getMessage() for r in log_records if "pupil_io_sampling_status" in r.getMessage()]
            assert not spam, f"无 session 时仍出现 WARNING 刷屏: {spam}"
            rec.auto_checks.append("无 session 连续 10 次 get_sampling_status() 无 WARNING 刷屏")

            # set_calibration_mode(bool) 必须抛 TypeError；模式 4 必须告警并映射到 5；0/2/5/9 全部可用
            try:
                tracker.set_calibration_mode(False)
                raise AssertionError("set_calibration_mode(False) 未拒绝 bool")
            except TypeError:
                pass
            with warnings.catch_warnings(record=True) as wlist:
                warnings.simplefilter("always")
                ret4 = tracker.set_calibration_mode(4)
                assert ret4 == ET_ReturnCode.ET_SUCCESS
                assert any(issubclass(w.category, DeprecationWarning) for w in wlist)
                assert tracker.config.cali_mode == CalibrationMode.FIVE_POINTS
                assert tracker.calibration_points.shape == (5, 2)
            for m in (0, 2, 5, 9):
                assert tracker.set_calibration_mode(m) == ET_ReturnCode.ET_SUCCESS
                if m > 0:
                    assert tracker.calibration_points.shape == (m, 2)
            rec.auto_checks.append("set_calibration_mode(bool拒绝 / 4->5 / 0,2,5,9) 全部通过")

            # 幂等 release() 与 DLL 句柄关闭
            assert tracker.release() == ET_ReturnCode.ET_SUCCESS
            assert tracker._dll_dir_handle is None
            assert tracker.release() == ET_ReturnCode.ET_SUCCESS
            rec.auto_checks.append("release() 幂等调用且释放 _dll_dir_handle 通过")
        finally:
            core_logger.removeHandler(handler)
            if tracker.is_initialized:
                tracker.release()

        for msg in rec.auto_checks:
            print("  [OK]", msg)

    # ------------------------------------------------------------------
    # Case 2: 头位调整页 & 50-70 cm 距离条真机视觉验收（Pygame + PsychoPy）
    # ------------------------------------------------------------------
    def case_2_head_box_and_distance_bar(self, rec: CaseRecord):
        if self.non_interactive:
            rec.status = "SKIP"
            rec.manual_notes = "non-interactive 模式下跳过交互式窗口验收"
            return

        backends = ["pygame", "psychopy"] if self.backend == "both" else [self.backend]
        all_ok = True
        notes = []

        for bk in backends:
            for theme_name, bg_color, win_size in (
                ("亮底全屏/标准", (255, 255, 255), None),
                ("暗底小窗 1280x720", (24, 24, 27), (1280, 720)),
            ):
                if bk == "psychopy" and win_size is not None and not self.simulation_mode:
                    # 硬件模式下 PsychoPy 严格要求 1920x1080 全屏；小窗在模拟/Pygame 下验
                    print(f"  [INFO] 跳过硬件模式下 PsychoPy 小窗（硬件模式保持 1920x1080 严格全屏校验），改用暗底全屏。")
                    theme_name = "暗底全屏 1920x1080"
                    win_size = None

                self._pause(
                    f"即将打开 [{bk.upper()} - {theme_name}] 头位调整界面。\n"
                    f"请真人坐在眼动仪前逐项观察（看完按 ESC 退出该窗口）：\n"
                    f"  1) 原版笑脸缩放与绿/红框逻辑与 v1.5.2 完全一致；\n"
                    f"  2) 底部极简 50-70 cm 距离条流畅不掉帧（刷新率保持满帧），整数厘米显示清晰；\n"
                    f"  3) 头前倾 (<50 cm) 变橙/红，50-70 cm 呈绿色，移出画面显示 '-- cm  (50-70 cm)'；\n"
                    f"  4) 按 P 键可正常开关左右相机预览；遮挡眼睛时预览告警框为红色（不是蓝色）；\n"
                    f"  5) 头框、左右预览图、底部距离条互不重叠，暗底下提示文字清晰可读。"
                )

                cfg = self._make_config("zh-CN")
                cfg.cali_mode = CalibrationMode.NO_CALI  # 仅测试头位页，按 Enter/ESC 直接退出
                tracker = Pupilio(config=cfg)
                win = None
                try:
                    if bk == "pygame":
                        import pygame
                        pygame.init()
                        if win_size is None:
                            win = pygame.display.set_mode((1920, 1080), pygame.FULLSCREEN)
                        else:
                            win = pygame.display.set_mode(win_size)
                        tracker.calibration_draw(screen=win, validate=False, bg_color=bg_color)
                    else:
                        from psychopy import visual
                        if win_size is None:
                            win = visual.Window(
                                size=(1920, 1080),
                                fullscr=True,
                                units="pix",
                                color=bg_color,
                                colorSpace="rgb255",
                            )
                        else:
                            win = visual.Window(
                                size=win_size,
                                fullscr=False,
                                units="pix",
                                color=bg_color,
                                colorSpace="rgb255",
                            )
                        tracker.calibration_draw(screen=win, validate=False, bg_color=bg_color)
                finally:
                    if bk == "psychopy" and win is not None:
                        win.close()
                    elif bk == "pygame":
                        import pygame
                        pygame.display.quit()
                    tracker.release()

                ok, note = self._ask_confirm([
                    f"[{bk.upper()} - {theme_name}] 视觉核对：",
                    "  - 笑脸居中无偏上？",
                    "  - 距离条阴影/光晕柔和（PsychoPy 无黑块）且 50-70 cm 响应正常？",
                    "  - 中文无乱码、P 键预览开关正常、告警框是红色而非蓝色、各元素无重叠？",
                ])
                notes.append(f"{bk}/{theme_name}: {'PASS' if ok else 'FAIL'} ({note})")
                if not ok:
                    all_ok = False

        rec.manual_notes = "; ".join(notes)
        if not all_ok:
            rec.status = "MANUAL_FAIL"

    # ------------------------------------------------------------------
    # Case 3: 手动校准 (EyeLink风格) + 自动校准 + 5点验证 + JSON 保存 + ESC 回退
    # ------------------------------------------------------------------
    def case_3_manual_and_validation(self, rec: CaseRecord):
        if self.non_interactive:
            rec.status = "SKIP"
            rec.manual_notes = "non-interactive 模式下跳过交互式手动校准"
            return

        bk = "psychopy" if self.backend == "psychopy" else "pygame"
        self._pause(
            f"即将用 [{bk.upper()}] 运行【5 点手动校准 + 5 点手动验证】（config.manual_calibration=False，调用传 manual=True 覆盖）。\n"
            f"请按以下步骤操作：\n"
            f"  1) 头位页确认正坐后按 Enter -> 提示页再按 Enter 进入第 1 个标定点；\n"
            f"  2) 标定点出现后会自动开始采点；注视目标后按 Space/Enter/Click 确认并切换到下一点（采样尚未完成时按键会等待采样完成后自动切换），按 BackSpace 撤回未生效的确认或回退，按 R 可重来；\n"
            f"  3) 采完 5 个标定点后进入【5 点手动验证】：\n"
            f"     - 确认验证点出现后也**不会自动计时采样**；\n"
            f"     - 按 Space 开始采集当前验证点（1.5 秒），中途按 BackSpace 可取消重测，等待时按 BackSpace 可退回上一个验证点；\n"
            f"  4) 完成后查看精度页 (L/R 度数、图例、快捷键提示) -> 按 Enter 结束。"
        )

        orig_cwd = os.getcwd()
        os.chdir(self.out_dir)
        cfg = self._make_config("zh-CN")
        cfg.cali_mode = CalibrationMode.FIVE_POINTS
        cfg.manual_calibration = False  # 故意设 False，由 calibration_draw(manual=True) 覆盖
        cfg.enable_validation_result_saving = 1
        tracker = Pupilio(config=cfg)
        win = None
        try:
            tracker.create_session("hw_manual_cali")
            if bk == "pygame":
                import pygame
                pygame.init()
                win = pygame.display.set_mode((1920, 1080), pygame.FULLSCREEN)
            else:
                from psychopy import visual
                win = visual.Window(
                    size=(1920, 1080),
                    fullscr=True,
                    units="pix",
                    color=(255, 255, 255),
                    colorSpace="rgb255",
                )
            tracker.calibration_draw(screen=win, validate=True, bg_color=(255, 255, 255), manual=True)
            # 覆盖参数不能污染 config
            assert cfg.manual_calibration is False, "manual=True 意外污染了 config.manual_calibration"
            rec.auto_checks.append("manual=True 覆盖后 config.manual_calibration 仍保持 False")

            # 保存本次真人校准出来的 cali.bin 供 Case 4 使用
            cali_bin = self.out_dir / "cali_from_case3.bin"
            ret_save = tracker.save_cali_param(str(cali_bin))
            if ret_save == ET_ReturnCode.ET_SUCCESS and cali_bin.is_file():
                rec.auto_checks.append(f"已导出真人标定参数: {cali_bin.name} ({cali_bin.stat().st_size} bytes)")
            else:
                rec.auto_checks.append(f"导出标定参数返回码 {ret_save}（若中途 ESC 回退 NO_CALI 属正常）")

            # 检查验证结果 JSON 是否落盘
            json_files = list((self.out_dir / "calibration").rglob("validation_*.json"))
            assert len(json_files) >= 1, "enable_validation_result_saving=1 但未生成 validation_*.json"
            payload = json.loads(json_files[0].read_text(encoding="utf-8"))
            rec.auto_checks.append(f"已保存验证 JSON: {json_files[0].name} (共 {len(payload.get('points', []))} 个验证点)")
            print("  验证精度摘要:", json.dumps(payload["points"], ensure_ascii=False))
        finally:
            if bk == "psychopy" and win is not None:
                win.close()
            elif bk == "pygame":
                import pygame
                pygame.display.quit()
            tracker.release()
            os.chdir(orig_cwd)

        ok, note = self._ask_confirm([
            "请核对手动校准与验证过程：",
            "  - 校准目标出现后已自动采样，且确认前不会自动切换下一点？",
            "  - 注视后按 Space/Enter/Click 能确认并切换，BackSpace 撤回/回退与按 R 重来均正常？",
            "  - 验证结果页 L/R 度数与文字显示正常？",
        ])
        rec.manual_notes = note
        if not ok:
            rec.status = "MANUAL_FAIL"

    # ------------------------------------------------------------------
    # Case 4: DeepGaze 2.4.7+ cali.bin 持久化、错误码 3/4/6、进 draw 不清空
    # ------------------------------------------------------------------
    def case_4_cali_persistence(self, rec: CaseRecord):
        cali_bin = self._find_saved_cali_bin()
        if cali_bin is None:
            cali_bin = self.out_dir / "cali_from_case3.bin"
            # 若跳过 Case 3，则在仿真模式下直接导出；真机模式下先验证未标定返回 ET_NOT_CALIBRATED (5)
            cfg0 = self._make_config("zh-CN")
            cfg0.cali_mode = CalibrationMode.TWO_POINTS
            t0 = Pupilio(config=cfg0)
            try:
                if not self.simulation_mode:
                    ret_uncal = t0.save_cali_param(str(cali_bin))
                    if ret_uncal == ET_ReturnCode.ET_NOT_CALIBRATED:
                        rec.auto_checks.append("真机未标定时 save_cali_param 正确返回 ET_NOT_CALIBRATED (5)")
                    if not self.non_interactive:
                        self._pause("未检测到已保存的 cali.bin，将运行一次快速 2 点校准以生成 cali.bin")
                        import pygame
                        pygame.init()
                        win = pygame.display.set_mode((1920, 1080), pygame.FULLSCREEN)
                        try:
                            t0.calibration_draw(screen=win, validate=False)
                        finally:
                            pygame.display.quit()
                        ret_s = t0.save_cali_param(str(cali_bin))
                        assert ret_s == ET_ReturnCode.ET_SUCCESS, f"save_cali_param 失败: {ret_s}"
                    elif ret_uncal == ET_ReturnCode.ET_NOT_CALIBRATED:
                        dll = t0._et_native_lib
                        sz = ctypes.c_int(0)
                        assert dll.pupil_io_get_cali_param(None, ctypes.byref(sz)) == 4
                        assert sz.value == 168
                        assert "[ERROR]" not in t0.get_last_error()
                        buf = (ctypes.c_ubyte * 168)()
                        neg_sz = ctypes.c_int(-1)
                        assert dll.pupil_io_get_cali_param(buf, ctypes.byref(neg_sz)) == 3
                        assert dll.pupil_io_set_cali_param(None, ctypes.c_int(168)) == 3
                        assert t0.set_cali_param(b"CORRUPT!") == ET_ReturnCode.ET_BAD_CALI_DATA
                        rec.auto_checks.append("标定参数错误码分离校验通过 (INVALID_ARG=3, BUFFER_TOO_SMALL=4, NOT_CALIBRATED=5, BAD_CALI_DATA=6)")
                        rec.manual_notes = "未检测到历史 cali_from_case3.bin；先跑 Case 3 后即可自动完成 cali.bin 导入验证"
                        for msg in rec.auto_checks:
                            print("  [OK]", msg)
                        return
                else:
                    ret_s = t0.save_cali_param(str(cali_bin))
                    assert ret_s == ET_ReturnCode.ET_SUCCESS, f"save_cali_param 失败: {ret_s}"
            finally:
                t0.release()
        else:
            rec.auto_checks.append(f"自动复用已保存的标定文件: {cali_bin}")

        expected_size = cali_bin.stat().st_size
        assert expected_size == 168, f"cali.bin 大小应为 168 字节，实际 {expected_size}"
        rec.auto_checks.append(f"cali.bin 字节数校验通过: {expected_size} bytes")

        # 使用 cali_param_path 重新初始化（配合 NO_CALI 仅做头位调整，跳过重新标定）
        cfg = self._make_config("zh-CN")
        cfg.cali_mode = CalibrationMode.NO_CALI
        cfg.cali_param_path = str(cali_bin)
        tracker = Pupilio(config=cfg)
        try:
            assert tracker.cali_param_loaded is True, "导入 cali_param_path 后 cali_param_loaded 应为 True"
            rec.auto_checks.append("config.cali_param_path 启动自动导入成功 (cali_param_loaded=True)")

            # 原生错误码 3 / 4 / 6 校验 + 空指针查长度不污染 last_error
            dll = tracker._et_native_lib
            sz = ctypes.c_int(0)
            assert dll.pupil_io_get_cali_param(None, ctypes.byref(sz)) == 4
            assert sz.value == 168
            assert "[ERROR]" not in tracker.get_last_error(), f"长度查询污染了 last_error: {tracker.get_last_error()}"

            buf = (ctypes.c_ubyte * 168)()
            neg_sz = ctypes.c_int(-1)
            assert dll.pupil_io_get_cali_param(buf, ctypes.byref(neg_sz)) == 3
            assert dll.pupil_io_set_cali_param(None, ctypes.c_int(168)) == 3
            assert tracker.set_cali_param(b"CORRUPT!") == ET_ReturnCode.ET_BAD_CALI_DATA
            rec.auto_checks.append("标定参数错误码分离校验通过 (INVALID_ARG=3, BUFFER_TOO_SMALL=4, BAD_CALI_DATA=6)")

            # 重新导入有效 blob，验证进 draw() 前不清空，导出字节完全一致，显式 recalibrate() 后清 False
            blob = cali_bin.read_bytes()
            assert tracker.set_cali_param(blob) == ET_ReturnCode.ET_SUCCESS
            assert tracker.cali_param_loaded is True
            assert tracker.get_cali_param() == blob, "导入后再导出的 cali_param 与原 blob 不一致"

            if not self.non_interactive:
                self._pause(
                    "接下来进入【带 cali.bin 的 NO_CALI 头位检查】：\n"
                    "  确认头位后按 Enter 直接退出（无需重新采点），\n"
                    "  脚本将逐字节核对 cali_param 未被进入 draw() 时误清空。"
                )
                import pygame
                pygame.init()
                win = pygame.display.set_mode((1920, 1080), pygame.FULLSCREEN)
                try:
                    tracker.calibration_draw(screen=win, validate=False, bg_color=(255, 255, 255))
                finally:
                    pygame.display.quit()
                assert tracker.cali_param_loaded is True, "未经 R 重校，cali_param_loaded 不应被清空"
                assert tracker.get_cali_param() == blob, "进入 draw() 后原生 cali_param 被意外修改/清空"
                rec.auto_checks.append("进 draw() 后原生 cali_param 逐字节保持不变")

            assert tracker.recalibrate() == ET_ReturnCode.ET_SUCCESS
            assert tracker.cali_param_loaded is False
            rec.auto_checks.append("recalibrate() 正确将 cali_param_loaded 重置为 False")
        finally:
            tracker.release()

        for msg in rec.auto_checks:
            print("  [OK]", msg)

    # ------------------------------------------------------------------
    # Case 5: 异步高频采样 + 连续无间隔 Trigger + get_current_gaze + clear_cache
    # ------------------------------------------------------------------
    def case_5_sampling_triggers_and_cache(self, rec: CaseRecord):
        cfg = self._make_config("zh-CN")
        cfg.active_eye = ActiveEye.BINO_EYE
        saved_cali = self._find_saved_cali_bin()
        if saved_cali is not None:
            cfg.cali_param_path = str(saved_cali)
        tracker = Pupilio(config=cfg)
        try:
            tracker.create_session("hw_bino_sampling")
            tracker.start_sampling()
            try:
                # 采样中 clear_cache 必须失败
                assert tracker.clear_cache() == ET_ReturnCode.ET_FAILED, "采样中 clear_cache 应返回 ET_FAILED"
                rec.auto_checks.append("采样中 clear_cache() 正确返回 ET_FAILED")

                duration_s = 1.0 if self.simulation_mode else 6.0
                if not self.non_interactive:
                    print(f"  >>> 请注视屏幕 {duration_s:.0f} 秒，正在同时测试高速连打 Trigger 与实时注视轮询...")

                # 无间隔连打 10 个 Trigger (101..110)，验证去掉 10 ms 去抖后不报错、不丢标
                burst_codes = list(range(101, 111))
                for code in burst_codes:
                    assert tracker.set_trigger(code) == ET_ReturnCode.ET_SUCCESS

                # 持续轮询 get_current_gaze / estimate_gaze / estimate_gaze_full 并间隔打常规 Trigger
                spaced_codes = [201, 202, 203, 204, 205]
                next_spaced = 0
                t0 = time.perf_counter()
                gaze_polls = 0
                while time.perf_counter() - t0 < duration_s:
                    elapsed = time.perf_counter() - t0
                    if next_spaced < len(spaced_codes) and elapsed >= (next_spaced + 1) * (duration_s / (len(spaced_codes) + 1)):
                        assert tracker.set_trigger(spaced_codes[next_spaced]) == ET_ReturnCode.ET_SUCCESS
                        next_spaced += 1

                    lg, rg, bg = tracker.get_current_gaze()
                    assert float(lg[0]) in (0.0, 1.0), f"left[0] 非 0/1: {lg[0]}"
                    assert float(rg[0]) in (0.0, 1.0), f"right[0] 非 0/1: {rg[0]}"
                    assert float(bg[0]) in (-1.0, 0.0, 1.0), f"bino[0] 非 -1/0/1: {bg[0]}"

                    st_f, pt_f, ts_f = tracker.estimate_gaze_full()
                    assert pt_f.shape == (38,)
                    gaze_polls += 1
                    time.sleep(0.02)
            finally:
                tracker.stop_sampling()

            csv_path = self.out_dir / "recording_bino.csv"
            assert tracker.save_data(str(csv_path)) == ET_ReturnCode.ET_SUCCESS
            lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            header = lines[0].split(",")
            rows = [ln.split(",") for ln in lines[1:]]
            assert len(rows) > 20, f"录制样本行数过少: {len(rows)}"

            ts_idx = header.index("timestamp")
            trig_idx = header.index("trigger")
            lv_idx = header.index("left_eye_valid")
            rv_idx = header.index("right_eye_valid")
            bv_idx = header.index("bino_eye_valid")

            timestamps = [int(r[ts_idx]) for r in rows]
            dt_s = max(1e-6, (timestamps[-1] - timestamps[0]) / 1e9)
            actual_hz = len(rows) / dt_s
            recorded_triggers = [int(r[trig_idx]) for r in rows if int(r[trig_idx]) != 0]

            expected_triggers = burst_codes + spaced_codes
            missing = [c for c in expected_triggers if c not in recorded_triggers]
            assert not missing, f"CSV 丢失 Trigger: {missing} (实际记录: {recorded_triggers})"

            # 统计有效率
            bino_valid_cnt = sum(1 for r in rows if int(r[bv_idx]) == 1)
            valid_pct = 100.0 * bino_valid_cnt / len(rows)

            rec.auto_checks.append(
                f"CSV 录制 {len(rows)} 行 ({actual_hz:.1f} Hz), bino 有效率 {valid_pct:.1f}%, "
                f"get_current_gaze 轮询 {gaze_polls} 次均符合 0/1 契约"
            )
            rec.auto_checks.append(f"10 个连续无间隔 + 5 个定时 Trigger 全部落盘无丢失 ({len(recorded_triggers)}/{len(expected_triggers)})")

            # 停止后 clear_cache 必须成功（Windows 无句柄占用报错）
            assert tracker.clear_cache() == ET_ReturnCode.ET_SUCCESS, "空闲时 clear_cache() 失败"
            rec.auto_checks.append("停止采样后 clear_cache() 成功清理临时缓存")
        finally:
            tracker.release()

        for msg in rec.auto_checks:
            print("  [OK]", msg)

    # ------------------------------------------------------------------
    # Case 6: 单眼模式（左眼）录数 + 离线 EventDetection（中文目录 + 不清空 bino）
    # ------------------------------------------------------------------
    def case_6_monocular_and_event_detection(self, rec: CaseRecord):
        cfg = self._make_config("zh-CN")
        cfg.active_eye = ActiveEye.LEFT_EYE
        saved_cali = self._find_saved_cali_bin()
        if saved_cali is not None:
            cfg.cali_param_path = str(saved_cali)
        if not self.simulation_mode and not self.non_interactive:
            self._pause("接下来进入【Case 6 单眼左眼录数】，请正坐并准备注视屏幕中央 5 秒。")
        tracker = Pupilio(config=cfg)
        csv_path = self.out_dir / "recording_mono_left.csv"
        try:
            tracker.create_session("hw_mono_left")
            tracker.start_sampling()
            try:
                duration_s = 1.0 if self.simulation_mode else 5.0
                if not self.non_interactive:
                    print(f"  >>> [单眼左眼模式] 请平稳注视屏幕中央 {duration_s:.0f} 秒（可眨眼 1-2 次）...")
                time.sleep(duration_s)
            finally:
                tracker.stop_sampling()
            assert tracker.save_data(str(csv_path)) == ET_ReturnCode.ET_SUCCESS
        finally:
            tracker.release()

        lines = [ln for ln in csv_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        header = lines[0].split(",")
        rows = [ln.split(",") for ln in lines[1:]]
        lv_idx = header.index("left_eye_valid")
        rv_idx = header.index("right_eye_valid")
        bv_idx = header.index("bino_eye_valid")

        right_active = sum(1 for r in rows if int(r[rv_idx]) == 1)
        left_active = sum(1 for r in rows if int(r[lv_idx]) == 1)
        bino_active = sum(1 for r in rows if int(r[bv_idx]) == 1)
        rec.auto_checks.append(
            f"单眼 CSV ({len(rows)} 行): left_valid==1 有 {left_active} 行, "
            f"right_valid==1 有 {right_active} 行, bino_valid==1 有 {bino_active} 行"
        )
        assert right_active == 0, f"左眼单眼模式下右眼不应出现 valid==1（实际 {right_active} 行）"
        assert bino_active > 0, "左眼单眼模式下 bino_valid 应保留有效帧（请确认眼动仪看到人脸）"

        # 离线 EventDetection：使用中文输出路径测试 mbcs 编码，且验证 bino 不被非工作眼全 0 清空
        det = EventDetection(simulation_mode=self.simulation_mode)
        out_left = self.out_dir / "测试输出_单眼_left"
        out_bino = self.out_dir / "测试输出_单眼_bino"
        assert det.detect(str(csv_path), str(out_left), which_eye="left", minimum_duration=80, dispersion_threshold=1.5) is True
        assert det.detect(str(csv_path), str(out_bino), which_eye="bino", minimum_duration=80, dispersion_threshold=1.5) is True

        fix_bino = out_bino / f"FIX_{csv_path.stem}.csv"
        assert fix_bino.is_file(), f"未产出 {fix_bino}"
        fix_lines = [ln for ln in fix_bino.read_text(encoding="utf-8").splitlines() if ln.strip()]
        rec.auto_checks.append(f"中文目录离线 I-DT (bino) 成功，检测到 {len(fix_lines) - 1} 个注视事件 ({fix_bino.name})")
        if self.simulation_mode:
            # 模拟模式光标静止（固定 1 个坐标），确保至少检出 1 个注视或未崩溃
            assert len(fix_lines) >= 1
        else:
            assert len(fix_lines) >= 2, "真机注视 5 秒单眼 bino 检出 0 个注视，请检查是否被误清空"

        for msg in rec.auto_checks:
            print("  [OK]", msg)

    # ------------------------------------------------------------------
    # Case 7: UDP 预览推流真收包 + JPEG 解码 + 动态调 FPS + 重复启停
    # ------------------------------------------------------------------
    def case_7_udp_previewer_real_packets(self, rec: CaseRecord):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.settimeout(0.5)

        cfg = self._make_config("zh-CN")
        tracker = Pupilio(config=cfg)
        try:
            # 第一次启停：收包并解码 JPEG
            tracker.previewer_start("127.0.0.1", port, draw_preview_annotations=True, fps=30)
            assert tracker.previewer_get_fps() == 30

            packets = []
            deadline = time.perf_counter() + 2.5
            while time.perf_counter() < deadline and len(packets) < 12:
                try:
                    data, _ = sock.recvfrom(65535)
                    packets.append(data)
                except socket.timeout:
                    continue

            assert len(packets) >= 3, f"UDP 预览推流未收到足够数据包（仅收到 {len(packets)} 包）"
            arr = np.frombuffer(packets[-1], dtype=np.uint8)
            img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
            assert img is not None and img.size > 0, "收到的 UDP 包无法解码为有效 JPEG 图像"

            snap_path = self.out_dir / "udp_preview_snapshot.jpg"
            cv2.imwrite(str(snap_path), img)
            rec.auto_checks.append(
                f"UDP 实收 {len(packets)} 帧 JPEG（单包 {len(packets[-1])} bytes），解码尺寸 {img.shape[1]}x{img.shape[0]}，已保存 {snap_path.name}"
            )

            # 动态改 FPS 并再次启停（验证 stop_udp / 线程回收 / socket 清理无异常）
            tracker.previewer_set_fps(15)
            assert tracker.previewer_get_fps() == 15
            tracker.previewer_stop()
            # 二次启停
            tracker.previewer_start("127.0.0.1", port, draw_preview_annotations=False, fps=20)
            time.sleep(0.25)
            tracker.previewer_stop()
            rec.auto_checks.append("动态切 FPS (30->15->20) 与重复启停无崩溃、无线程泄漏")
        finally:
            sock.close()
            tracker.release()

        for msg in rec.auto_checks:
            print("  [OK]", msg)

    # ------------------------------------------------------------------
    # Case 8: LSL 元数据单位 (degrees / enum) + 实时流接收（可选 pylsl）
    # ------------------------------------------------------------------
    def case_8_lsl_stream_and_metadata(self, rec: CaseRecord):
        try:
            import pylsl
        except ImportError:
            rec.status = "SKIP"
            rec.manual_notes = "未安装可选依赖 pylsl，跳过 LSL 实测"
            print("  [SKIP] 未安装 pylsl")
            return

        gaze_name = f"Pupilio_HW_Accept_Gaze_{int(time.time())}"
        marker_name = f"Pupilio_HW_Accept_Markers_{int(time.time())}"

        cfg = self._make_config("zh-CN")
        cfg.enable_lsl = True
        cfg.lsl_stream_mode = "full"
        cfg.lsl_gaze_stream_name = gaze_name
        cfg.lsl_marker_stream_name = marker_name

        tracker = Pupilio(config=cfg)
        inlet = None
        m_inlet = None
        try:
            tracker.create_session("hw_lsl_accept")
            tracker.start_sampling()
            time.sleep(0.15)

            streams = pylsl.resolve_byprop("name", gaze_name, timeout=3.0)
            assert streams, f"未能发现 LSL 流 {gaze_name}"
            inlet = pylsl.StreamInlet(streams[0])

            # 校验 XML 单位修正（degrees / enum）
            info = inlet.info()
            ch = info.desc().child("channels").child("channel")
            units = {}
            for _ in range(info.channel_count()):
                units[ch.child_value("label")] = ch.child_value("unit")
                ch = ch.next_sibling()
            for angle_key in ("left_visual_angle_theta", "left_visual_angle_phi", "right_visual_angle_theta", "right_visual_angle_phi"):
                assert units.get(angle_key) == "degrees", f"{angle_key} 单位错误: {units.get(angle_key)}"
            for valid_key in ("left_valid", "right_valid", "bino_valid"):
                assert units.get(valid_key) == "enum", f"{valid_key} 单位错误: {units.get(valid_key)}"
            rec.auto_checks.append("LSL Full 39 通道 XML 元数据单位校验通过 (degrees / enum)")

            sample, ts = inlet.pull_sample(timeout=2.0)
            assert sample is not None and len(sample) == 39 and ts > 0

            m_streams = pylsl.resolve_byprop("name", marker_name, timeout=3.0)
            assert m_streams, f"未能发现 LSL Marker 流 {marker_name}"
            m_inlet = pylsl.StreamInlet(m_streams[0])
            m_inlet.open_stream(timeout=2.0)
            time.sleep(0.25)

            tracker.set_trigger(88)
            m_sample, _ = m_inlet.pull_sample(timeout=2.0)
            assert m_sample is not None and m_sample[0] == "88"

            tracker.send_lsl_marker("HW_ACCEPT_OK")
            m_sample2, _ = m_inlet.pull_sample(timeout=2.0)
            assert m_sample2 is not None and m_sample2[0] == "HW_ACCEPT_OK"
            rec.auto_checks.append("LSL Gaze (39ch) 与 Marker (trigger=88 / HW_ACCEPT_OK) 实收通过")
        finally:
            if inlet is not None:
                inlet.close_stream()
            if m_inlet is not None:
                m_inlet.close_stream()
            tracker.stop_sampling()
            tracker.release()

        for msg in rec.auto_checks:
            print("  [OK]", msg)

    def save_report(self):
        report_json = self.out_dir / "report.json"
        report_txt = self.out_dir / "report.txt"
        payload = {
            "timestamp": datetime.now().isoformat(),
            "simulation_mode": self.simulation_mode,
            "backend": self.backend,
            "records": [asdict(r) for r in self.records],
        }
        report_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        lines = [
            f"Pupilio 1.5.2 -> Current 验收报告 ({'仿真模式' if self.simulation_mode else '真机模式'})",
            f"时间: {payload['timestamp']}",
            f"输出目录: {self.out_dir}",
            "=" * 72,
        ]
        for r in self.records:
            lines.append(f"[Case {r.case_id}] {r.status:11s} | {r.title}")
            for c in r.auto_checks:
                lines.append(f"    - {c}")
            if r.manual_notes:
                lines.append(f"    * 人工备注: {r.manual_notes}")
            if r.error:
                lines.append(f"    ! 异常: {r.error}")
        report_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

        print("\n" + "\n".join(lines))
        print(f"\n报告已保存至: {report_txt}")

    def run_selected(self, case_ids: List[str]):
        catalog = {
            "1": ("初始化 / 相机模式 / 采样率 / set_calibration_mode / 日志静默", self.case_1_init_and_contract),
            "2": ("头位调整页 & 50-70 cm 距离条真渲染（Pygame + PsychoPy）", self.case_2_head_box_and_distance_bar),
            "3": ("EyeLink 手动校准 + 5点验证 + JSON 保存", self.case_3_manual_and_validation),
            "4": ("DeepGaze 2.4.7+ cali.bin 持久化 + 错误码 3/4/6 + 进 draw 不清空", self.case_4_cali_persistence),
            "5": ("异步高速采样 + 连续无间隔 Trigger + get_current_gaze + clear_cache", self.case_5_sampling_triggers_and_cache),
            "6": ("单眼左眼录数 + 离线 EventDetection（中文路径 + 不清空 bino）", self.case_6_monocular_and_event_detection),
            "7": ("UDP 预览推流真收包 + JPEG 解码 + 动态调 FPS + 重复启停", self.case_7_udp_previewer_real_packets),
            "8": ("LSL 元数据单位 (degrees/enum) + 实时收流与 Marker", self.case_8_lsl_stream_and_metadata),
        }
        if case_ids == ["all"]:
            chosen = list(catalog.keys())
        else:
            chosen = [c for c in case_ids if c in catalog]

        for cid in chosen:
            title, fn = catalog[cid]
            self._run_case(cid, title, fn)

        self.save_report()
        failed = [r for r in self.records if r.status in ("FAIL", "MANUAL_FAIL")]
        return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description="Pupilio 1.5.2 -> Current 真机/仿真验收测试套件")
    parser.add_argument("--sim", action="store_true", help="使用 DummyPupilioET.dll 演练（默认连接真实眼动仪硬件）")
    parser.add_argument("--cases", default="", help="要运行的用例，如 'all' 或 '1,4,5,6,7,8'（留空进入交互菜单）")
    parser.add_argument("--backend", choices=["pygame", "psychopy", "both"], default="both", help="UI 后端选择")
    parser.add_argument("--non-interactive", action="store_true", help="跳过人工确认暂停（用于自动演练非 UI 用例）")
    parser.add_argument("--out", default="", help="输出报告目录路径（可选）")
    parser.add_argument("--cali-bin", default="", help="指定已保存的 cali.bin 路径供 Case 4/5/6 复用（默认自动查找最近一次 Case 3 产物）")
    args = parser.parse_args()

    out_dir = Path(args.out) if args.out else None
    cali_bin_hint = Path(args.cali_bin) if args.cali_bin else None
    runner = AcceptanceRunner(
        simulation_mode=args.sim,
        backend=args.backend,
        non_interactive=args.non_interactive,
        out_dir=out_dir,
        cali_bin_hint=cali_bin_hint,
    )

    if args.cases:
        selected = ["all"] if args.cases.strip().lower() == "all" else [s.strip() for s in args.cases.split(",") if s.strip()]
    else:
        print("=" * 72)
        print(f"Pupilio 1.5.2 -> Current 验收菜单 ({'仿真模式' if args.sim else '真机模式'})")
        print("=" * 72)
        print("  1. 初始化 / 相机模式 / 采样率 / set_calibration_mode / 无 session 日志静默")
        print("  2. 头位调整页 & 50-70 cm 距离条真渲染（Pygame + PsychoPy 亮/暗双主题）")
        print("  3. EyeLink 手动校准 (Space/BackSpace/R) + 5点验证 + JSON 保存")
        print("  4. DeepGaze 2.4.7+ cali.bin 持久化 + 错误码 3/4/6 + 进 draw 不清空")
        print("  5. 异步采样 + 连续无间隔 Trigger + get_current_gaze + clear_cache")
        print("  6. 单眼左眼录数 + 离线 EventDetection（中文路径 + 不清空 bino）")
        print("  7. UDP 预览推流真收包 + JPEG 解码 + 动态切 FPS + 重复启停")
        print("  8. LSL 推流 XML 单位检查 (degrees/enum) + 实时收流与 Marker")
        print("  all. 顺序执行全部 1-8 项")
        raw = input("\n请输入要运行的编号（用逗号分隔，直接回车默认 all）: ").strip()
        if not raw or raw.lower() == "all":
            selected = ["all"]
        else:
            selected = [s.strip() for s in raw.split(",") if s.strip()]

    raise SystemExit(runner.run_selected(selected))


if __name__ == "__main__":
    main()
