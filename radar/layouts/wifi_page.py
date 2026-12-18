"""Wi-Fi setup page for the Cockpit layout: network list and an on-screen
keyboard, in the active palette. Passwords are drawn with Obel Mono Masked."""

import time

import pygame

from ..wifi_ui import ROWS_PER_PAGE
from .base import dots

W = 1024
WPANEL = pygame.Rect(16, 100, 992, 398)      # list page; lines up with the soft keys
X0, X1 = WPANEL.x + 18, WPANEL.right - 18
TITLE_Y = WPANEL.y + 37
ROW_Y0, ROW_H = 152, 62
# entry page: no greeting header, so the keys can be big enough for a thumb
BOX = pygame.Rect(16, 60, 992, 62)
KB_Y0, KB_ROW_H, KB_GAP = 160, 62, 7
KB_X0, KB_X1 = 16, W - 16


def wifi_softkeys(ui):
    if ui.mode == "list":
        return [("RESCAN", "RESCAN"), ("OTHER", "OTHER"), ("PG_UP", "PAGE ▲"),
                ("PG_DN", "PAGE ▼"), ("RADAR", "SKIP" if ui.reason == "setup" else "RADAR")]
    if ui.field == "ssid":
        return [("CANCEL", "CANCEL"), ("", ""), ("", ""), ("", ""), ("NEXT", "NEXT")]
    return [("CANCEL", "CANCEL"), ("SHOW", "HIDE" if ui.show else "SHOW"), ("", ""), ("", ""),
            ("CONNECT", "CONNECT")]


class WifiPage:
    """Mixin for Cockpit (uses self.f, self._buttons, self._role, ...)."""

    def _render_wifi(self, frame, v):
        th, st, ui = v.theme, v.wifi, v.wifi_ui
        frame.fill(th.bg)
        if ui.mode != "list":
            self._wifi_entry(frame, v)
            return
        lost = ui.reason == "lost" and not st.connected
        self._header_text(frame, v)
        if st.connected:
            self._sub_header(frame, th, f"WI-FI · CONNECTED · {st.ssid.upper()}"[:40])
        else:
            self._sub_header(frame, th, "WI-FI · NOT CONNECTED", "warn")
        if lost:
            # under the time, level with the sub-header
            r = self.f.text("WI-FI LOST", 19, th.warn, "bold", 2).blit(frame, 996, 81, "right")
            self.f.text("RADAR RESUMES WHEN BACK ONLINE ·", 15, th.dim, "regular", 2).blit(
                frame, r.left - 12, 81, "right")
        elif ui.reason == "boot" and not st.connected:
            r = self.f.text("NO WI-FI", 19, th.warn, "bold", 2).blit(frame, 996, 81, "right")
            self.f.text("RADAR STARTS WHEN CONNECTED ·", 15, th.dim, "regular", 2).blit(
                frame, r.left - 12, 81, "right")
        elif ui.reason == "setup" and not st.connected:
            r = self.f.text("WELCOME ABOARD", 19, th.active, "bold", 2).blit(frame, 996, 81, "right")
            self.f.text("CONNECT, THEN SETUP STARTS ·", 15, th.dim, "regular", 2).blit(
                frame, r.left - 12, 81, "right")
        pygame.draw.rect(frame, th.panel_bg, WPANEL)
        pygame.draw.rect(frame, th.panel_border, WPANEL, 2)
        self._wifi_list(frame, v)

    @staticmethod
    def _wifi_status(th, st):
        if st.busy:
            return f"{st.busy} {dots(time.monotonic())}", th.label
        if st.message:
            return st.message, th.warn if st.error else th.active
        return None, None

    def _wifi_list(self, frame, v):
        th, st, ui = v.theme, v.wifi, v.wifi_ui
        nets = list(st.networks)
        pages = ui.pages(len(nets))
        ui.page = min(ui.page, pages - 1)
        self.f.text("WI-FI NETWORKS", 26, th.active, "extrabold", 2).blit(frame, X0, TITLE_Y)
        right, col = self._wifi_status(th, st)
        if right is None:
            right, col = (f"SCANNING {dots(time.monotonic())}" if st.scanning else f"{ui.page + 1}/{pages}"), th.label
        self.f.text(right, 15, col, "bold", 2).blit(frame, X1, TITLE_Y, "right")
        shown = nets[ui.page * ROWS_PER_PAGE:(ui.page + 1) * ROWS_PER_PAGE]
        if not shown:
            msg = "SEARCHING FOR NETWORKS" if st.scanning else "NO NETWORKS FOUND · TAP RESCAN"
            self.f.text(msg, 22, th.dim, "bold", 2).blit(frame, X0, ROW_Y0 + 50)
        for i, n in enumerate(shown):
            top = ROW_Y0 + i * ROW_H
            row = pygame.Rect(X0 - 6, top, X1 - X0 + 12, ROW_H)
            name_col = th.active if n.in_use else th.text
            self.f.text(n.ssid.upper()[:26], 26, name_col, "bold", 1).blit_middle(
                frame, X0, row.centery)
            x = X1 - 66
            self._signal_bars(frame, th, n.signal, x + 14, row.centery)
            tags = []
            if n.in_use:
                tags.append(("CONNECTED", th.active))
            elif n.saved:
                tags.append(("SAVED", th.label))
            if not n.secure:
                tags.append(("OPEN", th.dim))
            for text, col in tags:
                t = self.f.text(text, 15, col, "bold", 2)
                t.blit_middle(frame, x - 14, row.centery, "right")
                x -= t.width + 28
            if n.saved:
                pending = v.forget_pending == n.ssid
                t = self.f.text("TAP AGAIN TO FORGET" if pending else "FORGET", 15, th.warn,
                                "bold", 2)
                r = t.blit_middle(frame, x - 14, row.centery, "right")
                fr = r.inflate(32, ROW_H - r.height - 4)
                self._buttons.append((fr, ("wifi_forget", n.ssid)))
                row.width = fr.x - row.x
            self._buttons.append((row, ("wifi_net", n.ssid)))
            pygame.draw.line(frame, th.rule, (X0 - 6, top + ROW_H - 1), (X1 + 6, top + ROW_H - 1))
        self.f.text("SAVED NETWORKS RECONNECT ON THEIR OWN", 14, th.dim, "regular", 2).blit(
            frame, X0, WPANEL.bottom - 12)

    def _signal_bars(self, frame, th, signal, x, cy):
        bars = 0 if signal <= 0 else 1 + min(3, signal // 25)
        for b in range(4):
            h = 8 + b * 7
            r = pygame.Rect(x + b * 12, cy + 15 - h, 8, h)
            if b < bars:
                pygame.draw.rect(frame, th.label, r)
            else:
                pygame.draw.rect(frame, th.panel_border, r, 1)

    def _wifi_entry(self, frame, v):
        th, st, ui = v.theme, v.wifi, v.wifi_ui
        if ui.field == "ssid":
            title, label = "OTHER NETWORK", "NETWORK NAME"
        else:
            title, label = f"JOIN {ui.ssid.upper()}"[:34], "PASSWORD"
        self.f.text(title, 26, th.active, "extrabold", 2).blit(frame, 28, 44)
        self.f.text(label, 15, th.label, "bold", 2).blit(frame, 996, 44, "right")
        box = BOX
        pygame.draw.rect(frame, th.key_bg, box)
        pygame.draw.rect(frame, th.panel_border, box, 1)
        shown = ui.display_text()
        masked = ui.field == "password"
        weight = "masked" if masked else "bold"
        t = self.f.text(shown, 32, th.text, weight, 2)
        while t.width > box.width - 60 and shown:  # long input: show the end
            shown = shown[1:]
            t = self.f.text(shown, 32, th.text, weight, 2)
        tx = box.x + 16
        t.blit_middle(frame, tx, box.centery)
        if (pygame.time.get_ticks() // 530) % 2 == 0:
            cx = tx + t.width + (8 if shown else 0)
            pygame.draw.rect(frame, th.active, pygame.Rect(round(cx), box.centery - 17, 18, 34))
        if not ui.text:
            hint = "TYPE THE NAME EXACTLY" if ui.field == "ssid" else \
                "LEAVE EMPTY FOR AN OPEN NETWORK"
            self.f.text(hint, 15, th.dim, "regular", 2).blit(frame, box.right - 16,
                                                            box.centery + 5, "right")
        text, col = self._wifi_status(th, st)
        if text:
            self.f.text(text, 15, col, "bold", 2).blit(frame, 28, 146)
        self._keyboard(frame, th, ui)

    def _keyboard(self, frame, th, ui):
        rows = ui.rows()
        unit = (KB_X1 - KB_X0 - 9 * KB_GAP) / 10
        for r, row in enumerate(rows):
            units = sum(u for _, u in row)
            x = KB_X0 + (10 - units) * (unit + KB_GAP) / 2
            y = KB_Y0 + r * (KB_ROW_H + KB_GAP)
            for key, u in row:
                w = u * unit + (u - 1) * KB_GAP
                rect = pygame.Rect(round(x), round(y), round(w), KB_ROW_H)
                on = key == "SHIFT" and ui.shift
                pygame.draw.rect(frame, th.key_bg, rect)
                pygame.draw.rect(frame, th.active if on else th.key_border, rect, 2)
                label = {"BKSP": "⌫ DEL", "SPACE": "SPACE"}.get(key, ui.label(key))
                if key == "SHIFT":
                    label = "▲ SHIFT"
                size = 17 if len(label) > 1 else 28
                col = th.active if on else th.key_text
                self.f.text(label, size, col, "bold", 1 if len(label) > 1 else 0).blit_middle(
                    frame, rect.centerx, rect.centery, "center")
                self._buttons.append((rect.inflate(KB_GAP, KB_GAP), ("kbd", key)))
                x += w + KB_GAP
