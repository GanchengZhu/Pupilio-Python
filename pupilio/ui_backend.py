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
# UI backend.

# Author: GC Zhu
# Email: zhugc2016@gmail.com
# Last updated: 2026/10/01 by Zhiguo Wang


from collections import OrderedDict
from pathlib import Path
from PIL import Image
from .display import Desktop, FramePacer, UserAbort, require_visible_targets
from typing import Tuple
import cv2
import numpy as np
import platform

class UIBackend:
    """
    Drawing and input interface that the calibration UI renders through.

    Subclasses adapt a specific windowing library, letting
    :class:`~pupilio.cali_graphics.CalibrationUI` run unchanged under PsychoPy and Pygame.

    All coordinates are in pixels with the origin at the **top-left** of the screen, and
    rectangles are ``(x, y, width, height)``. Backends whose native coordinate system
    differs are responsible for converting.
    """

    def __init__(self, win):
        """
        Args:
            win: The backend-specific window or surface to draw on.
        """
        self.win = win

    def draw_circle(self, x: int, y: int, radius: int, color: Tuple[int, int, int], line_width: int=0):
        """
        Draw a circle.

        Args:
            x (int): Centre x in pixels.
            y (int): Centre y in pixels.
            radius (int): Radius in pixels.
            color (tuple): RGB colour, 0-255 per channel.
            line_width (int): Outline thickness in pixels; 0 fills the circle.
        """
        raise NotImplementedError

    def draw_line(self, sx: int, sy: int, ex: int, ey: int, color: Tuple[int, int, int], line_width: int):
        """
        Draw a straight line.

        Args:
            sx (int): Start x in pixels.
            sy (int): Start y in pixels.
            ex (int): End x in pixels.
            ey (int): End y in pixels.
            color (tuple): RGB colour, 0-255 per channel.
            line_width (int): Line thickness in pixels.
        """
        raise NotImplementedError

    def draw_image(self, img_path: str, rect: Tuple[int, int, int, int]):
        """
        Draw an image file, scaled to fill the given rectangle.

        Args:
            img_path (str): Path to the image file.
            rect (tuple): Destination ``(x, y, width, height)`` in pixels.
        """
        raise NotImplementedError

    def draw_texture(self, img: np.ndarray, rect: Tuple[int, int, int, int]):
        """
        Draw an in-memory image, scaled to fill the given rectangle.

        Args:
            img (np.ndarray): ``(H, W, 3)`` RGB image data.
            rect (tuple): Destination ``(x, y, width, height)`` in pixels.
        """
        raise NotImplementedError

    def draw_rect(self, rect: Tuple[int, int, int, int], color: Tuple[int, int, int], line_width: int):
        """
        Draw a rectangle.

        Args:
            rect (tuple): ``(x, y, width, height)`` in pixels.
            color (tuple): RGB colour, 0-255 per channel.
            line_width (int): Outline thickness in pixels; 0 fills the rectangle.
        """
        raise NotImplementedError

    def draw_rounded_rect(self, rect: Tuple[int, int, int, int], color: Tuple[int, ...], radius: int=0, line_width: int=0):
        """
        Draw a rectangle with rounded corners (supports optional RGBA 4-tuple).

        Subclasses may override for native anti-aliased rounded corners and alpha
        blending; the default falls back to :meth:`draw_rect`.
        """
        self.draw_rect(rect, tuple(color[:3]), line_width)

    def draw_text(self, text: str, font_name: str, font_size: int, text_color: Tuple[int, int, int], rect: Tuple[int, int, int, int], align='center'):
        """
        Draw a single line of text positioned within a rectangle.

        Args:
            text (str): Text to draw.
            font_name (str): System font name.
            font_size (int): Font height in pixels.
            text_color (tuple): RGB colour, 0-255 per channel.
            rect (tuple): Bounding ``(x, y, width, height)`` in pixels.
            align (str): Horizontal alignment within ``rect``: 'center', 'left', or 'right'.
        """
        raise NotImplementedError

    def get_screen_size(self):
        """
        Return the drawable size.

        Returns:
            tuple[int, int]: Width and height in pixels.
        """
        raise NotImplementedError

    def before_draw(self, bg_color):
        """
        Begin a frame by clearing to the background colour.

        Args:
            bg_color (tuple): RGB colour, 0-255 per channel.
        """
        raise NotImplementedError

    def after_draw(self):
        """Finish a frame and present it to the display."""
        raise NotImplementedError

    def check_action(self):
        """
        Poll input and report the participant's requested action.

        Returns:
            str | None: 'continue' to advance/accept, 'previous' to cancel or step
            back during manual calibration, 'recali' to restart calibration,
            'toggle_preview' to flip the camera preview, 'quit' to abort, or None
            when nothing was pressed.
        """
        raise NotImplementedError

    def clear_events(self):
        """
        Discard buffered input.

        Called before each screen that waits for a response, so key presses or clicks made
        earlier cannot dismiss it instantly.
        """
        raise NotImplementedError

    def set_mouse_visible(self, visible):
        """
        Set whether the OS mouse cursor should be visible.
        """
        raise NotImplementedError

    def cleanup(self):
        """Optional hook called when CalibrationUI finishes or aborts."""
        pass

class PsychoPyUIBackend(UIBackend):
    """
    :class:`UIBackend` implementation for a PsychoPy ``Window``.

    Stimulus objects are created once and reused across frames, since building them per
    frame is far too slow for the calibration animation. Coordinates are converted from
    top-left pixels to PsychoPy's centre-origin space by
    :meth:`pixel_to_psychopy_coordinate`.
    """

    def __init__(self, win, config=None):
        super().__init__(win)
        from psychopy import visual, event, hardware
        from .default_config import DefaultConfig
        config = config if config is not None else DefaultConfig()
        if platform.system().lower() == 'windows':
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                try:
                    ctypes.windll.user32.SetProcessDPIAware()
                except Exception:
                    pass
        self.visual, self.event, self.hardware = (visual, event, hardware)
        self.mouse = event.Mouse(win=win)
        self.win_units = win.units
        self.circle_stim = visual.ShapeStim(win, vertices='circle', colorSpace='rgb255', units='pix', autoLog=False)
        self.line_stim = visual.ShapeStim(win, vertices=[(0, 0), (0, 0)], colorSpace='rgb255', units='pix', closeShape=False, autoLog=False)
        self.rect_stim = visual.ShapeStim(win, vertices='rectangle', colorSpace='rgb255', units='pix', anchor='top-left', autoLog=False)
        self.rounded_rect_stim = visual.ShapeStim(win, vertices='rectangle', colorSpace='rgb255', units='pix', autoLog=False)
        self._rounded_rect_vert_cache = OrderedDict()
        self._rounded_rect_stims = OrderedDict()
        self.image_cache, self.texture_cache, self.texture_src = ({}, {}, {})
        self.text_slots = OrderedDict()
        self.desktop = Desktop(strict=not bool(getattr(config, 'simulation_mode', False)))
        self.viewport = self.desktop.viewport(win)
        self.pacer = FramePacer(getattr(config, 'render_fps', 60))
        self.target_path = str(Path(config.cali_target_img).resolve())
        self.target_maximum = config.cali_target_img_maximum_size
        self._orig_win_color = getattr(win, 'color', None)
        self._background = None
        self._calibration_points = None
        for asset in (config.cali_target_img, config.cali_frowning_face_img, config.cali_smiling_face_img):
            self._get_image_stim(asset)

    def pixel_to_psychopy_coordinate(self, x, y):
        viewport = getattr(self, 'viewport', None)
        if viewport is not None:
            return viewport.psychopy_position(x, y)
        w, h = self.win.size
        return (x - w / 2, h / 2 - y)

    def draw_circle(self, x, y, radius, color, line_width=0):
        rgb = tuple(color[:3])
        opacity = float(color[3]) / 255.0 if len(color) >= 4 else 1.0
        self.circle_stim.pos = self.pixel_to_psychopy_coordinate(x, y)
        self.circle_stim.size = (2 * radius, 2 * radius)
        # Set colors BEFORE opacity: PsychoPy resets Color.alpha to 1.0 on color assignment.
        self.circle_stim.lineColor = rgb if line_width > 0 else None
        self.circle_stim.fillColor = rgb if line_width == 0 else None
        self.circle_stim.opacity = opacity
        self.circle_stim.lineWidth = max(1, line_width)
        self.circle_stim.draw()

    def draw_line(self, sx, sy, ex, ey, color, line_width):
        start = self.pixel_to_psychopy_coordinate(sx, sy)
        end = self.pixel_to_psychopy_coordinate(ex, ey)
        self.line_stim.vertices = [start, end]
        self.line_stim.lineColor = tuple(color[:3])
        self.line_stim.opacity = float(color[3]) / 255.0 if len(color) >= 4 else 1.0
        self.line_stim.lineWidth = line_width
        self.line_stim.draw()
    MAX_IMAGE_SIDE = 512
    MAX_TEXT_CACHE = 256

    def _get_image_stim(self, path):
        path = str(Path(path).resolve())
        if path not in self.image_cache:
            with Image.open(path) as source:
                image = source.convert('RGBA')
            limit = max(128, self.target_maximum * 2) if path == self.target_path else 512
            resample = getattr(Image, 'Resampling', Image).LANCZOS
            image.thumbnail((limit, limit), resample)
            self.image_cache[path] = self.visual.ImageStim(self.win, image=image, mask=None, units='pix', interpolate=True)
        return self.image_cache[path]

    def draw_image(self, img_path, rect):
        x, y, width, height = rect
        stim = self._get_image_stim(img_path)
        position = self.pixel_to_psychopy_coordinate(x + width / 2, y + height / 2)
        if tuple(stim.size) != (width, height):
            stim.size = (width, height)
        stim.pos = position
        stim.draw()

    def draw_texture(self, img, rect):
        if not isinstance(img, np.ndarray) or img.dtype != np.uint8 or img.ndim != 3 or (img.shape[2] != 3):
            raise ValueError('Preview must be a uint8 BGR image')
        key = tuple(rect)
        stim = self.texture_cache.get(key)
        if stim is None:
            stim = self.visual.ImageStim(self.win, image=None, units='pix', size=rect[2:], mask=None, interpolate=True)
            self.texture_cache[key] = stim
        stim.pos = self.pixel_to_psychopy_coordinate(rect[0] + rect[2] / 2, rect[1] + rect[3] / 2)
        if self.texture_src.get(key) is not img:
            stim.image = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
            self.texture_src[key] = img
        stim.draw()

    def draw_rect(self, rect, color, line_width=0):
        rgb = tuple(color[:3])
        opacity = float(color[3]) / 255.0 if len(color) >= 4 else 1.0
        self.rect_stim.pos = self.pixel_to_psychopy_coordinate(rect[0], rect[1])
        self.rect_stim.size = rect[2:]
        self.rect_stim.lineColor = rgb if line_width > 0 else None
        self.rect_stim.fillColor = rgb if line_width == 0 else None
        self.rect_stim.opacity = opacity
        self.rect_stim.lineWidth = max(1, line_width)
        self.rect_stim.draw()

    def _get_rounded_rect_vertices(self, w, h, radius):
        w = max(1.0, float(w))
        h = max(1.0, float(h))
        r = max(0.0, min(float(radius), w / 2.0, h / 2.0))
        key = (round(w, 1), round(h, 1), round(r, 1))
        verts = self._rounded_rect_vert_cache.get(key)
        if verts is not None:
            self._rounded_rect_vert_cache.move_to_end(key)
            return verts
        hw, hh = w / 2.0, h / 2.0
        if r < 0.5:
            verts = [(-hw, hh), (hw, hh), (hw, -hh), (-hw, -hh)]
        else:
            import math
            steps = 8
            corners = [
                (hw - r, hh - r, 0.0, math.pi / 2.0),
                (-hw + r, hh - r, math.pi / 2.0, math.pi),
                (-hw + r, -hh + r, math.pi, 1.5 * math.pi),
                (hw - r, -hh + r, 1.5 * math.pi, 2.0 * math.pi),
            ]
            verts = []
            for cx, cy, a0, a1 in corners:
                for i in range(steps + 1):
                    ang = a0 + (a1 - a0) * i / steps
                    verts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        self._rounded_rect_vert_cache[key] = verts
        if len(self._rounded_rect_vert_cache) > 128:
            self._rounded_rect_vert_cache.popitem(last=False)
        return verts

    def _get_rounded_rect_stim(self, w, h, radius):
        """Cache a ShapeStim per (w, h, r) so repeated frames avoid per-frame GLU re-triangulation."""
        w_f = max(1.0, float(w))
        h_f = max(1.0, float(h))
        r_f = max(0.0, min(float(radius), w_f / 2.0, h_f / 2.0))
        key = (round(w_f, 1), round(h_f, 1), round(r_f, 1))
        cache = getattr(self, '_rounded_rect_stims', None)
        visual_mod = getattr(self, 'visual', None)
        if cache is None or visual_mod is None:
            verts = self._get_rounded_rect_vertices(w_f, h_f, r_f)
            self.rounded_rect_stim.vertices = verts
            return self.rounded_rect_stim
        stim = cache.get(key)
        if stim is None:
            verts = self._get_rounded_rect_vertices(w_f, h_f, r_f)
            stim = visual_mod.ShapeStim(self.win, vertices=verts, colorSpace='rgb255', units='pix', autoLog=False)
            cache[key] = stim
            if len(cache) > 32:
                cache.popitem(last=False)
        else:
            cache.move_to_end(key)
        return stim

    def draw_rounded_rect(self, rect, color, radius=0, line_width=0):
        x, y, w, h = rect
        if w <= 0 or h <= 0:
            return
        rgb = tuple(color[:3])
        opacity = float(color[3]) / 255.0 if len(color) >= 4 else 1.0
        stim = self._get_rounded_rect_stim(w, h, radius)
        stim.pos = self.pixel_to_psychopy_coordinate(x + w / 2.0, y + h / 2.0)
        stim.lineColor = rgb if line_width > 0 else None
        stim.fillColor = rgb if line_width == 0 else None
        stim.opacity = opacity
        stim.lineWidth = max(1, line_width)
        stim.draw()

    def draw_text(self, text, font_name, font_size, text_color, rect, align='center'):
        wrap_width = min(960, max(1, rect[2]))
        # Reuse a single TextStim slot for dynamic numeric distance readouts
        # (e.g. "58.4 cm" or "60 cm  (50-70 cm)") so live readings never thrash
        # the TextStim LRU cache.
        is_dynamic_cm = False
        if isinstance(text, str):
            if text.endswith(' cm') and len(text) <= 10 and (
                text == '-- cm' or ('.' in text[:-3] and text[:-3].replace('.', '', 1).isdigit())
            ):
                is_dynamic_cm = True
            elif text.endswith('(50-70 cm)') and ' cm' in text and len(text) <= 24:
                is_dynamic_cm = True
        if is_dynamic_cm:
            key = ('__DYNAMIC_CM__', font_name, font_size, wrap_width, align)
        else:
            # Exclude dynamic (x, y) position from cache key so moving text
            # (e.g., head-adjustment guidance following face position) reuses the
            # cached TextStim instead of allocating a new GL texture every frame.
            key = (text, font_name, font_size, tuple(text_color), wrap_width, align)
        stim = self.text_slots.get(key)
        if stim is None:
            left = align in ('left', 'left-top')
            stim = self.visual.TextStim(self.win, text=text, font=font_name, height=font_size, color=text_color, colorSpace='rgb255', units='pix', wrapWidth=wrap_width, anchorHoriz='left' if left else align, anchorVert='top' if align == 'left-top' else 'center', alignText='left' if left else align)
            stim._cached_text = text
            stim._cached_color = tuple(text_color)
            self.text_slots[key] = stim
            if len(self.text_slots) > self.MAX_TEXT_CACHE:
                self.text_slots.popitem(last=False)
        else:
            self.text_slots.move_to_end(key)
            if is_dynamic_cm:
                if getattr(stim, '_cached_text', None) != text:
                    stim.text = text
                    stim._cached_text = text
                col_tuple = tuple(text_color)
                if getattr(stim, '_cached_color', None) != col_tuple:
                    stim.color = col_tuple
                    stim._cached_color = col_tuple
        x = rect[0] if align in ('left', 'left-top') else rect[0] + rect[2] if align == 'right' else rect[0] + rect[2] / 2
        y = rect[1] if align == 'left-top' else rect[1] + rect[3] / 2
        stim.pos = self.pixel_to_psychopy_coordinate(x, y)
        stim.draw()

    def get_screen_size(self):
        return self.desktop.screen_size

    def before_draw(self, bg_color):
        self.viewport = self.desktop.viewport(self.win)
        if self._calibration_points is not None:
            require_visible_targets(self._calibration_points, self.viewport,
                                    self.target_maximum / 2 + 1)
        bg_tuple = tuple(bg_color)
        if bg_tuple != self._background:
            if getattr(self.win, 'colorSpace', 'rgb') == 'rgb255':
                self.win.color = bg_tuple
            else:
                self.win.color = tuple(float(v) / 127.5 - 1.0 for v in bg_tuple)
            self._background = bg_tuple
        # Always clear, even if the colour is unchanged, so no pixels from the
        # previous screen (e.g. the instruction text) survive into this frame.
        self.win.clearBuffer()

    def cleanup(self):
        if self._orig_win_color is not None:
            try:
                self.win.color = self._orig_win_color
                self._background = None
            except Exception:
                pass

    def after_draw(self):
        self.pacer.wait()
        self.win.flip()

    def check_action(self):
        if 'f10' in self.event.getKeys(keyList=['f10']) or getattr(self.win.backend.winHandle, 'has_exit', False):
            raise UserAbort('F10/window close requested')
        keys = self.event.getKeys(keyList=['return', 'space', 'backspace', 'r', 'q', 'escape', 'p'])
        if 'q' in keys or 'escape' in keys:
            return 'quit'
        if 'return' in keys or 'space' in keys:
            return 'continue'
        if 'backspace' in keys:
            return 'previous'
        if 'r' in keys:
            return 'recali'
        if 'p' in keys:
            return 'toggle_preview'
        mouse_pressed = self.mouse.getPressed()
        if not hasattr(self, '_last_mouse_pressed'):
            self._last_mouse_pressed = [0, 0, 0]
        clicked_left = mouse_pressed[0] and (not self._last_mouse_pressed[0])
        clicked_right = mouse_pressed[2] and (not self._last_mouse_pressed[2])
        self._last_mouse_pressed = list(mouse_pressed)
        if clicked_left:
            self.event.clearEvents()
            return 'continue'
        if clicked_right:
            self.event.clearEvents()
            return 'recali'
        return None

    def clear_events(self):
        self.event.clearEvents()
        self.mouse.clickReset()
        # Sync held mouse state instead of resetting to [0, 0, 0] so a finger still
        # resting on the mouse button cannot emit a synthetic rising edge next frame.
        try:
            self._last_mouse_pressed = list(self.mouse.getPressed())
        except Exception:
            self._last_mouse_pressed = [0, 0, 0]
        try:
            dm = self.hardware.DeviceManager()
            io_server = getattr(dm, 'ioServer', None)
            if io_server is not None:
                try:
                    io_server.clearEvents()
                except Exception:
                    pass
            default_kb = dm.getDevice('defaultKeyboard')
            if default_kb is not None:
                try:
                    default_kb.clearEvents(eventType='keyboard')
                except TypeError:
                    default_kb.clearEvents()
                except Exception:
                    pass
        except Exception:
            pass

    def set_mouse_visible(self, visible):
        try:
            self.mouse.setVisible(visible)
        except Exception:
            pass

class PyGameUIBackend(UIBackend):
    """
    :class:`UIBackend` implementation for a Pygame ``Surface``.

    Pygame already uses top-left pixel coordinates, so no conversion is needed. Loaded
    images are cached by path because the calibration target is redrawn every frame.
    """

    MAX_SCALED_IMAGE_CACHE = 64

    def __init__(self, win, config=None):
        """
        Args:
            win (pygame.Surface): Display surface to draw on.
            config (DefaultConfig, optional): Optional configuration (uses render_fps if set).
        """
        super().__init__(win)
        import pygame
        try:
            import pygame.gfxdraw as gfxdraw
        except Exception:
            gfxdraw = None
        self.pygame = pygame
        self._gfxdraw = gfxdraw
        self._image_cache = {}
        self._scaled_image_cache = OrderedDict()
        self._rounded_rect_cache = OrderedDict()
        self._circle_cache = OrderedDict()
        self._texture_cache = {}
        self._texture_src = {}
        self._font_cache = {}
        self.pacer = FramePacer(getattr(config, 'render_fps', 60) if config is not None else 60)
        if platform.system().lower() == 'windows':
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                try:
                    ctypes.windll.user32.SetProcessDPIAware()
                except Exception:
                    pass
        self.pygame.font.init()

    def draw_circle(self, x, y, radius, color, line_width=0):
        cx, cy, r = int(round(x)), int(round(y)), int(round(radius))
        if r <= 0 or r >= 30000:
            return
        lw = int(line_width)
        has_alpha = len(color) >= 4 and int(color[3]) < 255
        if has_alpha and r <= 2048:
            # 2x supersampled pygame.draw.circle avoids SDL gfxdraw alpha-squaring
            # (a^2/255) and double-blended rim artifacts on SRCALPHA surfaces.
            rgba = (int(color[0]), int(color[1]), int(color[2]), int(color[3]))
            pad = max(2, lw + 2)
            side = (r + pad) * 2
            cache_key = (r, lw, rgba)
            smooth = self._circle_cache.get(cache_key)
            if smooth is None:
                scale = 2
                surf = self.pygame.Surface((side * scale, side * scale), self.pygame.SRCALPHA)
                surf.fill((rgba[0], rgba[1], rgba[2], 0))
                center_hi = (r + pad) * scale
                self.pygame.draw.circle(
                    surf,
                    rgba,
                    (center_hi, center_hi),
                    r * scale,
                    width=lw * scale if lw > 0 else 0,
                )
                smooth = self.pygame.transform.smoothscale(surf, (side, side))
                self._circle_cache[cache_key] = smooth
                if len(self._circle_cache) > 64:
                    self._circle_cache.popitem(last=False)
            else:
                self._circle_cache.move_to_end(cache_key)
            self.win.blit(smooth, (cx - (r + pad), cy - (r + pad)))
            return
        rgb = (int(color[0]), int(color[1]), int(color[2]))
        if lw == 0 and self._gfxdraw is not None and r < 30000 and -30000 < cx < 30000 and -30000 < cy < 30000:
            self._gfxdraw.filled_circle(self.win, cx, cy, r, rgb)
            self._gfxdraw.aacircle(self.win, cx, cy, r, rgb)
        else:
            self.pygame.draw.circle(self.win, rgb, (cx, cy), r, lw)

    def draw_line(self, sx, sy, ex, ey, color, line_width):
        self.pygame.draw.line(self.win, tuple(color[:3]), (sx, sy), (ex, ey), int(line_width))

    def draw_image(self, img_path: str, rect: Tuple[int, int, int, int]):
        if img_path not in self._image_cache:
            self._image_cache[img_path] = self.pygame.image.load(img_path).convert_alpha()
        target_w, target_h = max(1, int(rect[2])), max(1, int(rect[3]))
        scale_key = (img_path, target_w, target_h)
        scaled_image = self._scaled_image_cache.get(scale_key)
        if scaled_image is None:
            image = self._image_cache[img_path]
            scaled_image = self.pygame.transform.smoothscale(image, (target_w, target_h))
            self._scaled_image_cache[scale_key] = scaled_image
            if len(self._scaled_image_cache) > self.MAX_SCALED_IMAGE_CACHE:
                self._scaled_image_cache.popitem(last=False)
        else:
            self._scaled_image_cache.move_to_end(scale_key)
        self.win.blit(scaled_image, (int(rect[0]), int(rect[1])))

    def draw_texture(self, img: np.ndarray, rect: Tuple[int, int, int, int]):
        target_w, target_h = max(1, int(rect[2])), max(1, int(rect[3]))
        key = (int(rect[0]), int(rect[1]), target_w, target_h)
        if self._texture_src.get(key) is not img or key not in self._texture_cache:
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            transposed_img = np.transpose(rgb, (1, 0, 2))
            surface = self.pygame.surfarray.make_surface(transposed_img)
            self._texture_cache[key] = self.pygame.transform.scale(surface, (target_w, target_h))
            self._texture_src[key] = img
        self.win.blit(self._texture_cache[key], (int(rect[0]), int(rect[1])))

    def draw_rect(self, rect, color, line_width):
        self.pygame.draw.rect(self.win, tuple(color[:3]), (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])), int(line_width))

    def draw_rounded_rect(self, rect, color, radius=0, line_width=0):
        x, y, w, h = int(round(rect[0])), int(round(rect[1])), int(round(rect[2])), int(round(rect[3]))
        if w <= 0 or h <= 0:
            return
        r = max(0, min(int(round(radius)), w // 2, h // 2))
        lw = int(line_width)
        alpha = int(color[3]) if len(color) >= 4 else 255
        rgba = (int(color[0]), int(color[1]), int(color[2]), alpha)
        if r == 0 and alpha >= 255:
            self.pygame.draw.rect(self.win, rgba[:3], (x, y, w, h), width=lw)
            return
        cache_key = (w, h, r, lw, rgba)
        smooth = self._rounded_rect_cache.get(cache_key)
        if smooth is None:
            # 2x supersampled SRCALPHA render pre-filled with transparent target RGB
            # so smoothscale never blends into black (0, 0, 0, 0) on rounded corners.
            scale = 2
            surf = self.pygame.Surface((w * scale, h * scale), self.pygame.SRCALPHA)
            surf.fill((rgba[0], rgba[1], rgba[2], 0))
            self.pygame.draw.rect(
                surf,
                rgba,
                (0, 0, w * scale, h * scale),
                width=lw * scale if lw > 0 else 0,
                border_radius=r * scale,
            )
            smooth = self.pygame.transform.smoothscale(surf, (w, h))
            self._rounded_rect_cache[cache_key] = smooth
            if len(self._rounded_rect_cache) > 64:
                self._rounded_rect_cache.popitem(last=False)
        else:
            self._rounded_rect_cache.move_to_end(cache_key)
        self.win.blit(smooth, (x, y))

    def _get_font(self, font_name, font_size):
        cache_key = (font_name, int(font_size))
        cached = self._font_cache.get(cache_key)
        if cached is not None:
            return cached
        resolved = None
        try:
            font = self.pygame.font.SysFont(font_name, font_size)
            if font:
                resolved = font
        except Exception:
            pass
        if resolved is None and platform.system().lower() == 'windows':
            import os
            windir = os.environ.get('WINDIR', 'C:\\Windows')
            font_paths = [os.path.join(windir, 'Fonts', 'msyh.ttc'), os.path.join(windir, 'Fonts', 'msyh.ttf'), os.path.join(windir, 'Fonts', 'simhei.ttf'), os.path.join(windir, 'Fonts', 'simsun.ttc'), os.path.join(windir, 'Fonts', 'msgothic.ttc'), os.path.join(windir, 'Fonts', 'malgun.ttf')]
            for fp in font_paths:
                if os.path.exists(fp):
                    try:
                        resolved = self.pygame.font.Font(fp, font_size)
                        break
                    except Exception:
                        pass
        if resolved is None:
            resolved = self.pygame.font.Font(None, font_size)
        self._font_cache[cache_key] = resolved
        return resolved

    def draw_text(self, text, font_name, font_size, text_color, rect, align='center'):
        font = self._get_font(font_name, font_size)
        try:
            text_surface = font.render(text, True, text_color)
        except Exception:
            try:
                font = self.pygame.font.Font(None, font_size)
                text_surface = font.render(text, True, text_color)
            except Exception:
                return
        text_rect = text_surface.get_rect()
        if align == 'center':
            text_rect.center = (rect[0] + rect[2] // 2, rect[1] + rect[3] // 2)
        elif align == 'left':
            text_rect.midleft = (rect[0], rect[1] + rect[3] // 2)
        elif align == 'left-top':
            text_rect.topleft = (rect[0], rect[1])
        elif align == 'right':
            text_rect.midright = (rect[0] + rect[2], rect[1] + rect[3] // 2)
        self.win.blit(text_surface, text_rect)

    def get_screen_size(self):
        return self.win.get_size()

    def before_draw(self, bg_color):
        self.win.fill(bg_color)

    def after_draw(self):
        self.pacer.wait()
        self.pygame.display.flip()

    def check_action(self):
        for event in self.pygame.event.get():
            if event.type == self.pygame.QUIT:
                return 'quit'
            if event.type == self.pygame.KEYDOWN:
                if event.key == self.pygame.K_F10:
                    raise UserAbort('F10 requested')
                if event.key in [self.pygame.K_q, self.pygame.K_ESCAPE]:
                    return 'quit'
                if event.key in [self.pygame.K_RETURN, self.pygame.K_SPACE]:
                    return 'continue'
                if event.key == self.pygame.K_BACKSPACE:
                    return 'previous'
                if event.key == self.pygame.K_r:
                    return 'recali'
                if event.key == self.pygame.K_p:
                    return 'toggle_preview'
            if event.type == self.pygame.MOUSEBUTTONUP:
                if event.button == 1:
                    return 'continue'
                if event.button == 3:
                    return 'recali'
        return None

    def clear_events(self):
        self.pygame.event.pump()
        self.pygame.event.clear()

    def set_mouse_visible(self, visible):
        try:
            self.pygame.mouse.set_visible(visible)
        except Exception:
            pass
