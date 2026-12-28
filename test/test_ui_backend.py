# _*_ coding: utf-8 _*_
# Tests for the UIBackend abstraction and its concrete implementations.

import numpy as np
import pytest

from pupilio.ui_backend import UIBackend


class TestUIBackendContract:
    """The base class must refuse to draw, so a partial backend fails loudly."""

    @pytest.fixture
    def backend(self):
        return UIBackend(win=None)

    @pytest.mark.parametrize(
        "method, args",
        [
            ("draw_circle", (0, 0, 10, (255, 0, 0))),
            ("draw_line", (0, 0, 10, 10, (255, 0, 0), 1)),
            ("draw_image", ("path.png", (0, 0, 10, 10))),
            ("draw_texture", (np.zeros((4, 4, 3), dtype=np.uint8), (0, 0, 10, 10))),
            ("draw_rect", ((0, 0, 10, 10), (255, 0, 0), 1)),
            ("draw_text", ("hi", "Arial", 12, (0, 0, 0), (0, 0, 10, 10))),
            ("get_screen_size", ()),
            ("before_draw", ((255, 255, 255),)),
            ("after_draw", ()),
            ("check_action", ()),
            ("clear_events", ()),
            ("set_mouse_visible", (True,)),
        ],
    )
    def test_every_drawing_operation_must_be_overridden(self, backend, method, args):
        with pytest.raises(NotImplementedError):
            getattr(backend, method)(*args)

    def test_stores_the_window(self):
        sentinel = object()
        assert UIBackend(win=sentinel).win is sentinel


class TestPyGameUIBackend:
    @pytest.fixture
    def backend(self, pygame_screen):
        from pupilio.ui_backend import PyGameUIBackend

        return PyGameUIBackend(pygame_screen)

    def test_reports_the_surface_size(self, backend):
        assert backend.get_screen_size() == (800, 600)

    def test_frame_can_be_started_and_presented(self, backend):
        backend.before_draw((255, 255, 255))
        backend.after_draw()

    def test_background_colour_is_applied(self, backend, pygame_screen):
        backend.before_draw((255, 0, 0))
        assert pygame_screen.get_at((10, 10))[:3] == (255, 0, 0)

    @pytest.mark.parametrize("line_width", [0, 1, 6])
    def test_draw_circle(self, backend, line_width):
        backend.draw_circle(400, 300, 50, (0, 255, 0), line_width)

    def test_draw_line(self, backend):
        backend.draw_line(0, 0, 800, 600, (0, 0, 0), 2)

    @pytest.mark.parametrize("line_width", [0, 1, 6])
    def test_draw_rect(self, backend, line_width):
        backend.draw_rect((100, 100, 200, 150), (255, 0, 0), line_width)

    @pytest.mark.parametrize("color", [(16, 185, 129), (16, 185, 129, 128)])
    def test_draw_rounded_rect_and_alpha_circle(self, backend, color):
        backend.draw_rounded_rect((100, 100, 200, 60), color, radius=14, line_width=0)
        backend.draw_rounded_rect((100, 100, 200, 60), color, radius=14, line_width=2)
        backend.draw_circle(200, 130, 12, color, line_width=0)

    def test_translucent_circle_preserves_linear_alpha_and_caches(self, backend, pygame_screen):
        # Regression test: pygame.gfxdraw.filled_circle on a SRCALPHA surface
        # previously squared alpha (a^2 / 255), turning alpha=72 into ~20.
        backend.before_draw((255, 255, 255))
        backend.draw_circle(200, 200, 24, (0, 0, 0, 72), line_width=0)
        r, g, b = pygame_screen.get_at((200, 200))[:3]
        expected = round(255 * (1.0 - 72.0 / 255.0))  # 183 (old gfxdraw bug gave ~235)
        assert abs(r - expected) <= 6, f"expected ~{expected}, got ({r}, {g}, {b})"
        assert abs(g - expected) <= 6
        assert abs(b - expected) <= 6

        # Identical translucent circle hits cache; oversized radius is safely ignored.
        backend.draw_circle(250, 200, 24, (0, 0, 0, 72), line_width=0)
        assert len(backend._circle_cache) == 1
        backend.draw_circle(200, 200, 50000, (0, 0, 0, 72), line_width=0)

    @pytest.mark.parametrize("align", ["center", "left", "right"])
    def test_draw_text_alignments(self, backend, align):
        backend.draw_text("Pupilio", "Arial", 24, (0, 0, 0), (100, 100, 400, 40), align)

    def test_draw_text_falls_back_when_the_font_is_missing(self, backend):
        # Calibration must still render if the configured font is unavailable.
        backend.draw_text("x", "NoSuchFontExists12345", 20, (0, 0, 0), (0, 0, 100, 40))

    def test_draw_texture_from_an_array(self, backend):
        image = np.random.randint(0, 255, (64, 64, 3), dtype=np.uint8)
        backend.draw_texture(image, (10, 10, 128, 128))

    def test_draw_texture_scales_to_the_target_rect(self, backend):
        image = np.zeros((32, 16, 3), dtype=np.uint8)
        backend.draw_texture(image, (0, 0, 200, 100))

    def test_draw_texture_preserves_colour_channels(self, backend, pygame_screen):
        # core._process_images builds its frames with cv2, which produces BGR
        # arrays. pygame.surfarray.make_surface interprets the last axis as RGB.
        # Without the BGR->RGB conversion inside draw_texture, red and blue come
        # out swapped in the eye preview. A pure-blue pixel in BGR (B=255) must
        # therefore land as pure blue on the destination surface.
        blue_bgr = np.zeros((4, 4, 3), dtype=np.uint8)
        blue_bgr[:, :, 0] = 255  # blue channel in BGR order

        backend.before_draw((0, 0, 0))
        backend.draw_texture(blue_bgr, (100, 100, 4, 4))

        r, g, b = pygame_screen.get_at((102, 102))[:3]
        assert b > 200, f"expected a blue-dominant pixel, got ({r}, {g}, {b})"
        assert r < 50, f"expected red near zero (channels swapped?), got ({r}, {g}, {b})"

    def test_draw_image_caches_by_path(self, backend):
        from pupilio.default_config import DefaultConfig

        target = DefaultConfig().cali_target_img
        backend.draw_image(target, (100, 100, 60, 60))
        backend.draw_image(target, (200, 200, 30, 30))

        assert list(backend._image_cache) == [target]

    def test_no_action_reported_when_nothing_is_pressed(self, backend):
        import pygame

        pygame.event.clear()
        assert backend.check_action() is None

    @pytest.mark.parametrize(
        "key, expected",
        [
            ("K_RETURN", "continue"),
            ("K_SPACE", "continue"),
            ("K_BACKSPACE", "previous"),
            ("K_r", "recali"),
            ("K_q", "quit"),
            ("K_ESCAPE", "quit"),
            ("K_p", "toggle_preview"),
        ],
    )
    def test_keyboard_actions(self, backend, key, expected):
        import pygame

        pygame.event.clear()
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=getattr(pygame, key)))
        assert backend.check_action() == expected

    @pytest.mark.parametrize("button, expected", [(1, "continue"), (3, "recali")])
    def test_mouse_actions(self, backend, button, expected):
        import pygame

        pygame.event.clear()
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, button=button))
        assert backend.check_action() == expected

    def test_quit_event_is_honoured(self, backend):
        import pygame

        pygame.event.clear()
        pygame.event.post(pygame.event.Event(pygame.QUIT))
        assert backend.check_action() == "quit"

    def test_unrelated_keys_are_ignored(self, backend):
        import pygame

        pygame.event.clear()
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_a))
        assert backend.check_action() is None

    def test_clear_events_drops_buffered_input(self, backend):
        # A key pressed during a previous phase must not dismiss the next screen.
        import pygame

        pygame.event.clear()
        pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN))

        backend.clear_events()

        assert backend.check_action() is None


class TestPsychoPyUIBackend:
    """PsychoPy is an optional, display-hungry dependency, so coverage is light."""

    def test_pixel_to_psychopy_coordinate_centres_the_origin(self):
        pytest.importorskip("psychopy")
        from pupilio.ui_backend import PsychoPyUIBackend

        class FakeWindow:
            size = (1920, 1080)

        class FakeBackend:
            win = FakeWindow()
            pixel_to_psychopy_coordinate = PsychoPyUIBackend.pixel_to_psychopy_coordinate

        backend = FakeBackend()

        assert backend.pixel_to_psychopy_coordinate(960, 540) == (0, 0)
        assert backend.pixel_to_psychopy_coordinate(0, 0) == (-960, 540)
        assert backend.pixel_to_psychopy_coordinate(1920, 1080) == (960, -540)

    def test_rgba_opacity_survives_psychopy_color_assignment_reset(self):
        # Regression test: PsychoPy's ShapeStim resets Color.alpha to 1.0 whenever
        # fillColor or lineColor is assigned. draw_circle / draw_rect /
        # draw_rounded_rect must assign colors BEFORE opacity.
        from collections import OrderedDict
        from pupilio.ui_backend import PsychoPyUIBackend

        class AlphaResettingStim:
            def __init__(self):
                self._opacity = 1.0
                self.drawn_opacities = []
                self.pos = (0, 0)
                self.size = (0, 0)
                self.vertices = []
                self.lineWidth = 1

            @property
            def opacity(self):
                return self._opacity

            @opacity.setter
            def opacity(self, value):
                self._opacity = value

            @property
            def fillColor(self):
                return None

            @fillColor.setter
            def fillColor(self, value):
                self._opacity = 1.0  # Mimics real PsychoPy Color.alpha reset

            @property
            def lineColor(self):
                return None

            @lineColor.setter
            def lineColor(self, value):
                self._opacity = 1.0  # Mimics real PsychoPy Color.alpha reset

            def draw(self):
                self.drawn_opacities.append(self._opacity)

        class FakeWindow:
            size = (1920, 1080)

        backend = PsychoPyUIBackend.__new__(PsychoPyUIBackend)
        backend.win = FakeWindow()
        backend.viewport = None
        backend.circle_stim = AlphaResettingStim()
        backend.rect_stim = AlphaResettingStim()
        backend.rounded_rect_stim = AlphaResettingStim()
        backend._rounded_rect_vert_cache = OrderedDict()

        expected = 18.0 / 255.0
        backend.draw_circle(100, 100, 15, (15, 23, 42, 18), line_width=0)
        backend.draw_rect((10, 10, 100, 40), (15, 23, 42, 18), line_width=0)
        backend.draw_rounded_rect((10, 10, 100, 40), (15, 23, 42, 18), radius=10, line_width=0)

        assert backend.circle_stim.drawn_opacities == [pytest.approx(expected)]
        assert backend.rect_stim.drawn_opacities == [pytest.approx(expected)]
        assert backend.rounded_rect_stim.drawn_opacities == [pytest.approx(expected)]

    def test_psychopy_caches_rounded_rect_stims_and_dynamic_cm_text(self):
        from collections import OrderedDict
        from types import SimpleNamespace
        from pupilio.ui_backend import PsychoPyUIBackend

        created_shapes = []
        created_texts = []

        class StubShape:
            def __init__(self, win, vertices=None, **kw):
                created_shapes.append(len(vertices))
                self.vertices = vertices
                self.pos = (0, 0)
                self.lineColor = None
                self.fillColor = None
                self.opacity = 1.0
                self.lineWidth = 1

            def draw(self):
                pass

        class StubText:
            def __init__(self, win, text="", color=(0, 0, 0), **kw):
                created_texts.append(text)
                self.text = text
                self.color = color
                self.pos = (0, 0)

            def draw(self):
                pass

        backend = PsychoPyUIBackend.__new__(PsychoPyUIBackend)
        backend.win = SimpleNamespace(size=(1920, 1080))
        backend.viewport = None
        backend.visual = SimpleNamespace(ShapeStim=StubShape, TextStim=StubText)
        backend._rounded_rect_vert_cache = OrderedDict()
        backend._rounded_rect_stims = OrderedDict()
        backend.text_slots = OrderedDict()

        # Drawing same rounded-rect geometry 10 times creates only 1 ShapeStim (zero GLU re-triangulation)
        for _ in range(10):
            backend.draw_rounded_rect((100, 100, 640, 116), (248, 250, 252), radius=18)
        assert len(created_shapes) == 1

        # Static ruler ticks stay in separate cached slots; dynamic "XX.X cm" values reuse ONE TextStim!
        backend.draw_text("50 cm", "Microsoft YaHei UI", 13, (5, 150, 105), (0, 0, 64, 20), align="center")
        backend.draw_text("70 cm", "Microsoft YaHei UI", 13, (5, 150, 105), (100, 0, 64, 20), align="center")
        for v in ("58.1 cm", "58.2 cm", "58.3 cm", "60.0 cm", "-- cm"):
            backend.draw_text(v, "Microsoft YaHei UI", 23, (15, 23, 42), (400, 0, 138, 32), align="right")

        assert len(created_texts) == 3  # 50 cm, 70 cm, and ONE shared dynamic cm slot
        assert len(backend.text_slots) == 3

