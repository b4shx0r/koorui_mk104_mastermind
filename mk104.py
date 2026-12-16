import argparse
import colorsys
import ctypes
import math
import json
import os
import subprocess
from queue import Empty, SimpleQueue
from pathlib import Path
import sys
import time
from threading import Thread
import tkinter as tk
from tkinter import colorchooser, messagebox, ttk
import winreg

sys.path.insert(0, str(Path(__file__).with_name("vendor")))
import hid
from PIL import Image, ImageDraw, ImageTk
import pystray


TRANSLATIONS = json.loads(Path(__file__).with_name("translations.json").read_text(encoding="utf-8"))

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "KOORUI MK104 Mastermind"
RUN_NAME = "KOORUI MK104 RGB"
SETTINGS = Path(os.environ["LOCALAPPDATA"]) / "MK104 RGB" / "settings.json"


def autostart_command():
    if getattr(sys, "frozen", False):
        return subprocess.list2cmdline([sys.executable, "--tray"])
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return subprocess.list2cmdline([str(pythonw), str(Path(__file__).resolve()), "--tray"])


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_NAME)[0] == autostart_command()
    except FileNotFoundError:
        return False


def set_autostart(enabled):
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_NAME)
            except FileNotFoundError:
                pass


def send(device, command, size=0, data=b"", offset=0):
    report = bytearray(64)
    report[0] = 4
    report[3:5] = bytes((command, size))
    report[5:7] = offset.to_bytes(2, "little")
    report[8:8 + len(data)] = data
    report[1:3] = sum(report[3:]).to_bytes(2, "little")
    if device.write(bytes(report)) != len(report):
        raise OSError("Die Tastatur hat den HID-Bericht nicht angenommen.")
    return report


def read_lighting(device):
    device.set_nonblocking(1)
    for _ in range(32):
        if not device.read(64):
            break
    device.set_nonblocking(0)
    request = send(device, 5, 8)
    deadline = time.monotonic() + 1
    while time.monotonic() < deadline:
        reply = bytes(device.read(64, max(1, int((deadline - time.monotonic()) * 1000))))
        if len(reply) == 64 and reply[:7] == request[:7]:
            if reply[7]:
                raise OSError(f"Die MK104 meldet Fehlercode {reply[7]}.")
            return reply[8:16]
    raise OSError("Die MK104 antwortet nicht auf die Beleuchtungsabfrage.")


class UnsupportedKeyboard(OSError):
    pass


def open_keyboard():
    matches = [
        item for item in hid.enumerate(0x320F, 0x505B)
        if (item["release_number"], item["interface_number"],
            item["usage_page"], item["usage"]) == (0x0104, 1, 0xFF1C, 0x92)
        and item.get("manufacturer_string") == "Evision"
        and item.get("product_string") == "RGB Keyboard"
    ]
    if len(matches) != 1:
        raise UnsupportedKeyboard
    device = hid.device()
    device.open_path(matches[0]["path"])
    return device


WAVES = ("Links → Rechts", "Rechts → Links", "Außen → Mitte")

# The MK104 live LED table groups the main block into eight slots per column.
# The final two groups contain the navigation and numpad LEDs.
LED_X = tuple(
    column / 20
    for column in (
        *(index // 8 for index in range(112)),
        14, 14, 14, 14, 15, 15, 19, 20,
        16, 16, 16, 16, 17, 16, 20, 20,
    )
)


# USB usages from this MK104's live LED order. Values above 255 are modifiers.
LED_KEYS = (
    0x29, 0x35, 0x2B, 0x39, 0x102, 0x101, 0x53, 0,
    0x3A, 0x1E, 0x14, 0x04, 0x64, 0x108, 0x54, 0,
    0x3B, 0x1F, 0x1A, 0x16, 0x1D, 0x104, 0x55, 0,
    0x3C, 0x20, 0x08, 0x07, 0x1B, 0x91, 0x56, 0,
    0x3D, 0x21, 0x15, 0x09, 0x06, 0x8B, 0x5F, 0,
    0x3E, 0x22, 0x17, 0x0A, 0x19, 0x2C, 0x60, 0,
    0x3F, 0x23, 0x1C, 0x0B, 0x05, 0x8A, 0x61, 0,
    0x40, 0x24, 0x18, 0x0D, 0x11, 0x88, 0x5C, 0,
    0x41, 0x25, 0x0C, 0x0E, 0x10, 0x90, 0x5D, 0,
    0x42, 0x26, 0x12, 0x0F, 0x36, 0x140, 0x5E, 0,
    0x43, 0x27, 0x13, 0x33, 0x37, 0, 0x57, 0,
    0x44, 0x2D, 0x2F, 0x34, 0x38, 0x65, 0x5A, 0,
    0x45, 0x2E, 0x30, 0x32, 0x87, 0x110, 0x5B, 0,
    0x46, 0x2A, 0x31, 0x28, 0x120, 0x50, 0x62, 0,
    0x47, 0x49, 0x4C, 0x4B, 0x52, 0x51, 0x63, 0x89,
    0x48, 0x4A, 0x4D, 0x4E, 0x59, 0x4F, 0x58, 0x85,
)
MIDDLE_ROW = (0x39, 0x04, 0x16, 0x07, 0x09, 0x0A, 0x0B, 0x0D,
              0x0E, 0x0F, 0x33, 0x34, 0x32, 0x28)
LETTER_ROWS = (
    (0x14, 0x1A, 0x08, 0x15, 0x17, 0x1C, 0x18, 0x0C, 0x12, 0x13, 0x2F, 0x30),
    (0x04, 0x16, 0x07, 0x09, 0x0A, 0x0B, 0x0D, 0x0E, 0x0F, 0x33, 0x34),
    (0x1D, 0x1B, 0x06, 0x19, 0x05, 0x11, 0x10, 0x36, 0x37, 0x38),
)
LETTER_X = {key: index / (len(row) - 1) for row in LETTER_ROWS for index, key in enumerate(row)}
TYPING = "Tastendruck"
SCANNER = "Knight Rider"
# Numpad path: 7–8–9, 6–5–4, 1–2–3, then 0.
NUMPAD_SNAKE = (0x5F, 0x60, 0x61, 0x5E, 0x5D, 0x5C, 0x59, 0x5A, 0x5B, 0x62)
NUMPAD_STEP_SECONDS = 0.21
NUMPAD_POSITION = {key: index for index, key in enumerate(NUMPAD_SNAKE)}
MODES = ("Dauerlicht", "Pulsieren", TYPING, "Regenbogen", *WAVES, SCANNER)
MODE_LABELS = dict(zip(MODES, ("steady", "pulse", "typing", "rainbow", "left", "right", "inward", "knight")))


def windows_keys(layout):
    # Map physical scan codes through the active Windows keyboard layout.
    letters = (30, 48, 46, 32, 18, 33, 34, 35, 23, 36, 37, 38, 50,
               49, 24, 25, 16, 19, 31, 20, 22, 47, 17, 45, 21, 44)
    scan_codes = dict(zip(range(4, 30), letters))
    scan_codes.update(zip(range(0x1E, 0x28), range(2, 12)))
    scan_codes.update({0x2D: 12, 0x2E: 13, 0x2F: 26, 0x30: 27, 0x31: 43,
                       0x32: 43, 0x33: 39, 0x34: 40, 0x35: 41, 0x36: 51,
                       0x37: 52, 0x38: 53, 0x64: 86})
    translate = ctypes.windll.user32.MapVirtualKeyExW
    translate.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
    translate.restype = ctypes.c_uint
    keys = {usage: translate(scan, 3, layout) for usage, scan in scan_codes.items()}
    keys.update(zip(range(0x3A, 0x46), range(0x70, 0x7C)))
    keys.update(zip(range(0x59, 0x62), range(0x61, 0x6A)))
    keys.update({
        0x28: 0x0D, 0x29: 0x1B, 0x2A: 0x08, 0x2B: 0x09, 0x2C: 0x20,
        0x39: 0x14, 0x46: 0x2C, 0x47: 0x91, 0x48: 0x13, 0x49: 0x2D,
        0x4A: 0x24, 0x4B: 0x21, 0x4C: 0x2E, 0x4D: 0x23, 0x4E: 0x22,
        0x4F: 0x27, 0x50: 0x25, 0x51: 0x28, 0x52: 0x26, 0x53: 0x90,
        0x54: 0x6F, 0x55: 0x6A, 0x56: 0x6D, 0x57: 0x6B,
        0x62: 0x60, 0x63: 0x6E, 0x65: 0x5D,
        0x101: 0xA2, 0x102: 0xA0, 0x104: 0xA4, 0x108: 0x5B,
        0x110: 0xA3, 0x120: 0xA1, 0x140: 0xA5,
    })
    # The ISO layout uses usage 0x32 for the physical key beside Enter.
    keys.pop(0x31, None)
    return keys


def scanner_color(elapsed, x):
    phase = (elapsed / 3.2) % 1
    head = 1 - abs(phase * 2 - 1)
    return bytes((round(255 * max(0, 1 - abs(x - head) / 0.19) ** 2), 0, 0))


def wave_color(rgb, mode, elapsed, x, single_color=False):
    if mode == "Rechts → Links":
        x = 1 - x
    elif mode == "Außen → Mitte":
        x = 1 - abs(2 * x - 1)
    phase = (elapsed / 3.2 - x) % 1
    highlight = (1 + math.cos(phase * math.tau)) / 2
    intensity = 0.25 + 0.75 * highlight
    if single_color:
        return bytes(round(channel * intensity) for channel in rgb)
    hue, saturation, brightness = colorsys.rgb_to_hsv(*(channel / 255 for channel in rgb))
    return bytes(round(channel * 255) for channel in colorsys.hsv_to_rgb(
        (hue + 0.3 * math.sin(phase * math.tau)) % 1,
        saturation, brightness * intensity,
    ))


def live_frame(device, colors):
    for offset in range(0, len(colors), 54):
        block = colors[offset:offset + 54]
        send(device, 0x12, len(block), block, offset)


def key_flash(elapsed, last_hit):
    return max(0, 1 - (elapsed - last_hit) / 0.45)


def numpad_glow(key, elapsed):
    position = NUMPAD_POSITION.get(key)
    if position is None:
        return 0
    age = (elapsed / NUMPAD_STEP_SECONDS - position) % len(NUMPAD_SNAKE)
    if age < 2.2:
        return round(255 * (1 + math.cos(math.pi * age / 2.2)) / 2)
    if age > len(NUMPAD_SNAKE) - 0.8:
        rise = (len(NUMPAD_SNAKE) - age) / 0.8
        return round(255 * (1 + math.cos(math.pi * rise)) / 2)
    return 0


def knight_rider_color(key, elapsed, last_hit):
    white = round(255 * key_flash(elapsed, last_hit))
    red = scanner_color(elapsed, LETTER_X[key])[0] if key in LETTER_X else 0
    return bytes((max(red, white, numpad_glow(key, elapsed)), white, white))


def effect_color(mode, rgb, elapsed, breath_seconds=2.4):
    if mode == "Regenbogen":
        return bytes(round(channel * 255) for channel in colorsys.hsv_to_rgb(elapsed / 6 % 1, 1, 1))
    brightness = 1.0
    if mode == "Pulsieren":
        brightness = 0.1 + 0.9 * (1 - math.cos(elapsed * math.tau / breath_seconds)) / 2
    return bytes(round(channel * brightness) for channel in rgb)


def app_icon():
    image = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((1, 1, 62, 62), radius=13, fill="#131b2b", outline="#334666", width=2)
    draw.rounded_rectangle((7, 16, 56, 49), radius=7, fill="#252f49", outline="#91a5c5", width=2)
    palette = ("#4ee6e3", "#65b9ff", "#9d8aff", "#d580ff", "#ff76a7")
    for row in range(3):
        for column, color in enumerate(palette):
            if row == 2 and column in (1, 2, 3):
                continue
            x, y = 12 + column * 8, 21 + row * 8
            draw.rounded_rectangle((x, y, x + 5, y + 5), radius=1, fill=color)
    draw.rounded_rectangle((20, 37, 41, 42), radius=2, fill="#b9e8ff")
    return image


def load_preferences():
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
        rgb = bytes.fromhex(data["rgb"])
        mode = data["mode"]
        breath = float(data["breath"])
        if len(rgb) == 3 and mode in MODES and 0.5 <= breath <= 10:
            language = data.get("language", "en")
            if language not in TRANSLATIONS:
                language = "en"
            return rgb, mode, bool(data["single_wave"]), breath, bool(data["live"]), language
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return bytes((0, 255, 0)), "Dauerlicht", False, 2.4, False, "en"


class LiveConnection:
    def __init__(self, device):
        self.device = device
        self.last_frame = None

    def send_frame(self, colors):
        now = time.time()
        # A long wall-clock gap includes Windows suspend, even if the UI timer
        # only fires after resume. Reopen the HID handle before sending.
        if self.last_frame is not None and abs(now - self.last_frame) > 2:
            self.close()
        if self.device is None:
            self.device = open_keyboard()
        try:
            live_frame(self.device, colors)
        except OSError:
            self.close()
            raise
        self.last_frame = time.time()

    def stop(self):
        self.last_frame = None
        if self.device is not None:
            try:
                send(self.device, 0x13)
            except OSError:
                self.close()

    def close(self):
        if self.device is not None:
            self.device.close()
            self.device = None
        self.last_frame = None


def show_window(connection, start_green, start_in_tray):
    selected, mode, monochrome, breath_seconds, resume_live, language = load_preferences()
    def tr(key, **values):
        return TRANSLATIONS[language].get(key, TRANSLATIONS["en"][key]).format(**values)

    window = tk.Tk()
    window.title(APP_NAME)
    window.geometry("630x605")
    window.minsize(500, 550)
    background = "#11141c"
    surface = "#1c2230"
    foreground = "#f3f5fa"
    muted = "#a9b5ca"
    accent = "#a4efcf"
    window.configure(bg=background)
    icon_image = app_icon()
    window_icon = ImageTk.PhotoImage(icon_image)
    window.iconphoto(True, window_icon)
    tray_actions = SimpleQueue()
    def tray_menu():
        return pystray.Menu(
            pystray.MenuItem(tr("open"), lambda: tray_actions.put("show"), default=True),
            pystray.MenuItem(tr("quit"), lambda: tray_actions.put("quit")),
        )

    tray = pystray.Icon("koorui-mk104", icon_image, APP_NAME, menu=tray_menu())
    panel = tk.Frame(window, bg=background, padx=24, pady=20)
    panel.pack(fill="both", expand=True)
    localized_widgets = []

    def translate_widget(widget, key):
        widget.configure(text=tr(key))
        localized_widgets.append((widget, key))
        return widget

    status = tk.StringVar(value=tr("status"))
    waiting_for_keyboard = False
    if start_green:
        selected, mode = bytes((0, 255, 0)), "Dauerlicht"
    single_wave = tk.BooleanVar(value=monochrome)
    timer = None
    started = time.monotonic()
    key_hits = {}
    key_map = {}
    pressed = set()
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.GetWindowThreadProcessId.restype = ctypes.c_uint
    user32.GetKeyboardLayout.argtypes = [ctypes.c_uint]
    user32.GetKeyboardLayout.restype = ctypes.c_void_p
    scan_key = ctypes.windll.user32.GetAsyncKeyState
    scan_key.argtypes = [ctypes.c_int]
    scan_key.restype = ctypes.c_short

    def label(parent, text="", color=foreground, size=11, bg=background, **kwargs):
        return tk.Label(parent, text=text, bg=bg, fg=color, font=("Segoe UI", size),
                        anchor="w", **kwargs)

    def button(parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, relief="flat", borderwidth=0,
                         cursor="hand2", font=("Segoe UI", 10, "bold"), padx=12, pady=7,
                         bg=accent if primary else surface,
                         fg=background if primary else foreground,
                         activebackground="#76d9b2", activeforeground=background,
                         disabledforeground=muted)

    header = tk.Frame(panel, bg=background)
    header.pack(fill="x")
    label(header, APP_NAME, size=22).pack(side="left")
    translate_widget(button(header, "", lambda: open_settings()), "settings").pack(side="right")
    label(panel, textvariable=status, color=muted, size=10).pack(fill="x", pady=(2, 15))

    def draw_preview(color_at):
        for index, tile in enumerate(preview_tiles):
            color = color_at(index / (len(preview_tiles) - 1))
            preview.itemconfigure(tile, fill="#" + color.hex())

    def resize_preview(event):
        step = event.width / len(preview_tiles)
        for index, tile in enumerate(preview_tiles):
            preview.coords(tile, round(index * step), 0, round((index + 1) * step), event.height)

    def refresh():
        nonlocal timer, pressed, waiting_for_keyboard
        elapsed = time.monotonic() - started
        try:
            if mode in (TYPING, SCANNER):
                down = {key for key, virtual_key in key_map.items()
                        if virtual_key and scan_key(virtual_key) & 0x8000}
                for key in down | pressed:
                    key_hits[key] = elapsed
                pressed = down
            if mode == TYPING:
                def key_color(key):
                    fade = key_flash(elapsed, key_hits.get(key, -1))
                    return bytes(round(channel * fade) for channel in selected)

                colors = b"".join(key_color(key) for key in LED_KEYS)
                draw_preview(lambda x: key_color(MIDDLE_ROW[round(x * (len(MIDDLE_ROW) - 1))]))
            elif mode == SCANNER:
                def knight_color(key):
                    return knight_rider_color(key, elapsed, key_hits.get(key, -1))

                colors = b"".join(knight_color(key) for key in LED_KEYS)
                draw_preview(lambda x: knight_color(LETTER_ROWS[1][round(x * (len(LETTER_ROWS[1]) - 1))]))
            elif mode in WAVES:
                single_color = single_wave.get()

                def color_at(x):
                    return wave_color(selected, mode, elapsed, x, single_color)

                colors = b"".join(color_at(x) for x in LED_X)
                draw_preview(color_at)
            else:
                rgb = effect_color(mode, selected, elapsed, breath_seconds)
                colors = rgb * len(LED_X)
                draw_preview(lambda _: rgb)
            connection.send_frame(colors)
        except OSError:
            waiting_for_keyboard = True
            status.set(tr("reconnecting"))
            timer = window.after(750, refresh)
            return
        if waiting_for_keyboard:
            waiting_for_keyboard = False
            status.set(tr("live", mode=tr(MODE_LABELS[mode])))
        timer = window.after(20 if mode in (TYPING, SCANNER) else 45, refresh)

    save_timer = None

    def save_preferences():
        nonlocal save_timer
        save_timer = None
        try:
            SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            temporary = SETTINGS.with_suffix(".tmp")
            temporary.write_text(json.dumps({
                "rgb": selected.hex(), "mode": mode, "single_wave": single_wave.get(),
                "breath": breath_seconds, "live": timer is not None, "language": language,
            }, indent=2) + "\n", encoding="utf-8")
            temporary.replace(SETTINGS)
        except OSError:
            status.set(tr("error"))

    def schedule_save():
        nonlocal save_timer
        if save_timer is not None:
            window.after_cancel(save_timer)
        save_timer = window.after(300, save_preferences)

    def live_status():
        if waiting_for_keyboard:
            return tr("reconnecting")
        return tr("live", mode=tr(MODE_LABELS[mode]))

    def start():
        if timer is None:
            refresh()
        if timer is not None:
            status.set(live_status())
            stop_button.configure(state="normal")
            schedule_save()

    def stop():
        nonlocal timer, waiting_for_keyboard
        if timer is not None:
            window.after_cancel(timer)
            timer = None
        connection.stop()
        waiting_for_keyboard = False
        status.set(tr("stopped"))
        stop_button.configure(state="disabled")
        draw_preview(lambda _: selected)
        schedule_save()

    def select_mode(name, activate=True):
        nonlocal mode, started, pressed, key_map
        mode = name
        if mode == "Pulsieren":
            breath_controls.pack(fill="x", pady=(0, 10), before=preview_label)
        else:
            breath_controls.pack_forget()
        if mode in WAVES:
            single_wave_control.pack(anchor="w", pady=(0, 10), before=preview_label)
        else:
            single_wave_control.pack_forget()
        started = time.monotonic()
        key_hits.clear()
        pressed = set()
        if mode in (TYPING, SCANNER):
            thread = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
            key_map = windows_keys(user32.GetKeyboardLayout(thread))
        for option, widget in mode_buttons.items():
            active = option == mode
            widget.configure(bg=accent if active else surface, fg=background if active else foreground)
        if activate:
            start()

    modes = tk.Frame(panel, bg=background)
    modes.pack(fill="x", pady=(0, 15))
    mode_buttons = {}
    for index, name in enumerate(MODES):
        row_index, column = divmod(index, 4)
        modes.columnconfigure(column, weight=1)
        mode_buttons[name] = translate_widget(
            button(modes, "", lambda name=name: select_mode(name), index == 0), MODE_LABELS[name])
        mode_buttons[name].grid(row=row_index, column=column, sticky="ew",
                                padx=(0 if column == 0 else 4, 0), pady=(4, 0))

    preview_label = translate_widget(label(panel, color=muted, size=10), "preview")
    preview_label.pack(fill="x", pady=(0, 4))
    preview = tk.Canvas(panel, height=28, highlightthickness=0, bg=surface)
    preview.pack(fill="x", pady=(0, 12))
    preview_tiles = [
        preview.create_rectangle(0, 0, 0, 0, fill="#00ff00", width=0)
        for _ in range(32)
    ]
    preview.bind("<Configure>", resize_preview)

    card = tk.Frame(panel, bg=surface, padx=14, pady=12)
    card.pack(fill="x")
    hex_color = tk.StringVar(value="#" + selected.hex().upper())
    slider_values = [tk.IntVar(value=value) for value in selected]
    swatch = tk.Frame(card, width=37, height=28, bg="#" + selected.hex())

    def update_color(rgb, update_sliders=True):
        nonlocal selected
        selected = bytes(rgb)
        color = "#" + selected.hex().upper()
        hex_color.set(color)
        swatch.configure(bg=color)
        if update_sliders:
            for index, value in enumerate(selected):
                slider_values[index].set(value)
        if mode in ("Regenbogen", SCANNER):
            select_mode("Dauerlicht")
        else:
            start()

    def apply_hex(event=None):
        value = hex_color.get().strip().removeprefix("#")
        try:
            rgb = bytes.fromhex(value)
            if len(value) != 6 or len(rgb) != 3:
                raise ValueError
        except ValueError:
            status.set(tr("hex"))
            return
        update_color(rgb)

    def choose_color():
        _, value = colorchooser.askcolor("#" + selected.hex(), parent=window, title="RGB-Farbe wählen")
        if value:
            update_color(bytes.fromhex(value[1:]))

    row = tk.Frame(card, bg=surface)
    row.pack(fill="x", pady=(0, 7))
    swatch.pack(in_=row, side="left", padx=(0, 8))
    entry = tk.Entry(row, textvariable=hex_color, width=9, relief="flat", bg=background,
                     fg=foreground, insertbackground=foreground, font=("Consolas", 13))
    entry.pack(side="left", ipady=5)
    entry.bind("<Return>", apply_hex)
    translate_widget(button(row, "", apply_hex), "apply").pack(side="left", padx=5)
    translate_widget(button(row, "", choose_color), "picker").pack(side="right")

    for name, value, color in zip(("red", "green", "blue"), slider_values,
                                  ("#ff8595", "#a4efcf", "#a4bcff")):
        slider_row = tk.Frame(card, bg=surface)
        slider_row.pack(fill="x")
        translate_widget(label(slider_row, color=color, size=10, bg=surface, width=8), name).pack(side="left")
        tk.Scale(slider_row, from_=0, to=255, variable=value, orient="horizontal",
                 bg=surface, fg=foreground, troughcolor=background, activebackground=color,
                 highlightthickness=0, borderwidth=0,
                 command=lambda _: update_color([value.get() for value in slider_values], False)
                 ).pack(side="left", fill="x", expand=True)

    def change_breath(value):
        nonlocal breath_seconds, started
        now = time.monotonic()
        new_seconds = float(value)
        started = now - (now - started) * new_seconds / breath_seconds
        breath_seconds = new_seconds
        breath_label.set(tr("breath", seconds=f"{new_seconds:.1f}"))
        schedule_save()

    breath_controls = tk.Frame(panel, bg=surface, padx=14, pady=4)
    breath_label = tk.StringVar(value=tr("breath", seconds=f"{breath_seconds:.1f}"))
    label(breath_controls, textvariable=breath_label, size=10, bg=surface).pack(side="left")
    breath_scale = tk.Scale(breath_controls, from_=0.5, to=10.0, resolution=0.1,
                            orient="horizontal", showvalue=False, bg=surface, fg=foreground,
                            troughcolor=background, activebackground=accent,
                            highlightthickness=0, borderwidth=0)
    breath_scale.set(breath_seconds)
    breath_scale.configure(command=change_breath)
    breath_scale.pack(side="left", fill="x", expand=True, padx=(12, 0))

    single_wave_control = tk.Checkbutton(
        panel, text=tr("mono"), variable=single_wave, command=schedule_save, bg=background, fg=foreground,
        activebackground=background, activeforeground=accent, selectcolor=surface,
        highlightthickness=0, font=("Segoe UI", 10),
    )

    translate_widget(single_wave_control, "mono")
    stop_button = translate_widget(button(panel, "", stop), "stop")
    stop_button.configure(state="disabled")
    stop_button.pack(anchor="e", pady=(12, 0))


    autostart = tk.BooleanVar(value=autostart_enabled())

    def toggle_autostart():
        try:
            set_autostart(autostart.get())
        except OSError as error:
            autostart.set(autostart_enabled())
            messagebox.showerror("Windows-Autostart", str(error), parent=window)

    settings_window = None

    def open_settings():
        nonlocal settings_window
        if settings_window is not None and settings_window.winfo_exists():
            settings_window.lift()
            return

        settings_window = tk.Toplevel(window)
        settings_window.title(f"{APP_NAME} · {tr('settings')}")
        settings_window.transient(window)
        settings_window.configure(bg=background)
        settings_window.resizable(False, False)
        content = tk.Frame(settings_window, bg=background, padx=20, pady=16)
        content.pack(fill="both", expand=True)
        label(content, tr("settings"), size=17).pack(fill="x", pady=(0, 12))

        language_row = tk.Frame(content, bg=background)
        language_row.pack(fill="x", pady=(0, 10))
        label(language_row, tr("language"), color=muted).pack(side="left", padx=(0, 12))
        names = {entries["name"]: code for code, entries in TRANSLATIONS.items()}
        choice = ttk.Combobox(language_row, state="readonly", values=list(names), width=18)
        choice.set(TRANSLATIONS[language]["name"])
        choice.pack(side="right")

        def change_language(event):
            nonlocal language
            chosen = names[choice.get()]
            if chosen == language:
                return
            language = chosen
            for widget, key in localized_widgets:
                widget.configure(text=tr(key))
            breath_label.set(tr("breath", seconds=f"{breath_seconds:.1f}"))
            status.set(tr("status") if timer is None else live_status())
            tray.menu = tray_menu()
            if save_timer is not None:
                window.after_cancel(save_timer)
            save_preferences()
            settings_window.destroy()
            open_settings()

        choice.bind("<<ComboboxSelected>>", change_language)
        tk.Checkbutton(
            content, text=tr("autostart"), variable=autostart, command=toggle_autostart,
            bg=background, fg=foreground, activebackground=background, activeforeground=accent,
            selectcolor=surface, highlightthickness=0, font=("Segoe UI", 10),
        ).pack(anchor="w")

    def close():
        if save_timer is not None:
            window.after_cancel(save_timer)
        save_preferences()
        if timer is not None:
            window.after_cancel(timer)
            connection.stop()
        tray.stop()
        window.destroy()

    def process_tray_actions():
        try:
            while True:
                action = tray_actions.get_nowait()
                if action == "quit":
                    close()
                    return
                window.deiconify()
                window.lift()
        except Empty:
            window.after(100, process_tray_actions)

    def minimize(event):
        if event.widget is window and window.state() == "iconic":
            window.withdraw()

    window.bind("<Unmap>", minimize)
    Thread(target=tray.run, daemon=True).start()
    window.after(100, process_tray_actions)
    window.protocol("WM_DELETE_WINDOW", window.withdraw)
    draw_preview(lambda _: selected)
    select_mode(mode, activate=start_green or resume_live)
    if start_in_tray:
        window.withdraw()
    window.mainloop()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lesen", action="store_true", help="Beleuchtung auslesen")
    parser.add_argument("--gruen", action="store_true", help="Grün beim Start live senden")
    parser.add_argument("--tray", action="store_true", help="Im Infobereich starten")
    parser.add_argument("--autostart-ein", action="store_true", help="Windows-Autostart aktivieren")
    args = parser.parse_args()
    if args.autostart_ein:
        set_autostart(True)
        print("Autostart aktiv:", autostart_enabled())
        return
    try:
        device = open_keyboard()
    except UnsupportedKeyboard:
        *_, resume_live, language = load_preferences()
        message = TRANSLATIONS[language]["unsupported_keyboard"]
        if args.lesen:
            sys.exit(message)
        if not (args.gruen or resume_live):
            popup = tk.Tk()
            popup.withdraw()
            messagebox.showwarning(APP_NAME, message, parent=popup)
            popup.destroy()
            return
        device = None
    connection = LiveConnection(device)
    try:
        if args.lesen:
            print(read_lighting(device).hex(" "))
        else:
            show_window(connection, args.gruen, args.tray)
    finally:
        connection.close()


if __name__ == "__main__":
    try:
        main()
    except OSError as error:
        if len(sys.argv) > 1:
            sys.exit(str(error))
        popup = tk.Tk()
        popup.withdraw()
        messagebox.showerror(APP_NAME, str(error), parent=popup)
        popup.destroy()
