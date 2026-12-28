"""Pure geometry and pacing rules; importing this module touches no hardware."""
from dataclasses import dataclass
import math
import time

class UserAbort(Exception):
    """End the session, preserving any recording already collected."""

@dataclass(frozen=True)
class Viewport:
    left: int
    top: int
    width: int
    height: int
    screen_width: int = 1920
    screen_height: int = 1080

    def psychopy_position(self, x, y):
        return (x - self.left - self.width / 2, self.height / 2 - (y - self.top))

    def contains(self, point, radius=0):
        x, y = point
        return self.left + radius <= x < self.left + self.width - radius and self.top + radius <= y < self.top + self.height - radius

    def clamp(self, point, radius):
        if self.width <= radius * 2 or self.height <= radius * 2:
            raise ValueError('Window is too small for validation targets')
        x, y = point
        return [max(self.left + radius, min(x, self.left + self.width - radius - 1)), max(self.top + radius, min(y, self.top + self.height - radius - 1))]

def calibration_pixels(points, screen_size):
    result = []
    for point in points:
        if len(point) != 2 or not all((math.isfinite(float(v)) for v in point)):
            raise ValueError('SDK returned invalid calibration coordinates')
        result.append(tuple((int(float(v) * size) if float(v) <= 1 else int(float(v)) for v, size in zip(point, screen_size))))
    if not result:
        raise ValueError('SDK returned no calibration points')
    return result

def require_visible_targets(points, viewport, radius):
    outside = [p for p in points if not viewport.contains(p, radius)]
    if outside:
        raise RuntimeError(f'Calibration targets are outside the visible window: {outside}. Do not scale or silently move native targets. Restore the primary 1920x1080 display/work area and reopen.')

def fit_image(image_size, client_size):
    factor = min(client_size[0] / image_size[0], client_size[1] / image_size[1])
    return tuple((max(1, int(round(v * factor))) for v in image_size))

def image_layout(viewport, displayed_size, source_size):
    width, height = map(float, displayed_size)
    return dict(left=viewport.left + (viewport.width - width) / 2, top=viewport.top + (viewport.height - height) / 2, width=width, height=height, source_width=source_size[0], source_height=source_size[1])

def valid_gaze(sample):
    try:
        status, x, y = sample
        return int(status) == 1 and math.isfinite(float(x)) and math.isfinite(float(y))
    except (ValueError, TypeError, OverflowError):
        return False

class FramePacer:

    def __init__(self, fps=60, clock=time.perf_counter, sleeper=time.sleep):
        if not math.isfinite(fps) or not 10 <= fps <= 60:
            raise ValueError('Rendering rate must be between 10 and 60 Hz')
        self.period, self.clock, self.sleeper = (1 / fps, clock, sleeper)
        self.last = None

    def wait(self):
        now = self.clock()
        if self.last is not None:
            delay = self.period - (now - self.last)
            if delay > 0:
                self.sleeper(delay)
        self.last = self.clock()

def checked_return(name, value):
    if value != 0:
        raise RuntimeError(f'{name} returned {value!r}; success requires code 0')
import ctypes
import sys
if sys.platform == 'win32':
    from ctypes import wintypes as w

    class MONITORINFO(ctypes.Structure):
        _fields_ = [('cbSize', w.DWORD), ('rcMonitor', w.RECT), ('rcWork', w.RECT), ('dwFlags', w.DWORD)]
else:
    w = None
    MONITORINFO = None

class Desktop:

    def __init__(self, strict=True):
        self.strict = bool(strict)
        self.api = ctypes.WinDLL('user32', use_last_error=True)
        bindings = [('GetClientRect', [w.HWND, ctypes.POINTER(w.RECT)], w.BOOL), ('ClientToScreen', [w.HWND, ctypes.POINTER(w.POINT)], w.BOOL), ('MonitorFromPoint', [w.POINT, w.DWORD], w.HANDLE), ('MonitorFromWindow', [w.HWND, w.DWORD], w.HANDLE), ('GetMonitorInfoW', [w.HANDLE, ctypes.POINTER(MONITORINFO)], w.BOOL), ('AdjustWindowRectEx', [ctypes.POINTER(w.RECT), w.DWORD, w.BOOL, w.DWORD], w.BOOL), ('SetWindowPos', [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT], w.BOOL)]
        for name, args, result in bindings:
            fn = getattr(self.api, name)
            fn.argtypes, fn.restype = (args, result)
        self.get_style = getattr(self.api, 'GetWindowLongPtrW', self.api.GetWindowLongW)
        self.get_style.argtypes, self.get_style.restype = ([w.HWND, ctypes.c_int], ctypes.c_ssize_t)
        self.primary = self.api.MonitorFromPoint(w.POINT(0, 0), 1)
        self.info = self.monitor_info(self.primary)
        rect = self.info.rcMonitor
        self.screen_size = (rect.right - rect.left, rect.bottom - rect.top)
        if self.strict and ((rect.left, rect.top) != (0, 0) or self.screen_size != (1920, 1080)):
            raise RuntimeError('This native SDK profile requires the primary panel at 1920x1080')

    def monitor_info(self, monitor):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(info)
        if not self.api.GetMonitorInfoW(monitor, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        return info

    @staticmethod
    def handle(win):
        return win.backend.winHandle._hwnd

    def viewport(self, win):
        hwnd = self.handle(win)
        rect, origin = (w.RECT(), w.POINT(0, 0))
        if not (self.api.GetClientRect(hwnd, ctypes.byref(rect)) and self.api.ClientToScreen(hwnd, ctypes.byref(origin))):
            raise ctypes.WinError(ctypes.get_last_error())
        if self.strict and self.api.MonitorFromWindow(hwnd, 2) != self.primary:
            raise RuntimeError('Keep the experiment on the primary eye-tracker panel')
        width, height = (rect.right, rect.bottom)
        if self.strict and tuple(map(int, win.size)) != (width, height):
            raise RuntimeError('PsychoPy/client pixels differ; check display DPI and resolution')
        if self.strict and (not getattr(win, 'fullscr', False) or (origin.x, origin.y, width, height) != (0, 0, 1920, 1080)):
            raise RuntimeError('The clean task requires fullscreen 1920x1080 on the primary panel')
        if not self.strict:
            win_w, win_h = map(int, win.size)
            return Viewport(0, 0, win_w, win_h, win_w, win_h)
        return Viewport(0, 0, width, height, *self.screen_size)

def setup_process_dpi():
    api = ctypes.WinDLL('user32', use_last_error=True)
    fn = api.SetProcessDpiAwarenessContext
    fn.argtypes, fn.restype = ([w.HANDLE], w.BOOL)
    requested = bool(fn(ctypes.c_void_p(-4)))
    get = api.GetThreadDpiAwarenessContext
    get.argtypes, get.restype = ([], w.HANDLE)
    awareness = api.GetAwarenessFromDpiAwarenessContext
    awareness.argtypes, awareness.restype = ([w.HANDLE], ctypes.c_int)
    actual = int(awareness(get()))
    if actual != 2:
        raise RuntimeError('Per-monitor DPI awareness is required for physical calibration pixels')
    return dict(requested_per_monitor_v2=requested, actual_awareness=actual)

def finish_recording(tracker, recording_started, data_path):
    import logging
    errors = []
    if tracker is None:
        return errors
    if recording_started:
        try:
            checked_return('stop_sampling', tracker.stop_sampling())
        except Exception as exc:
            errors.append(f'stop_sampling: {exc}')
            logging.exception('Could not stop sampling; native save skipped')
        else:
            try:
                checked_return('save_data', tracker.save_data(str(data_path)))
            except Exception as exc:
                errors.append(f'save_data: {exc}')
                logging.exception('Could not save eye tracking data')
    try:
        checked_return('release', tracker.release())
    except Exception as exc:
        errors.append(f'release: {exc}')
        logging.exception('Could not release tracker')
    return errors
