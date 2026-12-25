"""Power page for the Cockpit layout (MENU → POWER): sleep the screen or shut
the radar down, each a big button with what it does written on it. Also the
"shutting down" screen shown just before power off."""

import pygame

X0 = 48                                  # text inside the cards
CARD_X, CARD_W, CARD_H = 16, 992, 186
CARD_Y = (100, 100 + CARD_H + 12)        # SLEEP, SHUT DOWN


def power_softkeys(screen):
    if screen == "shutdown":
        return []
    return [("CANCEL", "<RETURN"), ("", "", 4)]


def power_cards():
    """[(key, rect)]: SLEEP and SHUT DOWN are big buttons, like START OVER's."""
    return [(key, pygame.Rect(CARD_X, y, CARD_W, CARD_H))
            for key, y in zip(("SLEEP", "SHUTDOWN"), CARD_Y)]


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
        wake = (f"WAKES ON ITS OWN AT {s.get('wake_time', '06:00')}"
                if s.get("sleep_enabled", True) else "STAYS OFF UNTIL TAPPED")
        text = {"SLEEP": ("SLEEP>", th.active, th.key_border,
                          ["TURNS THE SCREEN OFF. TAP IT TO WAKE IT UP.", wake]),
                "SHUTDOWN": ("SHUT DOWN>", th.warn, th.warn,
                             ["TURNS THE RADAR OFF COMPLETELY.",
                              "TO TURN IT BACK ON, UNPLUG IT AND PLUG IT BACK IN."])}
        for key, r in power_cards():
            title, tcol, bcol, lines = text[key]
            on = v.pressed == key
            pygame.draw.rect(frame, th.key_bg, r)
            pygame.draw.rect(frame, bcol, r, 3 if on else 2)
            self.f.text(title, 30, tcol, "extrabold", 2).blit(frame, X0, r.y + 52)
            for i, line in enumerate(lines):
                self.f.text(line, 20, th.text, "bold", 1).blit(frame, X0, r.y + 96 + i * 30)
            self._buttons.append((r, ("key", key)))

        if v.power_msg:
            r = power_cards()[1][1]
            self.f.text(v.power_msg, 17, th.warn, "bold", 2).blit(frame, r.right - 24,
                                                                  r.bottom - 20, "right")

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
