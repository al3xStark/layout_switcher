#!/usr/bin/env python3
"""
Layout Switcher - keyboard layout converter.
Switches selected text between Russian and English layouts.
"""

import sys
import subprocess

# --- Imports ----------------------------------------------------------------

import ctypes
import keyboard
import pyperclip
import time
import threading
import os
import logging
import functools
import traceback
from logging.handlers import RotatingFileHandler

import pystray
from PIL import Image, ImageDraw, ImageFont

# --- Logging ----------------------------------------------------------------
#
#  Log files are stored next to the script / .exe in the logs/ folder:
#    layout_switcher.log        - current log
#    layout_switcher.log.1      - previous archive
#    layout_switcher.log.2
#    layout_switcher.log.3      - oldest (deleted after rotation)
#
#  Total disk usage: no more than 4 x 1 MB = 4 MB.

def _get_log_path() -> str:
    """Returns path to the log file next to the executable."""
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)   # running from .exe
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    log_dir = os.path.join(base, 'logs')
    os.makedirs(log_dir, exist_ok=True)
    return os.path.join(log_dir, 'layout_switcher.log')


def _setup_logger() -> logging.Logger:
    logger = logging.getLogger('layout_switcher')
    logger.setLevel(logging.DEBUG)

    if logger.handlers:
        return logger  # prevent duplicate handlers

    fmt = logging.Formatter(
        fmt='%(asctime)s  %(levelname)-8s  %(funcName)-22s  %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )

    # Rotating file: 1 MB x 3 backups
    fh = RotatingFileHandler(
        _get_log_path(),
        maxBytes=1 * 1024 * 1024,
        backupCount=3,
        encoding='utf-8',
    )
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(fmt)

    # WARNING+ also goes to stdout so errors are visible immediately
    ch = logging.StreamHandler(sys.stdout)
    ch.setLevel(logging.WARNING)
    ch.setFormatter(fmt)

    logger.addHandler(fh)
    logger.addHandler(ch)
    return logger


log = _setup_logger()


def traced(func):
    """Decorator: logs function call, arguments, return value and exceptions."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        arg_parts  = [repr(a) for a in args]
        arg_parts += [f"{k}={v!r}" for k, v in kwargs.items()]
        sig = ', '.join(arg_parts) if arg_parts else '-'
        log.debug(f"-> call   |  args: {sig}")
        try:
            result = func(*args, **kwargs)
            if result is not None:
                log.debug(f"<- return |  {result!r}")
            return result
        except Exception as exc:
            log.error(
                f"exception: {exc}\n{traceback.format_exc()}"
            )
            raise
    return wrapper

# --- Layout map -------------------------------------------------------------

EN_TO_RU = {
    'q': 'й', 'w': 'ц', 'e': 'у', 'r': 'к', 't': 'е', 'y': 'н', 'u': 'г',
    'i': 'ш', 'o': 'щ', 'p': 'з', '[': 'х', ']': 'ъ',
    'a': 'ф', 's': 'ы', 'd': 'в', 'f': 'а', 'g': 'п', 'h': 'р', 'j': 'о',
    'k': 'л', 'l': 'д', ';': 'ж', "'": 'э',
    'z': 'я', 'x': 'ч', 'c': 'с', 'v': 'м', 'b': 'и', 'n': 'т', 'm': 'ь',
    ',': 'б', '.': 'ю', '/': '.', '`': 'ё',
    'Q': 'Й', 'W': 'Ц', 'E': 'У', 'R': 'К', 'T': 'Е', 'Y': 'Н', 'U': 'Г',
    'I': 'Ш', 'O': 'Щ', 'P': 'З', '{': 'Х', '}': 'Ъ',
    'A': 'Ф', 'S': 'Ы', 'D': 'В', 'F': 'А', 'G': 'П', 'H': 'Р', 'J': 'О',
    'K': 'Л', 'L': 'Д', ':': 'Ж', '"': 'Э',
    'Z': 'Я', 'X': 'Ч', 'C': 'С', 'V': 'М', 'B': 'И', 'N': 'Т', 'M': 'Ь',
    '<': 'Б', '>': 'Ю', '?': ',', '~': 'Ё',
    '@': '"', '#': '№', '$': ';', '^': ':', '&': '?',
}
RU_TO_EN = {v: k for k, v in EN_TO_RU.items()}

# --- Config -----------------------------------------------------------------

config = {
    # Hotkey to trigger layout switch
    'hotkey': 'ctrl+alt+f1',
}

# --- Conversion -------------------------------------------------------------

@traced
def detect_language(text: str) -> str:
    ru = sum(1 for c in text if '\u0400' <= c <= '\u04ff')
    en = sum(1 for c in text if c.isalpha() and c.isascii())
    if ru == en == 0:
        return 'unknown'
    return 'ru' if ru > en else 'en'

@traced
def convert_layout(text: str) -> str:
    lang = detect_language(text)
    if lang == 'en':
        mapping = EN_TO_RU
    elif lang == 'ru':
        mapping = RU_TO_EN
    else:
        return text
    return ''.join(mapping.get(c, c) for c in text)

# --- Helpers ----------------------------------------------------------------

def _wait_for_clipboard_change(old_value: str, timeout: float = 1.0) -> str:
    """Polls clipboard every 50ms and returns the new value as soon as it changes.
    Returns old_value if nothing changed within timeout seconds."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(0.05)
        try:
            current = pyperclip.paste()
        except Exception:
            continue
        if current != old_value:
            log.debug(f"clipboard changed after {time.time()-(deadline-timeout):.2f}s: {current!r}")
            return current
    log.debug(f"clipboard unchanged after {timeout}s")
    return old_value


# --- Key sending ------------------------------------------------------------

def _send_copy():
    log.debug('keyboard.send: ctrl+c')
    keyboard.send('ctrl+c')

def _send_paste():
    log.debug('keyboard.send: ctrl+v')
    keyboard.send('ctrl+v')


@traced
def _paste_converted(text: str):
    converted = convert_layout(text)
    log.debug(f"pasting: {converted!r}")
    pyperclip.copy(converted)
    time.sleep(0.08)
    _send_paste()
    time.sleep(0.05)

# --- Hotkey action ----------------------------------------------------------

# Handle of the foreground window at hotkey press time - saved before thread start
_foreground_hwnd: int = 0

_u32 = ctypes.WinDLL('user32', use_last_error=True)

def on_hotkey():
    try:
        global _foreground_hwnd
        _foreground_hwnd = _u32.GetForegroundWindow()
        log.debug(f'on_hotkey: foreground window hwnd={_foreground_hwnd}')
        threading.Thread(target=_do_switch, daemon=True).start()
    except Exception as e:
        log.error(f"on_hotkey: {e}\n{traceback.format_exc()}")

def _do_switch():
    try:
        log.info('hotkey triggered')
        time.sleep(0.15)

        old_clip = ''
        try:
            old_clip = pyperclip.paste()
        except Exception:
            pass

        log.debug(f"clipboard before copy: {old_clip!r}")
        _send_copy()

        text = _wait_for_clipboard_change(old_clip)
        log.debug(f"clipboard after ctrl+c: {text!r}")

        if not text or text == old_clip:
            log.debug("no text captured, skipping")
            return

        _paste_converted(text)

    except Exception as e:
        log.error(f"_do_switch: unhandled exception: {e}\n{traceback.format_exc()}")

# --- Hotkey registration ----------------------------------------------------

def register_hotkey():
    log.info(f"registering hotkey: {config['hotkey']}")
    try:
        keyboard.add_hotkey(config['hotkey'], on_hotkey, suppress=True)
    except Exception as e:
        log.error(f"failed to register hotkey '{config['hotkey']}': {e}")
        print(f"  [!] Failed to register hotkey: {e}")

def reregister_hotkey(old_key: str):
    log.info(f"changing hotkey: '{old_key}' -> '{config['hotkey']}'")
    try:
        keyboard.remove_hotkey(old_key)
    except Exception:
        pass
    register_hotkey()

# --- System tray ------------------------------------------------------------

tray_icon = None

def create_tray_image():
    img = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([2, 2, 62, 62], fill=(31, 92, 153, 255))
    try:
        font = ImageFont.truetype("arialbd.ttf", 22)
    except Exception:
        font = ImageFont.load_default()
    draw.text((10, 18), "RU", font=font, fill=(255, 255, 255, 255))
    return img

def open_settings_from_tray(icon=None, item=None):
    t = threading.Thread(target=settings_menu, daemon=True)
    t.start()

def quit_app(icon=None, item=None):
    log.info("application closed by user via tray")
    if tray_icon:
        tray_icon.stop()
    os._exit(0)

def build_tray_menu():
    return pystray.Menu(
        pystray.MenuItem(f"Hotkey: {config['hotkey']}", None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Open settings", open_settings_from_tray),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Exit", quit_app),
    )

def refresh_tray():
    if tray_icon:
        tray_icon.menu = build_tray_menu()
        try:
            tray_icon.update_menu()
        except Exception:
            pass

def run_tray():
    global tray_icon
    tray_icon = pystray.Icon(
        "LayoutSwitcher",
        create_tray_image(),
        "Layout Switcher",
        menu=build_tray_menu(),
    )
    tray_icon.run()

# --- Settings menu ----------------------------------------------------------

def hr(char='─', width=54):
    print(char * width)

def settings_menu():
    while True:
        print()
        hr('═')
        print("  ⚙   SETTINGS  -  Layout Switcher")
        hr('═')
        print(f"  [1]  Hotkey   ->  {config['hotkey']}")
        hr()
        print("  [0]  Close this window  (app will keep running in background)")
        hr('═')

        choice = input("  Choose option: ").strip()

        if choice == '1':
            _menu_change_hotkey()
        elif choice == '0':
            print()
            print("  Window closed. Layout Switcher is running in background.")
            print("  Right-click the tray icon -> Open settings.")
            print()
            break
        else:
            print("  Invalid choice, please try again.")

def _menu_change_hotkey():
    hr()
    print(f"  Current hotkey : {config['hotkey']}")
    print("  Examples        : ctrl+alt+space  /  ctrl+alt+f1  /  alt+shift+x")
    new_key = input("  New combination (Enter to cancel): ").strip()
    if not new_key:
        print("  Cancelled.")
        return
    old_key = config['hotkey']
    config['hotkey'] = new_key
    reregister_hotkey(old_key)
    refresh_tray()
    log.info(f"hotkey changed: '{old_key}' -> '{new_key}'")
    print(f"  ✓ Hotkey changed to: {new_key}")

# --- Entry point ------------------------------------------------------------

def _run_background():
    """Background mode: tray icon + hotkey only, no console window."""
    log.info(f"=== Layout Switcher started | hotkey={config['hotkey']} ===")
    register_hotkey()
    run_tray()  # blocks until exit


def _run_console():
    """Console mode: shows the settings terminal, then starts the background process."""
    # Re-launch self with --background flag as a detached process (no console)
    exe = sys.executable
    args = [exe] + [a for a in sys.argv if a != '--console'] + ['--background']
    subprocess.Popen(args, creationflags=0x00000008)  # DETACHED_PROCESS

    # Show welcome terminal
    hr('═')
    print("  Layout Switcher")
    print("  version 0.1")
    hr()
    print(f"  Hotkey          : {config['hotkey']}")
    hr()
    print("  Application started in background.")
    print("  You can close this window - the app will keep running.")
    print("  Right-click the tray icon -> Open settings.")
    hr('═')
    print()

    # Open settings menu - console closes when user exits it
    settings_menu()


def main():
    if '--background' in sys.argv:
        _run_background()
    else:
        _run_console()


if __name__ == '__main__':
    main()