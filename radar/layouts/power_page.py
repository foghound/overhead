"""Power page for the Cockpit layout (MENU → POWER): sleep the screen or shut
the radar down. Also the "shutting down" screen shown just before power off."""

import pygame

PPANEL = pygame.Rect(16, 100, 992, 398)
X0 = PPANEL.x + 18


def power_softkeys(screen):
    if screen == "shutdown":
        return []
    return [("CANCEL", "CANCEL"), ("", ""), ("SLEEP", "SLEEP"), ("", ""),
            ("SHUTDOWN", "SHUT DOWN")]


class PowerPage:
    """Mixin for Cockpit (uses self.f, self._header_text, ...)."""

    def _render_power(self, frame, v):
        th, s = v.theme, v.settings
        frame.fill(th.bg)
        if v.screen == "shutdown":
            self._render_shutdown(frame, v)
            return
        self._header_text(frame, v)
        self._sub_header(frame, th, "POWER")
        pygame.draw.rect(frame, th.panel_bg, PPANEL)
        pygame.draw.rect(frame, th.panel_border, PPANEL, 2)

        y = 150
        self.f.text("SLEEP", 32, th.active, "extrabold", 2).blit(frame, X0, y)
        wake = (f"WAKES ON ITS OWN AT {s.get('wake_time', '06:00')}"
                if s.get("sleep_enabled", True) else "STAYS OFF UNTIL TAPPED")
        for i, line in enumerate(["TURNS THE SCREEN OFF. TAP IT TO WAKE IT UP.", wake]):
            self.f.text(line, 20, th.text, "bold", 1).blit(frame, X0, y + 40 + i * 30)

        pygame.draw.line(frame, th.rule, (X0, 262), (PPANEL.right - 18, 262))

        y = 312
        self.f.text("SHUT DOWN", 32, th.warn, "extrabold", 2).blit(frame, X0, y)
        for i, line in enumerate(["TURNS THE RADAR OFF COMPLETELY.",
                                  "TO TURN IT BACK ON, UNPLUG IT AND PLUG IT BACK IN."]):
            self.f.text(line, 20, th.text, "bold", 1).blit(frame, X0, y + 40 + i * 30)

        if v.power_msg:
            self.f.text(v.power_msg, 17, th.warn, "bold", 2).blit(frame, X0, PPANEL.bottom - 16)

    def _render_shutdown(self, frame, v):
        th = v.theme
        cx = frame.get_width() // 2
        self.f.text("SHUTTING DOWN", 46, th.warn, "extrabold", 4).blit(frame, cx, 260, "center")
        self.f.text("TO TURN THE RADAR BACK ON,", 24, th.text, "bold", 2).blit(
            frame, cx, 336, "center")
        self.f.text("UNPLUG IT AND PLUG IT BACK IN.", 24, th.text, "bold", 2).blit(
            frame, cx, 372, "center")
        if v.power_msg:
            self.f.text(v.power_msg, 17, th.dim, "bold", 2).blit(frame, cx, 440, "center")
