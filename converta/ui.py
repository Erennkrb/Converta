"""Small Tk windows: progress for slow conversions, frame and format pickers."""
import base64
import io
import os
import subprocess
import sys
import threading

from PIL import Image

from . import APP_NAME
from .formats import LABELS, group_of, menu_label, targets_for, SEP
from .i18n import tr
from .paths import asset

PREVIEW_MAX = (640, 400)


def has_display():
    """False on a plain terminal or server, where Tk can't open any window."""
    if sys.platform == "win32":
        return True
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def message(text, error=False):
    if sys.platform == "win32":
        import ctypes

        flags = 0x10 if error else 0x40  # MB_ICONERROR / MB_ICONINFORMATION
        ctypes.windll.user32.MessageBoxW(None, text, APP_NAME, flags | 0x10000)  # MB_SETFOREGROUND
        return
    if has_display():
        try:
            from tkinter import messagebox

            root = _new_root(APP_NAME)
            root.withdraw()
            (messagebox.showerror if error else messagebox.showinfo)(APP_NAME, text, parent=root)
            root.destroy()
            return
        except Exception:
            pass
    print(text, file=sys.stderr if error else sys.stdout)


# --- look ----------------------------------------------------------------------
# Plain desktop dialog colours, light or dark like the system. No rounded cards, no gradients.

LIGHT = {"bg": "#f0f0f0", "fg": "#000000", "muted": "#5c5c5c", "button": "#e1e1e1", "hover": "#e5f1fb",
         "press": "#cce4f7", "border": "#adadad", "focus": "#0078d7", "trough": "#e6e6e6",
         "accent": "#005fb8", "on_accent": "#ffffff", "accent_hover": "#1a73c7", "preview": "#202020"}
DARK = {"bg": "#202020", "fg": "#f2f2f2", "muted": "#a9a9a9", "button": "#333333", "hover": "#3e3e3e",
        "press": "#2a2a2a", "border": "#565656", "focus": "#4c9be8", "trough": "#2c2c2c",
        "accent": "#1f6fc0", "on_accent": "#ffffff", "accent_hover": "#3584d1", "preview": "#111111"}


def _ask(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=1.5).stdout.strip().lower()
    except Exception:
        return ""


def system_is_dark():
    """Follows the desktop's own light or dark setting. CONVERTA_THEME=dark|light overrides it."""
    forced = os.environ.get("CONVERTA_THEME", "").lower()
    if forced in ("dark", "light"):
        return forced == "dark"
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
        except OSError:
            return False
    if "dark" in os.environ.get("GTK_THEME", "").lower():
        return True
    # the desktop portal answers for GNOME, KDE and most others: 1 means prefer dark
    answer = _ask(["gdbus", "call", "--session", "--dest", "org.freedesktop.portal.Desktop",
                   "--object-path", "/org/freedesktop/portal/desktop",
                   "--method", "org.freedesktop.portal.Settings.Read", "org.freedesktop.appearance", "color-scheme"])
    if "uint32 1" in answer:
        return True
    if "uint32 2" in answer:
        return False
    if "dark" in _ask(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"]):
        return True
    if "dark" in _ask(["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"]):
        return True
    try:
        # KDE without the portal: read the window background from kdeglobals
        with open(os.path.expanduser("~/.config/kdeglobals"), encoding="utf-8") as f:
            section = ""
            for line in f:
                line = line.strip()
                if line.startswith("["):
                    section = line
                elif section == "[Colors:Window]" and line.startswith("BackgroundNormal="):
                    r, g, b = (int(x) for x in line.split("=", 1)[1].split(",")[:3])
                    return (r * 299 + g * 587 + b * 114) / 1000 < 128
    except (OSError, ValueError):
        pass
    return False


def _style(root, dark):
    from tkinter import ttk

    c = DARK if dark else LIGHT
    root.palette = c
    style = ttk.Style(root)
    if sys.platform == "win32" and not dark:
        # the native Windows look is fine in light mode, only the muted text needs a colour
        style.configure("Muted.TLabel", foreground=c["muted"])
        style.configure("Accent.TButton", font=_bold_font(root, 0))
        return
    style.theme_use("clam")  # the only built-in theme whose colours can all be set
    root.configure(background=c["bg"])
    for name, value in (("background", c["bg"]), ("foreground", c["fg"]), ("activeBackground", c["hover"]),
                        ("activeForeground", c["fg"]), ("selectBackground", c["accent"]),
                        ("selectForeground", c["on_accent"]), ("highlightBackground", c["bg"]),
                        ("highlightColor", c["focus"]), ("troughColor", c["trough"]), ("insertBackground", c["fg"])):
        root.option_add("*" + name, value)  # plain tk widgets, like the message boxes on Linux
    style.configure(".", background=c["bg"], foreground=c["fg"], bordercolor=c["border"], darkcolor=c["bg"],
                    lightcolor=c["bg"], troughcolor=c["trough"], focuscolor=c["focus"],
                    selectbackground=c["accent"], selectforeground=c["on_accent"], fieldbackground=c["bg"])
    style.configure("Muted.TLabel", foreground=c["muted"])
    style.configure("TButton", background=c["button"], bordercolor=c["border"], lightcolor=c["button"],
                    darkcolor=c["button"], padding=(12, 5), anchor="center")
    style.map("TButton",
              background=[("disabled", c["bg"]), ("pressed", c["press"]), ("active", c["hover"])],
              lightcolor=[("pressed", c["press"]), ("active", c["hover"])],
              darkcolor=[("pressed", c["press"]), ("active", c["hover"])],
              bordercolor=[("focus", c["focus"]), ("active", c["focus"])],
              foreground=[("disabled", c["muted"])])
    style.configure("Accent.TButton", background=c["accent"], foreground=c["on_accent"], bordercolor=c["accent"],
                    lightcolor=c["accent"], darkcolor=c["accent"], font=_bold_font(root, 0))
    style.map("Accent.TButton",
              background=[("pressed", c["accent"]), ("active", c["accent_hover"])],
              lightcolor=[("active", c["accent_hover"])], darkcolor=[("active", c["accent_hover"])],
              bordercolor=[("focus", c["fg"]), ("active", c["accent_hover"])])
    style.configure("Horizontal.TProgressbar", background=c["accent"], troughcolor=c["trough"],
                    bordercolor=c["border"], lightcolor=c["accent"], darkcolor=c["accent"])
    style.configure("Horizontal.TScale", background=c["button"], troughcolor=c["trough"],
                    bordercolor=c["border"], lightcolor=c["button"], darkcolor=c["button"])
    style.map("Horizontal.TScale", background=[("active", c["hover"])])
    style.configure("TSeparator", background=c["border"])


def _dark_title_bar(root):
    """Windows draws the title bar itself, so ask it for the dark one."""
    import ctypes

    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        on = ctypes.c_int(1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE, and its number on older Windows 10
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(on), ctypes.sizeof(on)) == 0:
                break
    except Exception:
        pass


def _new_root(title):
    import tkinter as tk

    if sys.platform == "win32":
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    root.title(title)
    root.resizable(False, False)
    dark = system_is_dark()
    try:
        if sys.platform == "win32":
            root.iconbitmap(asset("converta.ico"))
        else:
            root.iconphoto(True, tk.PhotoImage(file=asset("converta.png")))
    except Exception:
        pass
    try:
        _style(root, dark)
    except Exception:
        root.palette = LIGHT
    if dark and sys.platform == "win32":
        _dark_title_bar(root)
    return root


def _bold_font(root, grow):
    from tkinter import font

    bold = font.nametofont("TkDefaultFont", root=root).copy()
    size = bold.cget("size")  # negative means pixels, keep the unit
    bold.configure(weight="bold", size=size + grow if size > 0 else size - grow)
    return bold


def _bold(root):
    return _bold_font(root, 1)


def _center(root):
    root.update_idletasks()
    w, h = root.winfo_width(), root.winfo_height()
    root.geometry(f"+{(root.winfo_screenwidth() - w) // 2}+{(root.winfo_screenheight() - h) // 3}")
    root.lift()
    try:
        root.attributes("-topmost", True)
        root.after(300, lambda: root.attributes("-topmost", False))
    except Exception:
        pass  # not every Linux window manager supports it
    root.focus_force()


# --- progress ----------------------------------------------------------------

class Cancelled(Exception):
    pass


def run_jobs(jobs, show_window):
    """Run [(file, fn(progress))] one after another. Returns a list of error lines."""
    errors = []

    def run_one(path, fn, progress):
        try:
            fn(progress)
        except Cancelled:
            raise
        except Exception as e:
            errors.append(f"{os.path.basename(path)}: {e}")

    if not show_window or not has_display():
        for path, fn in jobs:
            run_one(path, fn, lambda fraction, text=None: None)
        return errors

    from tkinter import ttk

    root = _new_root(APP_NAME)
    frame = ttk.Frame(root, padding=16)
    frame.pack()
    title = ttk.Label(frame, font=_bold(root), width=48)
    title.pack(anchor="w")
    name = ttk.Label(frame, style="Muted.TLabel", width=48)
    name.pack(anchor="w", pady=(2, 10))
    bar = ttk.Progressbar(frame, length=380, maximum=1000)
    bar.pack()
    state = {"index": 0, "fraction": None, "text": None, "done": False, "cancel": False}

    def cancel():
        state["cancel"] = True
        cancel_button.state(["disabled"])
        title.configure(text=tr("Cancelling…", "Wird abgebrochen…"))

    cancel_button = ttk.Button(frame, text=tr("Cancel", "Abbrechen"), command=cancel)
    cancel_button.pack(anchor="e", pady=(12, 0))
    root.protocol("WM_DELETE_WINDOW", cancel)

    def progress(fraction, text=None):
        if state["cancel"]:
            raise Cancelled()
        state["fraction"] = fraction
        state["text"] = text

    def worker():
        try:
            for i, (path, fn) in enumerate(jobs):
                if state["cancel"]:
                    break
                state.update(index=i, fraction=None, text=None)
                run_one(path, fn, progress)
        except Cancelled:
            pass
        state["done"] = True

    def poll():
        if state["done"]:
            bar.stop()
            root.after_cancel(state["reveal"])
            root.destroy()
            return
        if not state["cancel"]:
            i = state["index"]
            if state["text"]:
                title.configure(text=state["text"])
            else:
                title.configure(text=tr("Converting…", "Wird umgewandelt…") if len(jobs) == 1
                                else tr(f"Converting file {i + 1} of {len(jobs)}…",
                                        f"Datei {i + 1} von {len(jobs)} wird umgewandelt…"))
            name.configure(text=os.path.basename(jobs[i][0]))
        if state["fraction"] is None:
            if str(bar["mode"]) != "indeterminate":
                bar.configure(mode="indeterminate")
                bar.start(12)
        else:
            if str(bar["mode"]) != "determinate":
                bar.stop()
                bar.configure(mode="determinate")
            bar["value"] = state["fraction"] * 1000
        root.after(100, poll)

    def reveal():
        # quick jobs finish before this fires, so no window flashes up
        if not state["done"]:
            root.deiconify()
            _center(root)

    root.withdraw()
    state["reveal"] = root.after(500, reveal)
    threading.Thread(target=worker, daemon=True).start()
    poll()
    root.mainloop()
    return errors


# --- frame picker --------------------------------------------------------------

class AnimationFrames:
    def __init__(self, path):
        self.img = Image.open(path)
        self.count = self.img.n_frames

    def frame(self, i):
        self.img.seek(i)
        return self.img.convert("RGBA")

    def describe(self, i):
        return tr(f"Frame {i + 1} of {self.count}", f"Bild {i + 1} von {self.count}")


class VideoFrames:
    STEP = 0.1  # seconds per slider step

    def __init__(self, path):
        from . import media

        self.path = path
        self.media = media
        self.length = media.duration(path) or 0
        self.count = max(1, int(self.length / self.STEP))

    def frame(self, i):
        return self.media.grab_frame(self.path, i * self.STEP)

    def describe(self, i):
        return f"{_clock(i * self.STEP)} / {_clock(self.length)}"


def _clock(seconds):
    m, s = divmod(seconds, 60)
    return f"{int(m):02d}:{s:04.1f}"


def _preview(img):
    img = img.copy()
    img.thumbnail(PREVIEW_MAX, Image.LANCZOS)
    if img.mode == "RGBA":
        # checkerboard behind transparent areas
        board = Image.new("RGB", img.size, (204, 204, 204))
        tile = Image.new("RGB", (8, 8), (255, 255, 255))
        for y in range(0, img.size[1], 8):
            for x in range((y // 8) % 2 * 8, img.size[0], 16):
                board.paste(tile, (x, y))
        board.paste(img, mask=img.getchannel("A"))
        img = board
    return img


def _photo(root, img):
    """Tk image via PNG data: unlike ImageTk this works with every Python's Tk build."""
    import tkinter as tk

    buffer = io.BytesIO()
    img.convert("RGB").save(buffer, "PNG", compress_level=1)
    return tk.PhotoImage(master=root, data=base64.b64encode(buffer.getvalue()))


def pick_frame(path, target_label):
    """Let the user choose one picture from an animation or video. Returns it, or None."""
    import tkinter as tk
    from tkinter import ttk

    source =VideoFrames(path) if not _is_image(path) else AnimationFrames(path)

    root = _new_root(f"{APP_NAME} – " + tr("Pick a frame", "Bild auswählen"))
    frame = ttk.Frame(root, padding=16)
    frame.pack()
    ttk.Label(frame, text=os.path.basename(path), font=_bold(root)).pack(anchor="w")
    ttk.Label(frame, text=tr(f"Choose the picture to save as {target_label}.",
                             f"Wähle das Bild, das als {target_label} gespeichert wird."),
              style="Muted.TLabel").pack(anchor="w", pady=(2, 10))

    # a blank image first, so width and height count pixels instead of characters
    state_blank = tk.PhotoImage(master=root, width=1, height=1)
    canvas = tk.Label(frame, image=state_blank, background=root.palette["preview"], borderwidth=0,
                      width=PREVIEW_MAX[0], height=PREVIEW_MAX[1])
    canvas.pack()

    controls = ttk.Frame(frame)
    controls.pack(fill="x", pady=(10, 0))
    position = tk.IntVar(value=0)
    caption = ttk.Label(controls, width=22)

    state = {"shown": None, "pending": None, "photo": None, "result": None}

    def show(i):
        i = max(0, min(source.count - 1, i))
        if state["shown"] == i:
            return
        try:
            img = source.frame(i)
        except Exception as e:
            caption.configure(text=tr(f"Error: {e}", f"Fehler: {e}"))
            return
        state["photo"] = _photo(root, _preview(img))
        canvas.configure(image=state["photo"])
        caption.configure(text=source.describe(i))
        state["shown"] = i

    def on_slide(_value):
        position.set(round(float(scale.get())))
        # videos need ffmpeg per frame, so wait until the slider rests a moment
        if state["pending"]:
            root.after_cancel(state["pending"])
        delay = 150 if isinstance(source, VideoFrames) else 0
        state["pending"] = root.after(delay, lambda: show(position.get()))

    def step(delta):
        i = max(0, min(source.count - 1, position.get() + delta))
        position.set(i)
        scale.set(i)
        show(i)

    ttk.Button(controls, text="◀", width=3, command=lambda: step(-1)).pack(side="left")
    scale = ttk.Scale(controls, from_=0, to=max(source.count - 1, 0), orient="horizontal",
                      length=420, command=on_slide)
    scale.pack(side="left", padx=6, fill="x", expand=True)
    ttk.Button(controls, text="▶", width=3, command=lambda: step(1)).pack(side="left")
    caption.pack(side="left", padx=(10, 0))

    def save():
        try:
            state["result"] = source.frame(position.get())
        except Exception as e:
            message(tr(f"Couldn't read the picture:\n\n{e}",
                       f"Bild konnte nicht gelesen werden:\n\n{e}"), error=True)
            return
        root.destroy()

    buttons = ttk.Frame(frame)
    buttons.pack(fill="x", pady=(14, 0))
    ttk.Button(buttons, text=tr("Cancel", "Abbrechen"), command=root.destroy).pack(side="right")
    ttk.Button(buttons, text=tr(f"Save as {target_label}", f"Als {target_label} speichern"),
               style="Accent.TButton", command=save).pack(side="right", padx=(0, 8))

    root.bind("<Left>", lambda e: step(-1))
    root.bind("<Right>", lambda e: step(1))
    root.bind("<Return>", lambda e: save())
    root.bind("<Escape>", lambda e: root.destroy())

    show(0)
    _center(root)
    root.mainloop()
    return state["result"]


def _is_image(path):
    return group_of(path) == "image"


# --- format picker ---------------------------------------------------------------

def shared_targets(files):
    """Targets every selected file can be converted to, in menu order."""
    lists = [[t for t in targets_for(os.path.splitext(f)[1].lower()) if t is not SEP]
             for f in files]
    return [t for t in lists[0] if all(t in other for other in lists)]


def target_sections(files):
    """The shared targets, split where the context menu has its separator lines."""
    shared = set(shared_targets(files))
    sections, current = [], []
    for t in targets_for(os.path.splitext(files[0])[1].lower()):
        if t is SEP:
            if current:
                sections.append(current)
            current = []
        elif t in shared:
            current.append(t)
    if current:
        sections.append(current)
    return sections


SECTION_TITLES = {
    ("video", 1): ("Just the audio", "Nur der Ton"),
    ("video", 2): ("One frame as a picture", "Ein Einzelbild"),
    ("pdf", 1): ("Every page as a picture", "Jede Seite als Bild"),
    ("image", 1): ("Document", "Dokument"),
    ("image", 2): ("Video", "Video"),
}


def pick_target(files):
    """Format window for "Open with" and the scripts menu. Returns a target, or None."""
    from tkinter import ttk

    sections = target_sections(files)
    if not sections:
        return None
    root = _new_root(APP_NAME)
    frame = ttk.Frame(root, padding=(18, 16, 18, 16))
    frame.pack()
    header = os.path.basename(files[0]) if len(files) == 1 else tr(f"{len(files)} files",
                                                                   f"{len(files)} Dateien")
    ttk.Label(frame, text=header, font=_bold(root)).grid(row=0, column=0, columnspan=4, sticky="w")
    ttk.Label(frame, text=tr("Convert to:", "Umwandeln in:"), style="Muted.TLabel").grid(
        row=1, column=0, columnspan=4, sticky="w", pady=(2, 8))
    chosen = {}

    def choose(target):
        chosen["target"] = target
        root.destroy()

    group = group_of(files[0])
    row, first = 2, None
    for n, section in enumerate(sections):
        if n:
            ttk.Separator(frame).grid(row=row, column=0, columnspan=4, sticky="ew", pady=(10, 6))
            row += 1
            title = SECTION_TITLES.get((group, n))
            if title:
                ttk.Label(frame, text=tr(*title), style="Muted.TLabel").grid(
                    row=row, column=0, columnspan=4, sticky="w", pady=(0, 4))
                row += 1
        for i, target in enumerate(section):
            button = ttk.Button(frame, text=LABELS[target], width=14, command=lambda t=target: choose(t))
            button.grid(row=row + i // 4, column=i % 4, padx=3, pady=3, sticky="ew")
            button.bind("<Return>", lambda e, t=target: choose(t))
            first = first or button
        row += (len(section) + 3) // 4
    ttk.Button(frame, text=tr("Cancel", "Abbrechen"), command=root.destroy).grid(
        row=row, column=3, sticky="ew", padx=3, pady=(14, 0))
    root.bind("<Escape>", lambda e: root.destroy())
    _center(root)
    first.focus_set()
    root.mainloop()
    return chosen.get("target")
