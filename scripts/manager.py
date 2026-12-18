import ctypes
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

def _detect_project_root():
    env = os.environ.get("RODECOMP_ROOT")
    if env and Path(env).is_dir():
        return Path(env).resolve()
    cwd = Path.cwd()
    if (cwd / "mods").is_dir() and (cwd / "scripts" / "manager.py").is_file():
        return cwd.resolve()
    return Path(__file__).resolve().parent.parent

ROOT = _detect_project_root()
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "exe"))
from mods.loader import discover_mods, effective_binary_patch_paths, load_profile, resolve_mods  # noqa: E402
import postprocess  # noqa: E402


def enable_dpi_awareness():
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


enable_dpi_awareness()


# Paleta Material Design 3 Dark (Tonal Elevation)
PALETTE = {
    "bg": "#0F1117",
    "surface_low": "#151821",
    "surface": "#1B1F2A",
    "surface_high": "#232836",
    "surface_highest": "#2C3244",
    "outline": "#383F54",
    "outline_variant": "#272C3B",
    "primary": "#D0BCFF",
    "primary_hover": "#DFD0FF",
    "primary_pressed": "#B69DF8",
    "on_primary": "#25144B",
    "secondary_container": "#2A243B",
    "on_secondary_container": "#E8DEF8",
    "tertiary": "#7CD4FD",
    "text": "#E6E6EB",
    "text_muted": "#A2A8B8",
    "text_dim": "#6E7587",
    "error": "#F2B8B5",
    "error_container": "#4A2328",
    "info_container": "#1E3148",
    "info_text": "#A8D4FF",
    "success": "#81C784",
    "warning": "#FFD54F",
    "input": "#151821",
    "selection": "#3D3256",
    "scroll_track": "#151821",
    "scroll_thumb": "#3A4156",
    "scroll_thumb_hover": "#545E7A",
    "scroll_thumb_active": "#D0BCFF",
}


def list_core_patches():
    core = ROOT / "scripts" / "exe" / "patches"
    if not core.exists():
        return []
    try:
        return postprocess.discover(core)
    except Exception:
        return sorted(core.glob("[0-9][0-9][0-9][0-9]_*.py"))


def draw_rounded_rect(canvas, x1, y1, x2, y2, r, **kwargs):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, **kwargs)


class RoundedContainer(tk.Canvas):
    """Container com fundo e borda realmente arredondados que acompanha o layout."""

    def __init__(self, parent, bg_parent, fill=PALETTE["surface"], border=PALETTE["outline_variant"], radius=14, padx=14, pady=12, **kwargs):
        super().__init__(parent, bg=bg_parent, highlightthickness=0, bd=0, **kwargs)
        self.fill_color = fill
        self.border_color = border
        self.radius = radius
        self.inner = tk.Frame(self, bg=fill)
        self._win = self.create_window((padx, pady), window=self.inner, anchor="nw")
        self._padx = padx
        self._pady = pady
        self.bind("<Configure>", self._on_configure)
        self.inner.bind("<Configure>", self._on_inner_configure)

    def _is_vertically_stretched(self):
        try:
            mgr = self.winfo_manager()
            if mgr == "pack":
                info = self.pack_info()
                return bool(info.get("expand")) or info.get("fill") in ("y", "both")
            if mgr == "grid":
                info = self.grid_info()
                sticky = str(info.get("sticky", ""))
                return "n" in sticky and "s" in sticky
            if mgr == "place":
                return True
        except Exception:
            pass
        try:
            if isinstance(self.master, (ttk.Panedwindow, tk.PanedWindow)):
                return True
        except Exception:
            pass
        return False

    def set_colors(self, fill=None, border=None):
        if fill is not None:
            self.fill_color = fill
            self._apply_bg_recursive(self.inner, fill)
        if border is not None:
            self.border_color = border
        self._redraw()

    def _apply_bg_recursive(self, widget, color):
        try:
            if isinstance(widget, (tk.Frame, tk.Label, tk.Checkbutton)):
                widget.configure(bg=color)
        except Exception:
            pass
        for child in widget.winfo_children():
            self._apply_bg_recursive(child, color)

    def _on_inner_configure(self, _e=None):
        if not self._is_vertically_stretched():
            req_h = self.inner.winfo_reqheight() + self._pady * 2
            if abs(self.winfo_height() - req_h) > 1:
                self.configure(height=req_h)
        self._redraw()

    def _on_configure(self, event):
        inner_w = max(10, event.width - self._padx * 2)
        self.itemconfigure(self._win, width=inner_w)
        if self._is_vertically_stretched():
            inner_h = max(10, event.height - self._pady * 2)
            self.itemconfigure(self._win, height=inner_h)
        self._redraw()

    def _redraw(self):
        self.delete("bg_shape")
        w = max(2, self.winfo_width())
        h = max(2, self.winfo_height())
        if w <= 2 or h <= 2:
            return
        draw_rounded_rect(
            self, 1, 1, w - 1, h - 1, self.radius,
            fill=self.fill_color, outline=self.border_color, width=1, tags="bg_shape"
        )
        self.tag_lower("bg_shape")


class RoundedButton(tk.Canvas):
    """Botão Material Design 3 com cantos arredondados e estados de interação."""

    def __init__(self, parent, text, command=None, variant="filled_tonal", bg_parent=PALETTE["bg"], radius=18, height=36, padx=16, font=("Segoe UI Semibold", 9), **kwargs):
        super().__init__(parent, height=height, bg=bg_parent, highlightthickness=0, bd=0, cursor="hand2", **kwargs)
        self.text = text
        self.command = command
        self.variant = variant
        self.radius = radius
        self.font = font
        self._padx = padx
        self._state = "normal"

        self._themes = {
            "primary": {
                "normal": (PALETTE["primary"], PALETTE["on_primary"], ""),
                "hover": (PALETTE["primary_hover"], PALETTE["on_primary"], ""),
                "pressed": (PALETTE["primary_pressed"], PALETTE["on_primary"], ""),
            },
            "filled_tonal": {
                "normal": (PALETTE["surface_high"], PALETTE["text"], PALETTE["outline_variant"]),
                "hover": (PALETTE["surface_highest"], PALETTE["text"], PALETTE["outline"]),
                "pressed": (PALETTE["secondary_container"], PALETTE["on_secondary_container"], PALETTE["primary"]),
            },
            "outlined": {
                "normal": (bg_parent, PALETTE["text"], PALETTE["outline"]),
                "hover": (PALETTE["surface_high"], PALETTE["text"], PALETTE["primary"]),
                "pressed": (PALETTE["secondary_container"], PALETTE["primary"], PALETTE["primary"]),
            },
            "danger": {
                "normal": (PALETTE["error_container"], PALETTE["error"], ""),
                "hover": ("#5E2C33", PALETTE["error"], PALETTE["error"]),
                "pressed": ("#3D1B20", PALETTE["error"], ""),
            },
        }

        tmp = self.create_text(0, 0, text=text, font=font)
        bbox = self.bbox(tmp)
        self.delete(tmp)
        text_w = (bbox[2] - bbox[0]) if bbox else 60
        self.configure(width=text_w + padx * 2)

        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Enter>", lambda e: self._set_state("hover"))
        self.bind("<Leave>", lambda e: self._set_state("normal"))
        self.bind("<ButtonPress-1>", lambda e: self._set_state("pressed"))
        self.bind("<ButtonRelease-1>", self._on_release)

    def set_variant(self, variant):
        self.variant = variant
        self._redraw()

    def _set_state(self, st):
        self._state = st
        self._redraw()

    def _on_release(self, event):
        inside = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        self._set_state("hover" if inside else "normal")
        if inside and self.command:
            self.command()

    def _redraw(self):
        self.delete("all")
        w = max(4, self.winfo_width())
        h = max(4, self.winfo_height())
        theme = self._themes.get(self.variant, self._themes["filled_tonal"])
        fill, fg, border = theme[self._state]
        draw_rounded_rect(
            self, 1, 1, w - 1, h - 1, self.radius,
            fill=fill, outline=border if border else fill, width=1
        )
        self.create_text(w / 2, h / 2, text=self.text, fill=fg, font=self.font)


class RoundedEntry(tk.Canvas):
    """Campo de texto com borda arredondada e destaque de foco M3."""

    def __init__(self, parent, textvariable, bg_parent=PALETTE["bg"], fill=PALETTE["input"], radius=10, height=34, icon=None, clearable=False, **kwargs):
        super().__init__(parent, height=height, bg=bg_parent, highlightthickness=0, bd=0, **kwargs)
        self.fill = fill
        self.radius = radius
        self.border = PALETTE["outline"]
        self.inner = tk.Frame(self, bg=fill)
        self._win = self.create_window((10, 4), window=self.inner, anchor="nw")

        if icon:
            tk.Label(self.inner, text=icon, bg=fill, fg=PALETTE["text_dim"], font=("Segoe UI", 10)).pack(side="left", padx=(0, 6))

        self.entry = tk.Entry(
            self.inner, textvariable=textvariable, bg=fill, fg=PALETTE["text"],
            insertbackground=PALETTE["primary"], relief="flat", bd=0, font=("Segoe UI", 10)
        )
        self.entry.pack(side="left", fill="both", expand=True)

        if clearable:
            lbl = tk.Label(self.inner, text="✕", bg=fill, fg=PALETTE["text_muted"], font=("Segoe UI", 9), cursor="hand2")
            lbl.pack(side="right", padx=(4, 0))
            lbl.bind("<Button-1>", lambda e: (textvariable.set(""), self.entry.event_generate("<KeyRelease>")))

        self.entry.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.entry.bind("<FocusOut>", lambda e: self._set_focus(False))
        self.bind("<Configure>", self._on_configure)

    def _set_focus(self, focused):
        self.border = PALETTE["primary"] if focused else PALETTE["outline"]
        self._redraw()

    def _on_configure(self, event):
        self.itemconfigure(self._win, width=max(10, event.width - 20), height=max(10, event.height - 8))
        self._redraw()

    def _redraw(self):
        self.delete("box")
        w = max(4, self.winfo_width())
        h = max(4, self.winfo_height())
        draw_rounded_rect(self, 1, 1, w - 1, h - 1, self.radius, fill=self.fill, outline=self.border, width=1, tags="box")
        self.tag_lower("box")


class RoundedChip(tk.Canvas):
    """Chip de metadados arredondado estilo Material 3."""

    def __init__(self, parent, text, bg_parent, fill, fg, radius=8):
        super().__init__(parent, height=24, bg=bg_parent, highlightthickness=0, bd=0)
        self.text = text
        self.fill = fill
        self.fg = fg
        self.radius = radius
        tmp = self.create_text(0, 0, text=text, font=("Segoe UI", 8, "bold"))
        bbox = self.bbox(tmp)
        self.delete(tmp)
        w = ((bbox[2] - bbox[0]) if bbox else 40) + 18
        self.configure(width=w)
        self.bind("<Configure>", lambda e: self._redraw())

    def _redraw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        draw_rounded_rect(self, 0, 0, w, h, self.radius, fill=self.fill, outline="")
        self.create_text(w / 2, h / 2, text=self.text, fill=self.fg, font=("Segoe UI", 8))


class MaterialScrollbar(tk.Canvas):
    def __init__(self, parent, command=None, width=10, bg_parent=PALETTE["scroll_track"], **kwargs):
        super().__init__(parent, width=width, highlightthickness=0, bd=0, bg=bg_parent, **kwargs)
        self.command = command
        self._thumb_color = PALETTE["scroll_thumb"]
        self._thumb = None
        self._pos = (0.0, 1.0)
        self._drag_offset = None
        self._active = False
        self.bind("<Configure>", lambda e: self._redraw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)

    def set(self, first, last):
        try:
            self._pos = (float(first), float(last))
        except Exception:
            self._pos = (0.0, 1.0)
        self._redraw()

    def _thumb_rect(self):
        h = max(1, self.winfo_height())
        w = max(1, self.winfo_width())
        first, last = self._pos
        span = max(0.05, last - first)
        if span >= 0.999:
            pad = 2
            return (pad, pad, w - pad, h - pad, True)
        pad = 2
        track_h = max(1, h - pad * 2)
        thumb_h = max(28, int(track_h * span))
        max_top = track_h - thumb_h
        top = pad + int(max_top * max(0.0, min(1.0, first / max(1e-9, 1.0 - span))))
        return (pad, top, w - pad, top + thumb_h, False)

    def _redraw(self):
        self.delete("thumb")
        x1, y1, x2, y2, hidden = self._thumb_rect()
        if hidden:
            self._thumb = None
            return
        r = max(3, (x2 - x1) // 2)
        self._thumb = draw_rounded_rect(self, x1, y1, x2, y2, r, fill=self._thumb_color, outline="", tags="thumb")

    def _on_enter(self, _e):
        self._thumb_color = PALETTE["scroll_thumb_hover"]
        self._redraw()

    def _on_leave(self, _e):
        if not self._active:
            self._thumb_color = PALETTE["scroll_thumb"]
            self._redraw()

    def _on_press(self, e):
        x1, y1, x2, y2, hidden = self._thumb_rect()
        if hidden or not self.command:
            return
        if y1 <= e.y <= y2:
            self._active = True
            self._drag_offset = e.y - y1
            self._thumb_color = PALETTE["scroll_thumb_active"]
            self._redraw()
        else:
            h = max(1, self.winfo_height() - 4)
            frac = max(0.0, min(1.0, (e.y - 2) / h))
            self.command("moveto", str(frac))

    def _on_drag(self, e):
        if not self._active or self._drag_offset is None or not self.command:
            return
        h = max(1, self.winfo_height())
        pad = 2
        first, last = self._pos
        span = max(0.05, last - first)
        track_h = max(1, h - pad * 2)
        thumb_h = max(28, int(track_h * span))
        max_top = max(1, track_h - thumb_h)
        new_top = max(0, min(max_top, e.y - pad - self._drag_offset))
        frac = new_top / max_top * max(1e-9, 1.0 - span)
        self.command("moveto", str(max(0.0, min(1.0, frac))))

    def _on_release(self, _e):
        self._active = False
        self._drag_offset = None
        self._thumb_color = PALETTE["scroll_thumb_hover"] if self.winfo_containing(*self.winfo_pointerxy()) == self else PALETTE["scroll_thumb"]
        self._redraw()


class ManagerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Rodecomp • Mods & Build")
        self.geometry("1320x880")
        self.minsize(1060, 740)
        self.configure(bg=PALETTE["bg"])

        self.proc = None
        self.queue = queue.Queue()
        self.mod_vars = {}
        self.mod_manifests = {}
        self.mod_options = {}
        self._loading_profile = False

        self.profile_var = tk.StringVar(value="default")
        self.mods_dir_var = tk.StringVar(value=str(ROOT / "mods"))
        self.toolchain_var = tk.StringVar(value=str(ROOT / "tools" / "toolchain"))
        self.out_var = tk.StringVar(value=str(ROOT / "build" / "exe"))
        self.local_only_var = tk.BooleanVar(value=True)
        self.no_postprocess_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="Pronto")
        self.search_var = tk.StringVar(value="")
        self.filter_var = tk.StringVar(value="Todos")
        self.mods_count_var = tk.StringVar(value="")
        self._search_after = None
        self._active_tab = "mods"
        self._wrap_labels = []

        self._apply_theme()
        self._build_ui()
        self.refresh()
        self.after(100, self._poll_queue)

    def _register_wrap_label(self, label, pad=36):
        self._wrap_labels.append((label, pad))
        parent = label.master

        def _update_wrap(event=None, lbl=label, p=pad):
            if not lbl.winfo_exists():
                return
            w = event.width if event else lbl.master.winfo_width()
            if w > 40:
                lbl.configure(wraplength=max(140, w - p))

        parent.bind("<Configure>", _update_wrap, add="+")
        self.after_idle(_update_wrap)

    def _apply_theme(self):
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure(
            ".",
            background=PALETTE["surface"],
            foreground=PALETTE["text"],
            fieldbackground=PALETTE["input"],
            bordercolor=PALETTE["outline"],
            troughcolor=PALETTE["surface_low"],
            font=("Segoe UI", 10),
        )
        style.configure(
            "TCombobox",
            fieldbackground=PALETTE["input"],
            background=PALETTE["surface_high"],
            foreground=PALETTE["text"],
            arrowcolor=PALETTE["primary"],
            bordercolor=PALETTE["outline"],
            lightcolor=PALETTE["outline"],
            darkcolor=PALETTE["outline"],
            padding=6,
            arrowsize=14,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", PALETTE["input"])],
            foreground=[("readonly", PALETTE["text"])],
            selectbackground=[("readonly", PALETTE["input"])],
            selectforeground=[("readonly", PALETTE["text"])],
        )
        self.option_add("*TCombobox*Listbox.background", PALETTE["surface_high"])
        self.option_add("*TCombobox*Listbox.foreground", PALETTE["text"])
        self.option_add("*TCombobox*Listbox.selectBackground", PALETTE["secondary_container"])
        self.option_add("*TCombobox*Listbox.selectForeground", PALETTE["primary"])
        self.option_add("*TCombobox*Listbox.font", ("Segoe UI", 10))

        style.configure("TPanedwindow", background=PALETTE["bg"])
        style.configure("Sash", sashthickness=8, gripcount=0, background=PALETTE["bg"])

    def _build_ui(self):
        # ── Cabeçalho Principal ────────────────────────────────────────────────
        header = tk.Frame(self, bg=PALETTE["bg"], padx=20, pady=14)
        header.pack(fill="x")

        brand = tk.Frame(header, bg=PALETTE["bg"])
        brand.pack(side="left")

        badge = tk.Canvas(brand, width=38, height=38, bg=PALETTE["bg"], highlightthickness=0, bd=0)
        badge.pack(side="left", padx=(0, 12))
        draw_rounded_rect(badge, 1, 1, 37, 37, 11, fill=PALETTE["secondary_container"], outline=PALETTE["primary"], width=1)
        badge.create_text(19, 19, text="R", fill=PALETTE["primary"], font=("Segoe UI Bold", 15))

        title_box = tk.Frame(brand, bg=PALETTE["bg"])
        title_box.pack(side="left")
        tk.Label(title_box, text="Rodecomp", bg=PALETTE["bg"], fg=PALETTE["text"], font=("Segoe UI Semibold", 17)).pack(anchor="w")
        tk.Label(title_box, text="Gerenciador de mods, patches binários e build local", bg=PALETTE["bg"], fg=PALETTE["text_muted"], font=("Segoe UI", 9)).pack(anchor="w")

        # ── Card de Configuração (Diretórios, Perfis e Toolchain) ──────────────
        cfg_wrap = tk.Frame(self, bg=PALETTE["bg"], padx=20)
        cfg_wrap.pack(fill="x", pady=(0, 12))

        cfg_card = RoundedContainer(cfg_wrap, bg_parent=PALETTE["bg"], fill=PALETTE["surface"], border=PALETTE["outline_variant"], radius=16, padx=16, pady=12)
        cfg_card.pack(fill="x")
        cfg = cfg_card.inner

        # Linha 1: Diretório de mods & Perfil
        row1 = tk.Frame(cfg, bg=PALETTE["surface"])
        row1.pack(fill="x", pady=(0, 10))

        tk.Label(row1, text="Diretório de mods", bg=PALETTE["surface"], fg=PALETTE["text_muted"], font=("Segoe UI", 9)).pack(side="left", padx=(0, 8))
        RoundedEntry(row1, self.mods_dir_var, bg_parent=PALETTE["surface"], fill=PALETTE["input"], radius=10, height=34).pack(side="left", fill="x", expand=True, padx=(0, 8))
        RoundedButton(row1, "Procurar", command=self.pick_mods_dir, variant="outlined", bg_parent=PALETTE["surface"], radius=17, height=34, padx=14).pack(side="left", padx=(0, 18))

        tk.Label(row1, text="Perfil", bg=PALETTE["surface"], fg=PALETTE["text_muted"], font=("Segoe UI", 9)).pack(side="left", padx=(0, 8))
        self.profile_combo = ttk.Combobox(row1, textvariable=self.profile_var, width=16)
        self.profile_combo.pack(side="left", padx=(0, 8))
        self.profile_combo.bind("<<ComboboxSelected>>", lambda e: self.load_profile_selection())
        RoundedButton(row1, "Carregar", command=self.load_profile_selection, variant="filled_tonal", bg_parent=PALETTE["surface"], radius=17, height=34, padx=14).pack(side="left", padx=(0, 6))
        RoundedButton(row1, "Salvar", command=self.save_profile_selection, variant="filled_tonal", bg_parent=PALETTE["surface"], radius=17, height=34, padx=14).pack(side="left", padx=(0, 6))
        RoundedButton(row1, "Atualizar", command=self.refresh, variant="outlined", bg_parent=PALETTE["surface"], radius=17, height=34, padx=14).pack(side="left")

        # Linha 2: Toolchain, Saída e Flags
        row2 = tk.Frame(cfg, bg=PALETTE["surface"])
        row2.pack(fill="x")

        tk.Label(row2, text="Toolchain fixo:", bg=PALETTE["surface"], fg=PALETTE["text_muted"], font=("Segoe UI", 9)).pack(side="left", padx=(0, 8))
        tk.Label(row2, text=str(ROOT / "tools" / "toolchain"), bg=PALETTE["surface"], fg=PALETTE["text"], font=("Segoe UI", 9)).pack(side="left", padx=(0, 14))

        RoundedButton(row2, "Abrir pasta do exe", command=self.open_output_dir, variant="outlined", bg_parent=PALETTE["surface"], radius=10, height=34, padx=12).pack(side="left", padx=(0, 14))

        tk.Checkbutton(
            row2, text="Somente local (sem download)", variable=self.local_only_var,
            bg=PALETTE["surface"], fg=PALETTE["text"], activebackground=PALETTE["surface"],
            activeforeground=PALETTE["text"], selectcolor=PALETTE["input"], font=("Segoe UI", 9),
            bd=0, highlightthickness=0, cursor="hand2"
        ).pack(side="left", padx=(0, 12))

        tk.Checkbutton(
            row2, text="Sem pós-processo", variable=self.no_postprocess_var,
            bg=PALETTE["surface"], fg=PALETTE["text"], activebackground=PALETTE["surface"],
            activeforeground=PALETTE["text"], selectcolor=PALETTE["input"], font=("Segoe UI", 9),
            bd=0, highlightthickness=0, cursor="hand2"
        ).pack(side="left")

        # ── Barra Inferior de Ações e Status (empacotada antes do body expansível) ─
        bottom = tk.Frame(self, bg=PALETTE["bg"], padx=20, pady=12)
        bottom.pack(fill="x", side="bottom")

        actions_left = tk.Frame(bottom, bg=PALETTE["bg"])
        actions_left.pack(side="left")

        RoundedButton(actions_left, "Validar compatibilidade", command=self.validate, variant="filled_tonal", bg_parent=PALETTE["bg"], radius=18, height=38, padx=16).pack(side="left", padx=(0, 8))
        actions_right = tk.Frame(bottom, bg=PALETTE["bg"])
        actions_right.pack(side="right")

        RoundedButton(actions_right, "Parar", command=self.stop_process, variant="danger", bg_parent=PALETTE["bg"], radius=18, height=38, padx=16).pack(side="right", padx=(8, 0))
        RoundedButton(actions_right, "Compilar", command=lambda: self.run_build(ide=False), variant="primary", bg_parent=PALETTE["bg"], radius=18, height=38, padx=22, font=("Segoe UI Bold", 10)).pack(side="right", padx=(8, 0))
        RoundedButton(actions_right, "Gerar IDE", command=lambda: self.run_build(ide=True), variant="filled_tonal", bg_parent=PALETTE["bg"], radius=18, height=38, padx=16).pack(side="right")

        # Pill de Status
        status_pill = RoundedContainer(bottom, bg_parent=PALETTE["bg"], fill=PALETTE["surface"], border=PALETTE["outline_variant"], radius=18, padx=14, pady=8)
        status_pill.pack(side="left", padx=(18, 0))
        self.status_dot = tk.Canvas(status_pill.inner, width=10, height=10, bg=PALETTE["surface"], highlightthickness=0, bd=0)
        self.status_dot.pack(side="left", padx=(0, 8))
        self.status_dot.create_oval(1, 1, 9, 9, fill=PALETTE["success"], outline="", tags="dot")
        tk.Label(status_pill.inner, textvariable=self.status_var, bg=PALETTE["surface"], fg=PALETTE["text_muted"], font=("Segoe UI", 9)).pack(side="left")

        # ── Área Principal (Painel Esquerdo: Mods/Patches | Painel Direito: Log) ─
        body = ttk.Panedwindow(self, orient="horizontal")
        body.pack(fill="both", expand=True, padx=20, pady=(0, 4))

        # Painel Esquerdo
        left_card = RoundedContainer(body, bg_parent=PALETTE["bg"], fill=PALETTE["surface"], border=PALETTE["outline_variant"], radius=16, padx=14, pady=14)
        body.add(left_card, weight=3)
        left_inner = left_card.inner

        # Seletor de Abas Estilo Pill M3
        tabs_bar = tk.Frame(left_inner, bg=PALETTE["surface"])
        tabs_bar.pack(fill="x", pady=(0, 10))

        self.tab_mods_btn = RoundedButton(
            tabs_bar, "Mods disponíveis", command=lambda: self._switch_tab("mods"),
            variant="primary", bg_parent=PALETTE["surface"], radius=17, height=34, padx=16
        )
        self.tab_mods_btn.pack(side="left", padx=(0, 8))

        self.tab_core_btn = RoundedButton(
            tabs_bar, "Patches binários (core)", command=lambda: self._switch_tab("core"),
            variant="filled_tonal", bg_parent=PALETTE["surface"], radius=17, height=34, padx=16
        )
        self.tab_core_btn.pack(side="left")

        tk.Label(tabs_bar, textvariable=self.mods_count_var, bg=PALETTE["surface"], fg=PALETTE["text_muted"], font=("Segoe UI", 9)).pack(side="right", pady=6)

        # Conteúdo da Aba 1: Mods
        self.mods_tab = tk.Frame(left_inner, bg=PALETTE["surface"])
        self.mods_tab.pack(fill="both", expand=True)

        mods_subtitle = tk.Label(
            self.mods_tab,
            text="Busque por nome, ID ou descrição. Conflitos e sobreposições são verificados automaticamente ao validar ou compilar.",
            bg=PALETTE["surface"], fg=PALETTE["text_muted"], font=("Segoe UI", 9), justify="left", anchor="w"
        )
        mods_subtitle.pack(fill="x", pady=(0, 10))
        self._register_wrap_label(mods_subtitle, pad=12)

        toolbar = tk.Frame(self.mods_tab, bg=PALETTE["surface"])
        toolbar.pack(fill="x", pady=(0, 10))

        search_box = RoundedEntry(
            toolbar, self.search_var, bg_parent=PALETTE["surface"], fill=PALETTE["input"],
            radius=17, height=34, icon="⌕", clearable=True
        )
        search_box.pack(side="left", fill="x", expand=True, padx=(0, 10))
        search_box.entry.bind("<KeyRelease>", lambda e: self._schedule_mods_render())

        self.filter_combo = ttk.Combobox(
            toolbar, textvariable=self.filter_var,
            values=["Todos", "Selecionados", "Não selecionados"], width=16, state="readonly"
        )
        self.filter_combo.pack(side="left", padx=(0, 8))
        self.filter_combo.bind("<<ComboboxSelected>>", lambda e: self.render_mods_list())

        RoundedButton(toolbar, "Selecionar visíveis", command=self.select_visible_mods, variant="filled_tonal", bg_parent=PALETTE["surface"], radius=17, height=34, padx=12).pack(side="left", padx=(0, 6))
        RoundedButton(toolbar, "Limpar visíveis", command=self.clear_visible_mods, variant="outlined", bg_parent=PALETTE["surface"], radius=17, height=34, padx=12).pack(side="left")

        mods_wrap = tk.Frame(self.mods_tab, bg=PALETTE["surface_low"])
        mods_wrap.pack(fill="both", expand=True)

        self.mods_canvas = tk.Canvas(mods_wrap, bg=PALETTE["surface_low"], highlightthickness=0, bd=0)
        self.mods_scroll = MaterialScrollbar(mods_wrap, command=self.mods_canvas.yview, width=10, bg_parent=PALETTE["surface_low"])
        self.mods_inner = tk.Frame(self.mods_canvas, bg=PALETTE["surface_low"])
        self.mods_window = self.mods_canvas.create_window((0, 0), window=self.mods_inner, anchor="nw")
        self.mods_inner.bind("<Configure>", lambda e: self.mods_canvas.configure(scrollregion=self.mods_canvas.bbox("all")))
        self.mods_canvas.bind("<Configure>", lambda e: self.mods_canvas.itemconfigure(self.mods_window, width=e.width))
        self.mods_canvas.configure(yscrollcommand=self.mods_scroll.set)
        self.mods_canvas.pack(side="left", fill="both", expand=True, padx=(4, 0), pady=4)
        self.mods_scroll.pack(side="right", fill="y", padx=4, pady=6)
        self._bind_mousewheel(self.mods_canvas)

        # Conteúdo da Aba 2: Patches Core
        self.core_tab = tk.Frame(left_inner, bg=PALETTE["surface"])
        core_subtitle = tk.Label(
            self.core_tab,
            text="Patches aplicados de scripts/exe/patches (ordem NNNN). A sobreposição de escritas binárias é verificada no pós-processo.",
            bg=PALETTE["surface"], fg=PALETTE["text_muted"], font=("Segoe UI", 9), justify="left", anchor="w"
        )
        core_subtitle.pack(fill="x", pady=(0, 10))
        self._register_wrap_label(core_subtitle, pad=12)

        core_box = RoundedContainer(self.core_tab, bg_parent=PALETTE["surface"], fill=PALETTE["surface_low"], border=PALETTE["outline_variant"], radius=12, padx=12, pady=10)
        core_box.pack(fill="both", expand=True)
        self.core_list = tk.Text(
            core_box.inner, wrap="word", bg=PALETTE["surface_low"], fg=PALETTE["text"],
            insertbackground=PALETTE["primary"], selectbackground=PALETTE["selection"],
            relief="flat", bd=0, font=("Consolas", 10)
        )
        self.core_list.pack(fill="both", expand=True)
        self._bind_mousewheel(self.core_list)

        # Painel Direito: Log de Execução
        right_card = RoundedContainer(body, bg_parent=PALETTE["bg"], fill=PALETTE["surface"], border=PALETTE["outline_variant"], radius=16, padx=14, pady=14)
        body.add(right_card, weight=2)
        right_inner = right_card.inner

        log_hdr = tk.Frame(right_inner, bg=PALETTE["surface"])
        log_hdr.pack(fill="x", pady=(0, 10))
        tk.Label(log_hdr, text="CONSOLE DE SAÍDA", bg=PALETTE["surface"], fg=PALETTE["primary"], font=("Segoe UI Semibold", 9)).pack(side="left", pady=4)
        RoundedButton(log_hdr, "Limpar log", command=lambda: self.log.delete("1.0", "end"), variant="outlined", bg_parent=PALETTE["surface"], radius=14, height=28, padx=10, font=("Segoe UI", 8)).pack(side="right")

        log_box = RoundedContainer(right_inner, bg_parent=PALETTE["surface"], fill=PALETTE["surface_low"], border=PALETTE["outline_variant"], radius=12, padx=12, pady=10)
        log_box.pack(fill="both", expand=True)
        self.log = tk.Text(
            log_box.inner, wrap="word", bg=PALETTE["surface_low"], fg=PALETTE["text"],
            insertbackground=PALETTE["primary"], selectbackground=PALETTE["selection"],
            relief="flat", bd=0, font=("Consolas", 9)
        )
        self.log.pack(fill="both", expand=True)
        self._bind_mousewheel(self.log)

    def _bind_mousewheel(self, widget):
        def _on_mousewheel(event):
            # Verificar qual widget está sob o cursor neste exato momento ou usar widget específico
            # Em vez de bind_all global que afeta todos os widgets ao mesmo tempo,
            # fazemos o bind local usando <Enter> e <Leave> para ativar o scroll apenas no widget sob o mouse.
            pass

        # Abordagem robusta com Enter / Leave para scroll correto apenas no widget sob o cursor
        def _scroll_action(event):
            delta = int(-1 * (event.delta / 120)) if event.delta else (1 if event.num == 5 else -1)
            try:
                if isinstance(widget, tk.Canvas):
                    widget.yview_scroll(delta, "units")
                elif isinstance(widget, tk.Text):
                    widget.yview_scroll(delta, "units")
            except Exception:
                pass
            return "break"

        def _on_enter(e):
            widget.bind_all("<MouseWheel>", _scroll_action)
            widget.bind_all("<Button-4>", _scroll_action)
            widget.bind_all("<Button-5>", _scroll_action)

        def _on_leave(e):
            try:
                widget.unbind_all("<MouseWheel>")
                widget.unbind_all("<Button-4>")
                widget.unbind_all("<Button-5>")
            except Exception:
                pass

        widget.bind("<Enter>", _on_enter)
        widget.bind("<Leave>", _on_leave)

    def log_line(self, text):
        self.log.insert("end", text + "\n")
        self.log.see("end")

    def set_status(self, text):
        self.status_var.set(text)
        low = text.lower()
        color = PALETTE["success"]
        if any(k in low for k in ("erro", "falha", "conflito")):
            color = PALETTE["error"]
        elif any(k in low for k in ("executando", "interrompendo")):
            color = PALETTE["warning"]
        self.status_dot.itemconfigure("dot", fill=color)

    def pick_mods_dir(self):
        path = filedialog.askdirectory(initialdir=self.mods_dir_var.get() or str(ROOT))
        if path:
            self.mods_dir_var.set(path)
            self.refresh()

    def _schedule_mods_render(self):
        if self._search_after:
            try:
                self.after_cancel(self._search_after)
            except Exception:
                pass
        self._search_after = self.after(120, self.render_mods_list)

    def _mod_card(self, parent, mod_id, mod):
        var = self.mod_vars[mod_id]
        selected = bool(var.get())
        border = PALETTE["primary"] if selected else PALETTE["outline_variant"]
        bg = PALETTE["secondary_container"] if selected else PALETTE["surface_high"]

        card = RoundedContainer(parent, bg_parent=PALETTE["surface_low"], fill=bg, border=border, radius=14, padx=16, pady=12)
        card.pack(fill="x", padx=6, pady=5)
        inner = card.inner

        top = tk.Frame(inner, bg=bg)
        top.pack(fill="x")

        name = (mod.get("name") or mod_id).strip() or mod_id
        version = str(mod.get("version") or "").strip()

        right_meta = tk.Frame(top, bg=bg)
        right_meta.pack(side="right", padx=(8, 0))
        if version:
            tk.Label(right_meta, text=f"v{version}", bg=bg, fg=PALETTE["text_dim"], font=("Segoe UI", 9)).pack(side="right", padx=(8, 0))
        tk.Label(right_meta, text=mod_id, bg=bg, fg=PALETTE["tertiary"], font=("Consolas", 9)).pack(side="right")

        cb = tk.Checkbutton(
            top, text=name, variable=var, bg=bg, fg=PALETTE["text"],
            activebackground=bg, activeforeground=PALETTE["text"],
            selectcolor=PALETTE["input"], font=("Segoe UI Semibold", 11),
            anchor="w", justify="left", bd=0, highlightthickness=0, cursor="hand2"
        )
        cb.pack(side="left", fill="x", expand=True)

        desc = str(mod.get("description") or "").strip()
        if not desc:
            desc = 'Sem descrição (adicione o campo "description" em mod.json).'
            desc_fg = PALETTE["text_dim"]
        else:
            desc_fg = PALETTE["text_muted"]
        desc_lbl = tk.Label(inner, text=desc, bg=bg, fg=desc_fg, font=("Segoe UI", 9), justify="left", anchor="w")
        desc_lbl.pack(fill="x", pady=(6, 4))

        def _sync_card_wrap(event=None, lbl=desc_lbl, chk=cb, rmeta=right_meta):
            if not lbl.winfo_exists():
                return
            w = event.width if event else inner.winfo_width()
            if w > 60:
                lbl.configure(wraplength=max(120, w - 8))
                meta_w = rmeta.winfo_reqwidth() + 28
                chk.configure(wraplength=max(100, w - meta_w))

        inner.bind("<Configure>", _sync_card_wrap, add="+")
        self.after_idle(_sync_card_wrap)

        meta = []
        bp = mod.get("binary_patches", []) or []
        compile_cfg = mod.get("compile", {}) or {}
        ru = compile_cfg.get("replace_units", {}) or {}
        au = compile_cfg.get("add_units", []) or []
        eu = compile_cfg.get("exe_only_units", []) or []
        if bp:
            meta.append(f"Binários: {len(bp)}")
        if ru:
            meta.append(f"Substitui: {len(ru)}")
        if au or eu:
            meta.append(f"Extras: {len(au) + len(eu)}")

        req = mod.get("requires", []) or []
        conf = mod.get("conflicts", []) or []

        if meta or req or conf:
            chips = tk.Frame(inner, bg=bg)
            chips.pack(fill="x", pady=(4, 0))
            for m in meta:
                RoundedChip(chips, m, bg_parent=bg, fill=PALETTE["surface_highest"], fg=PALETTE["text_muted"]).pack(side="left", padx=(0, 6))
            if req:
                RoundedChip(chips, "Requer: " + ", ".join(map(str, req)), bg_parent=bg, fill=PALETTE["info_container"], fg=PALETTE["info_text"]).pack(side="left", padx=(0, 6))
            if conf:
                RoundedChip(chips, "Conflita: " + ", ".join(map(str, conf)), bg_parent=bg, fill=PALETTE["error_container"], fg=PALETTE["error"]).pack(side="left", padx=(0, 6))

        def _sync_card_style():
            is_sel = bool(var.get())
            new_bg = PALETTE["secondary_container"] if is_sel else PALETTE["surface_high"]
            new_border = PALETTE["primary"] if is_sel else PALETTE["outline_variant"]
            card.set_colors(fill=new_bg, border=new_border)
            for child in chips.winfo_children() if (meta or req or conf) else []:
                if isinstance(child, RoundedChip):
                    child.configure(bg=new_bg)

        card._sync_style = _sync_card_style
        desc_lbl.bind("<Button-1>", lambda e: cb.invoke())

    def _ensure_mod_var(self, mod_id):
        if mod_id in self.mod_vars:
            return self.mod_vars[mod_id]
        var = tk.BooleanVar(value=False)
        self.mod_vars[mod_id] = var

        def _on_toggle(mid=mod_id, v=var):
            if self._loading_profile:
                return
            if v.get():
                self._on_mod_enabled(mid)
            if self.filter_var.get() != "Todos":
                self._schedule_mods_render()
            else:
                self._update_mods_count()
                if hasattr(self, "mods_inner"):
                    for w in self.mods_inner.winfo_children():
                        if hasattr(w, "_sync_style"):
                            w._sync_style()
        try:
            var.trace_add('write', lambda *_args, cb=_on_toggle: cb())
        except Exception:
            pass
        return var

    def _filtered_mod_items(self):
        query = (self.search_var.get() or "").strip().lower()
        mode = self.filter_var.get() or "Todos"
        items = []
        for mod_id, mod in self.mod_manifests.items():
            selected = bool(self.mod_vars.get(mod_id) and self.mod_vars[mod_id].get())
            if mode == "Selecionados" and not selected:
                continue
            if mode == "Não selecionados" and selected:
                continue
            if query:
                hay = " ".join([
                    str(mod_id),
                    str(mod.get("name") or ""),
                    str(mod.get("description") or ""),
                    str(mod.get("version") or ""),
                ]).lower()
                if query not in hay:
                    continue
            items.append((mod_id, mod))
        items.sort(key=lambda x: (str(x[1].get("name") or x[0]).lower(), x[0]))
        return items

    def _update_mods_count(self):
        total = len(self.mod_manifests)
        selected = len(self.selected_mods())
        shown = len(self._filtered_mod_items()) if hasattr(self, 'mods_inner') else total
        self.mods_count_var.set(f"{shown} visível(is) • {selected} selecionado(s) • {total} total")

    def render_mods_list(self):
        self._search_after = None
        if not hasattr(self, 'mods_inner'):
            return
        for w in self.mods_inner.winfo_children():
            w.destroy()
        items = self._filtered_mod_items()
        if not self.mod_manifests:
            empty = RoundedContainer(self.mods_inner, bg_parent=PALETTE["surface_low"], fill=PALETTE["surface_high"], border=PALETTE["outline_variant"], radius=14, padx=18, pady=18)
            empty.pack(fill="x", padx=6, pady=8)
            tk.Label(empty.inner, text="Nenhum mod encontrado", bg=PALETTE["surface_high"], fg=PALETTE["text"], font=("Segoe UI Semibold", 11)).pack(anchor="w")
            empty_desc = tk.Label(empty.inner, text="Crie uma pasta em mods/<id>/ com um arquivo mod.json contendo id, name, version e description.", bg=PALETTE["surface_high"], fg=PALETTE["text_muted"], font=("Segoe UI", 9), justify="left", anchor="w")
            empty_desc.pack(fill="x", pady=(6, 0))
            self._register_wrap_label(empty_desc, pad=12)
        elif not items:
            empty = RoundedContainer(self.mods_inner, bg_parent=PALETTE["surface_low"], fill=PALETTE["surface_high"], border=PALETTE["outline_variant"], radius=14, padx=18, pady=18)
            empty.pack(fill="x", padx=6, pady=8)
            tk.Label(empty.inner, text="Nenhum mod corresponde à busca/filtro", bg=PALETTE["surface_high"], fg=PALETTE["text"], font=("Segoe UI Semibold", 11)).pack(anchor="w")
            empty_desc = tk.Label(empty.inner, text="Ajuste a pesquisa ou o filtro (Todos / Selecionados / Não selecionados).", bg=PALETTE["surface_high"], fg=PALETTE["text_muted"], font=("Segoe UI", 9), justify="left", anchor="w")
            empty_desc.pack(fill="x", pady=(6, 0))
            self._register_wrap_label(empty_desc, pad=12)
        else:
            for mod_id, mod in items:
                self._mod_card(self.mods_inner, mod_id, mod)
        self._update_mods_count()
        self.mods_canvas.yview_moveto(0.0)

    def select_visible_mods(self):
        for mod_id, _ in self._filtered_mod_items():
            self.mod_vars[mod_id].set(True)
        self.render_mods_list()

    def clear_visible_mods(self):
        for mod_id, _ in self._filtered_mod_items():
            self.mod_vars[mod_id].set(False)
        self.render_mods_list()

    def refresh(self):
        mods_dir = Path(self.mods_dir_var.get())
        previous_selected = self.selected_mods() if self.mod_vars else []
        self.mod_vars.clear()
        self.mod_manifests.clear()
        try:
            mods = discover_mods(mods_dir)
        except Exception as e:
            mods = {}
            self.log_line(f"Erro ao ler mods: {e}")
        self.mod_manifests = mods
        for mod_id in mods:
            self._ensure_mod_var(mod_id)
        prev = set(previous_selected)
        self._loading_profile = True
        try:
            for mod_id, var in self.mod_vars.items():
                var.set(mod_id in prev)
        finally:
            self._loading_profile = False
        profiles = ["default"]
        pdir = mods_dir / "profiles"
        if pdir.exists():
            for p in sorted(pdir.glob("*.json")):
                if p.stem not in profiles:
                    profiles.append(p.stem)
        self.profile_combo["values"] = profiles
        self.core_list.delete("1.0", "end")
        core = list_core_patches()
        for p in core:
            try:
                doc = (postprocess.load(p).__doc__ or "").strip().splitlines()[0]
            except Exception:
                doc = ""
            self.core_list.insert("end", f"{p.stem}\n  {doc}\n\n")
        self.render_mods_list()
        self.set_status(f"{len(mods)} mod(s) • {len(core)} patch(es) core")
        self.log_line(f"Atualizado: {len(mods)} mods, {len(core)} patches core em {mods_dir}.")

    def selected_mods(self):
        return [mod_id for mod_id, var in self.mod_vars.items() if var.get()]

    def load_profile_selection(self):
        mods_dir = Path(self.mods_dir_var.get())
        try:
            profile = load_profile(mods_dir, self.profile_var.get())
        except Exception as e:
            messagebox.showerror("Perfil", str(e))
            return
        self._loading_profile = True
        try:
            self.mod_options = profile.get("options", {}) if isinstance(profile.get("options", {}), dict) else {}
            enabled = set(profile.get("enabled", []))
            for mod_id, var in self.mod_vars.items():
                var.set(mod_id in enabled)
        finally:
            self._loading_profile = False
        self._apply_all_mod_configs()
        self.render_mods_list()
        self.set_status(f"Perfil '{self.profile_var.get()}' carregado ({len(enabled)} habilitado(s))")
        self.log_line(f"Perfil '{self.profile_var.get()}' carregado: {len(enabled)} mod(s) habilitado(s).")

    def save_profile_selection(self):
        mods_dir = Path(self.mods_dir_var.get())
        pdir = mods_dir / "profiles"
        pdir.mkdir(parents=True, exist_ok=True)
        path = pdir / f"{self.profile_var.get()}.json"
        data = {"enabled": self.selected_mods(), "options": self.mod_options or {}}
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        self.set_status(f"Perfil salvo: {path.name}")
        self.log_line(f"Perfil salvo: {path}")

    def _resolve_current(self, include_core=True):
        return resolve_mods(self.mods_dir_var.get(), enabled_ids=self.selected_mods(), profile_name=None, include_core_patches=include_core)

    def _mods_root(self):
        return Path(self.mods_dir_var.get())

    def _on_mod_enabled(self, mod_id):
        if mod_id == 'custom-icon':
            self._configure_custom_icon(prompt=True)
        elif mod_id == 'custom-window-title':
            self._configure_custom_window_title(prompt=True)
        elif mod_id == 'grfs-embedded':
            self._configure_grfs_embedded(prompt=True)
        elif mod_id == 'fps-counter':
            self._configure_fps_counter(prompt=True)
        elif mod_id == 'skill-aoe-cells':
            self._configure_skill_aoe_cells(prompt=True)

    def _apply_all_mod_configs(self):
        try:
            self._apply_custom_icon_config()
        except Exception as e:
            self.log_line(f"Aviso (custom-icon): {e}")
        try:
            self._apply_custom_window_title_config()
        except Exception as e:
            self.log_line(f"Aviso (custom-window-title): {e}")
        try:
            self._apply_grfs_embedded_config()
        except Exception as e:
            self.log_line(f"Aviso (grfs-embedded): {e}")
        try:
            self._apply_fps_counter_config()
        except Exception as e:
            self.log_line(f"Aviso (fps-counter): {e}")
        try:
            self._apply_skill_aoe_cells_config()
        except Exception as e:
            self.log_line(f"Aviso (skill-aoe-cells): {e}")

    def _configure_custom_icon(self, prompt=False):
        opts = self.mod_options.setdefault('custom-icon', {}) if isinstance(self.mod_options, dict) else {}
        if not isinstance(self.mod_options, dict):
            self.mod_options = {}
            opts = self.mod_options.setdefault('custom-icon', {})
        if prompt:
            path = filedialog.askopenfilename(title='Selecione o ícone (.ico)', filetypes=[('Ícone do Windows', '*.ico'), ('Todos os arquivos', '*.*')])
            if not path:
                self.log_line('custom-icon: seleção cancelada (mantendo configuração atual, se houver).')
                return
            if not path.lower().endswith('.ico'):
                messagebox.showerror('Ícone personalizado', 'Selecione um arquivo com extensão .ico.')
                return
            try:
                with open(path, 'rb') as f:
                    hdr = f.read(4)
                if len(hdr) < 4 or hdr[:4] != b'\x00\x00\x01\x00':
                    messagebox.showerror('Ícone personalizado', 'O arquivo selecionado não parece ser um .ico válido.')
                    return
            except Exception as e:
                messagebox.showerror('Ícone personalizado', f'Não foi possível ler o arquivo: {e}')
                return
            opts['ico_path'] = path
            self.mod_options['custom-icon'] = opts
            self.log_line(f"custom-icon: ícone selecionado: {path}")
        self._apply_custom_icon_config()
        if prompt:
            self.save_profile_selection()

    def _find_rc_exe(self):
        candidates = []
        toolchain = Path(self.toolchain_var.get().strip()) if self.toolchain_var.get().strip() else (ROOT / 'tools' / 'toolchain')
        for base in [toolchain, ROOT / 'tools' / 'toolchain']:
            if not base.exists():
                continue
            kits = base / 'Program Files' / 'Windows Kits' / '10' / 'bin'
            if kits.exists():
                candidates += sorted(kits.glob('**/x86/rc.exe'), reverse=True)
                candidates += sorted(kits.glob('**/x64/rc.exe'), reverse=True)
                candidates += sorted(kits.glob('**/rc.exe'), reverse=True)
        from shutil import which
        w = which('rc') or which('rc.exe')
        if w:
            candidates.append(Path(w))
        for c in candidates:
            try:
                if c.exists():
                    return c
            except Exception:
                pass
        return None

    def _apply_custom_icon_config(self):
        mod_dir = self._mods_root() / 'custom-icon'
        if not mod_dir.exists():
            return
        opts = self.mod_options.get('custom-icon') if isinstance(self.mod_options, dict) else None
        if not isinstance(opts, dict):
            return
        src = opts.get('ico_path')
        ico_dst = mod_dir / 'icon.ico'
        if src:
            try:
                src_path = Path(src)
                if src_path.exists() and src_path.resolve() != ico_dst.resolve():
                    shutil.copyfile(src_path, ico_dst)
                    self.log_line(f"custom-icon: icon.ico atualizado em {ico_dst}")
            except Exception as e:
                self.log_line(f"custom-icon: falha ao copiar ícone: {e}")
        if ico_dst.exists():
            rc_exe = self._find_rc_exe()
            rc_file = mod_dir / 'icon.rc'
            res_file = mod_dir / 'icon.res'
            if rc_exe and rc_file.exists():
                try:
                    r = subprocess.run([str(rc_exe), '/nologo', '/fo', str(res_file), str(rc_file)], cwd=str(mod_dir), capture_output=True, text=True)
                    if r.returncode == 0:
                        self.log_line(f"custom-icon: icon.res regenerado com {rc_exe}")
                    else:
                        msg = (r.stdout or '') + (r.stderr or '')
                        self.log_line(f"custom-icon: rc.exe falhou ({r.returncode}): {msg.strip()[:300]}")
                except Exception as e:
                    self.log_line(f"custom-icon: falha ao executar rc.exe: {e}")
            else:
                self.log_line('custom-icon: rc.exe não encontrado; icon.res não foi regenerado (compile com resource compiler disponível ou regenere manualmente).')

    def _escape_c_string(self, s):
        return s.replace('\\', '\\\\').replace('"', '\\"').replace('\r', '').replace('\n', '')

    def _configure_custom_window_title(self, prompt=False):
        opts = self.mod_options.setdefault('custom-window-title', {}) if isinstance(self.mod_options, dict) else {}
        if not isinstance(self.mod_options, dict):
            self.mod_options = {}
            opts = self.mod_options.setdefault('custom-window-title', {})
        if prompt:
            current = opts.get('title') or 'Ragnarok'
            title = simpledialog.askstring('Título da janela', 'Informe o título da janela:', initialvalue=str(current), parent=self)
            if title is None:
                self.log_line('custom-window-title: alteração cancelada (mantendo configuração atual, se houver).')
                return
            title = title.strip()
            if title == '':
                messagebox.showerror('Título da janela', 'O título não pode ser vazio.')
                return
            opts['title'] = title
            self.mod_options['custom-window-title'] = opts
            self.log_line(f"custom-window-title: título definido para '{title}'")
        self._apply_custom_window_title_config()
        if prompt:
            self.save_profile_selection()

    def _apply_custom_window_title_config(self):
        mod_dir = self._mods_root() / 'custom-window-title'
        launcher = mod_dir / 'src' / 'Launcher.cpp'
        if not launcher.exists():
            return
        opts = self.mod_options.get('custom-window-title') if isinstance(self.mod_options, dict) else None
        if not isinstance(opts, dict):
            return
        title = opts.get('title')
        if not title:
            return
        title = str(title)
        try:
            text = launcher.read_text(encoding='utf-8-sig')
            esc = self._escape_c_string(title)
            new_text, n = re.subn(
                r'(CreateApplicationWindow\(\s*0\s*,\s*windowClass\.lpszClassName\s*,\s*)"([^"]*)"',
                lambda m: m.group(1) + '"' + esc + '"',
                text,
                count=1,
            )
            if n == 0:
                self.log_line('custom-window-title: ponto de título não encontrado em src/Launcher.cpp.')
                return
            launcher.write_text(new_text, encoding='utf-8-sig', newline='')
            self.log_line(f"custom-window-title: Launcher.cpp atualizado com título '{title}'")
        except Exception as e:
            self.log_line(f"custom-window-title: falha ao aplicar título: {e}")

    def _read_embedded_grfs(self, launcher):
        try:
            text = launcher.read_text(encoding='utf-8-sig')
        except Exception:
            return []
        import re
        m = re.search(r'static\s+const\s+char\*\s+embeddedGrfs\s*\[\]\s*=\s*\{([^}]*)\}', text)
        if not m:
            return []
        body = m.group(1)
        return [x.strip().strip('\"') for x in body.split(',') if x.strip().strip('\"')]

    def _configure_grfs_embedded(self, prompt=False):
        opts = self.mod_options.setdefault('grfs-embedded', {}) if isinstance(self.mod_options, dict) else {}
        if not isinstance(self.mod_options, dict):
            self.mod_options = {}
            opts = self.mod_options.setdefault('grfs-embedded', {})
        mod_dir = self._mods_root() / 'grfs-embedded'
        launcher = mod_dir / 'src' / 'Launcher.cpp'
        if prompt:
            current = opts.get('grfs')
            if not current and launcher.exists():
                current = self._read_embedded_grfs(launcher)
            if not current:
                current = ['data.grf']
            initial = '\n'.join(current)
            value = simpledialog.askstring(
                'GRFs embutidos',
                'Informe a lista de GRFs (uma por linha ou separadas por vírgula), na ordem desejada:',
                initialvalue=initial, parent=self)
            if value is None:
                self.log_line('grfs-embedded: alteração cancelada (mantendo configuração atual, se houver).')
                return
            items = [x.strip() for x in value.replace(',', '\n').split('\n')]
            items = [x for x in items if x]
            if not items:
                messagebox.showerror('GRFs embutidos', 'A lista não pode ser vazia.')
                return
            opts['grfs'] = items
            self.mod_options['grfs-embedded'] = opts
            self.log_line(f"grfs-embedded: {len(items)} GRF(s) definido(s)")
        self._apply_grfs_embedded_config()
        if prompt:
            self.save_profile_selection()

    def _apply_grfs_embedded_config(self):
        mod_dir = self._mods_root() / 'grfs-embedded'
        launcher = mod_dir / 'src' / 'Launcher.cpp'
        if not launcher.exists():
            return
        opts = self.mod_options.get('grfs-embedded') if isinstance(self.mod_options, dict) else None
        if not isinstance(opts, dict):
            return
        grfs = opts.get('grfs')
        if not grfs:
            return
        try:
            import re
            text = launcher.read_text(encoding='utf-8-sig')
            entries = ',\n'.join('      "' + str(g).replace('\\', '\\\\').replace('"', '\\"') + '"' for g in grfs)
            new_block = '    static const char* embeddedGrfs[] = {\n' + entries + ',\n    };'
            new_text, n = re.subn(
                r'    static const char\* embeddedGrfs\[\] = \{[^}]*\};',
                new_block,
                text,
                count=1,
            )
            if n == 0:
                self.log_line('grfs-embedded: bloco embeddedGrfs não encontrado em src/Launcher.cpp.')
                return
            launcher.write_text(new_text, encoding='utf-8-sig', newline='')
            self.log_line(f"grfs-embedded: Launcher.cpp atualizado com {len(grfs)} GRF(s)")
        except Exception as e:
            self.log_line(f'grfs-embedded: falha ao aplicar lista: {e}')


    def _configure_fps_counter(self, prompt=False):
        opts = self.mod_options.setdefault('fps-counter', {}) if isinstance(self.mod_options, dict) else {}
        if not isinstance(self.mod_options, dict):
            self.mod_options = {}
            opts = self.mod_options.setdefault('fps-counter', {})
        if prompt:
            current = str(opts.get('position') or 'top-left')
            choices = ['top-left', 'top-right', 'bottom-left', 'bottom-right']
            labels = {
                'top-left': 'Superior esquerdo (top-left)',
                'top-right': 'Superior direito (top-right)',
                'bottom-left': 'Inferior esquerdo (bottom-left)',
                'bottom-right': 'Inferior direito (bottom-right)',
            }
            dlg = tk.Toplevel(self)
            dlg.title('Contador de FPS')
            dlg.transient(self)
            dlg.grab_set()
            dlg.resizable(False, False)
            dlg.configure(bg=PALETTE['bg'])
            frm = tk.Frame(dlg, bg=PALETTE['bg'], padx=16, pady=14)
            frm.pack(fill='both', expand=True)
            tk.Label(frm, text='Selecione a posição do contador de FPS:', bg=PALETTE['bg'], fg=PALETTE['text'], font=('Segoe UI', 10)).pack(anchor='w', pady=(0, 8))
            var = tk.StringVar(value=current if current in choices else 'top-left')
            combo = ttk.Combobox(frm, textvariable=var, values=[labels[c] for c in choices], state='readonly', width=34)
            for i, c in enumerate(choices):
                if c == var.get():
                    combo.current(i)
                    break
            combo.pack(fill='x', pady=(0, 12))
            result = {'value': None}
            def _ok():
                idx = combo.current()
                if idx < 0 or idx >= len(choices):
                    result['value'] = var.get()
                else:
                    result['value'] = choices[idx]
                dlg.destroy()
            def _cancel():
                dlg.destroy()
            btns = tk.Frame(frm, bg=PALETTE['bg'])
            btns.pack(fill='x')
            RoundedButton(btns, 'Cancelar', command=_cancel, variant='outlined', bg_parent=PALETTE['bg'], radius=14, height=30, padx=12).pack(side='right')
            RoundedButton(btns, 'OK', command=_ok, variant='filled', bg_parent=PALETTE['bg'], radius=14, height=30, padx=12).pack(side='right', padx=(0, 8))
            dlg.update_idletasks()
            try:
                x = self.winfo_rootx() + (self.winfo_width() // 2) - (dlg.winfo_width() // 2)
                y = self.winfo_rooty() + (self.winfo_height() // 2) - (dlg.winfo_height() // 2)
                dlg.geometry(f'+{max(0,x)}+{max(0,y)}')
            except Exception:
                pass
            dlg.protocol('WM_DELETE_WINDOW', _cancel)
            self.wait_window(dlg)
            if result['value'] is None:
                self.log_line('fps-counter: alteração cancelada (mantendo configuração atual, se houver).')
                return
            pos = str(result['value']).strip()
            if pos not in choices:
                messagebox.showerror('Contador de FPS', 'Posição inválida.')
                return
            opts['position'] = pos
            self.mod_options['fps-counter'] = opts
            self.log_line(f"fps-counter: posição definida para '{pos}'")
        self._apply_fps_counter_config()
        if prompt:
            self.save_profile_selection()

    def _apply_fps_counter_config(self):
        mod_dir = self._mods_root() / 'fps-counter'
        src = mod_dir / 'src' / 'UIWindowMgr.cpp'
        if not src.exists():
            return
        opts = self.mod_options.get('fps-counter') if isinstance(self.mod_options, dict) else None
        if not isinstance(opts, dict):
            return
        pos = opts.get('position')
        if not pos:
            return
        pos = str(pos).strip()
        if pos not in ('top-left', 'top-right', 'bottom-left', 'bottom-right'):
            self.log_line(f"fps-counter: posição inválida '{pos}' (use top-left, top-right, bottom-left, bottom-right).")
            return
        try:
            text2 = src.read_text(encoding='utf-8-sig')
            new_text, n = re.subn(
                r'(static\s+const\s+char\*\s+kFpsCounterPosition\s*=\s*)"([^"]*)"\s*;',
                lambda m: m.group(1) + '"' + pos + '";',
                text2,
                count=1,
            )
            if n == 0:
                self.log_line('fps-counter: constante kFpsCounterPosition não encontrada em src/UIWindowMgr.cpp.')
                return
            src.write_text(new_text, encoding='utf-8-sig', newline='')
            self.log_line(f"fps-counter: UIWindowMgr.cpp atualizado com posição '{pos}'")
        except Exception as e:
            self.log_line(f'fps-counter: falha ao aplicar posição: {e}')

    def _configure_skill_aoe_cells(self, prompt=False):
        opts = self.mod_options.setdefault('skill-aoe-cells', {}) if isinstance(self.mod_options, dict) else {}
        if not isinstance(self.mod_options, dict):
            self.mod_options = {}
            opts = self.mod_options.setdefault('skill-aoe-cells', {})
        colors = [
            ('red', 'Vermelho (padrão)', '0xC0FF0000'),
            ('green', 'Verde', '0xC000FF00'),
            ('blue', 'Azul', '0xC00060FF'),
            ('yellow', 'Amarelo', '0xC0FFFF00'),
            ('cyan', 'Ciano', '0xC000FFFF'),
            ('magenta', 'Magenta', '0xC0FF00FF'),
            ('white', 'Branco', '0xC0FFFFFF'),
            ('orange', 'Laranja', '0xC0FF8000'),
        ]
        keys = [c[0] for c in colors]
        labels = {c[0]: c[1] for c in colors}
        values = {c[0]: c[2] for c in colors}
        if prompt:
            current = str(opts.get('color') or 'red')
            if current not in labels:
                current = 'red'
            dlg = tk.Toplevel(self)
            dlg.title('Prévia da área de efeito')
            dlg.transient(self)
            dlg.grab_set()
            dlg.resizable(False, False)
            dlg.configure(bg=PALETTE['bg'])
            frm = tk.Frame(dlg, bg=PALETTE['bg'], padx=16, pady=14)
            frm.pack(fill='both', expand=True)
            tk.Label(frm, text='Selecione a cor da prévia:', bg=PALETTE['bg'], fg=PALETTE['text'], font=('Segoe UI', 10)).pack(anchor='w', pady=(0, 8))
            var = tk.StringVar(value=labels[current])
            combo = ttk.Combobox(frm, textvariable=var, values=[labels[k] for k in keys], state='readonly', width=26)
            combo.current(keys.index(current))
            combo.pack(fill='x', pady=(0, 12))
            result = {'value': None}
            def _ok():
                idx = combo.current()
                result['value'] = keys[idx] if 0 <= idx < len(keys) else current
                dlg.destroy()
            def _cancel():
                dlg.destroy()
            btns = tk.Frame(frm, bg=PALETTE['bg'])
            btns.pack(fill='x')
            RoundedButton(btns, 'Cancelar', command=_cancel, variant='outlined', bg_parent=PALETTE['bg'], radius=14, height=30, padx=12).pack(side='right')
            RoundedButton(btns, 'OK', command=_ok, variant='filled', bg_parent=PALETTE['bg'], radius=14, height=30, padx=12).pack(side='right', padx=(0, 8))
            dlg.update_idletasks()
            try:
                x = self.winfo_rootx() + (self.winfo_width() // 2) - (dlg.winfo_width() // 2)
                y = self.winfo_rooty() + (self.winfo_height() // 2) - (dlg.winfo_height() // 2)
                dlg.geometry(f'+{max(0,x)}+{max(0,y)}')
            except Exception:
                pass
            dlg.protocol('WM_DELETE_WINDOW', _cancel)
            self.wait_window(dlg)
            if result['value'] is None:
                self.log_line('skill-aoe-cells: alteração cancelada (mantendo configuração atual, se houver).')
                return
            key = str(result['value']).strip()
            if key not in labels:
                messagebox.showerror('Prévia da área de efeito', 'Cor inválida.')
                return
            opts['color'] = key
            self.mod_options['skill-aoe-cells'] = opts
            self.log_line(f"skill-aoe-cells: cor definida para '{labels[key]}'")
        self._apply_skill_aoe_cells_config()
        if prompt:
            self.save_profile_selection()

    def _apply_skill_aoe_cells_config(self):
        mod_dir = self._mods_root() / 'skill-aoe-cells'
        src = mod_dir / 'src' / 'WorldModelView.cpp'
        if not src.exists():
            return
        opts = self.mod_options.get('skill-aoe-cells') if isinstance(self.mod_options, dict) else None
        if not isinstance(opts, dict):
            return
        key = opts.get('color')
        if not key:
            return
        values = {
            'red': '0xC0FF0000',
            'green': '0xC000FF00',
            'blue': '0xC00060FF',
            'yellow': '0xC0FFFF00',
            'cyan': '0xC000FFFF',
            'magenta': '0xC0FF00FF',
            'white': '0xC0FFFFFF',
            'orange': '0xC0FF8000',
        }
        key = str(key).strip()
        if key not in values:
            self.log_line(f"skill-aoe-cells: cor inválida '{key}'.")
            return
        try:
            text2 = src.read_text(encoding='utf-8-sig')
            new_text, n = re.subn(
                r'(static\s+const\s+std::uint32_t\s+kAoeCellColor\s*=\s*)0x[0-9A-Fa-f]{8}\s*;',
                lambda m: m.group(1) + values[key] + ';',
                text2,
                count=1,
            )
            if n == 0:
                self.log_line('skill-aoe-cells: constante kAoeCellColor não encontrada em src/WorldModelView.cpp.')
                return
            src.write_text(new_text, encoding='utf-8-sig', newline='')
            self.log_line(f"skill-aoe-cells: WorldModelView.cpp atualizado com cor '{key}'")
        except Exception as e:
            self.log_line(f'skill-aoe-cells: falha ao aplicar cor: {e}')

    def validate(self):
        try:
            plan = self._resolve_current(include_core=not self.no_postprocess_var.get())
            msg = f"Validação OK. Mods: {plan['enabled'] or 'nenhum'}. Patches binários efetivos: {len(plan['binary_patches'])}."
            self.log_line(msg)
            if plan.get("replace_units"):
                self.log_line(f"  replace_units: {', '.join(plan['replace_units'].keys())}")
            if plan.get("add_units") or plan.get("exe_only_units"):
                self.log_line(f"  unidades extras: {len(plan.get('add_units', [])) + len(plan.get('exe_only_units', []))}")
            self.set_status("Compatibilidade OK")
            messagebox.showinfo("Validação", "Nenhum conflito de mods/unidades/preludes detectado no plano atual.\n\n" + msg)
        except Exception as e:
            self.set_status("Conflito detectado")
            messagebox.showerror("Validação", str(e))
            self.log_line(f"Validação falhou: {e}")

    def open_output_dir(self):
        path = Path(self.out_var.get().strip()) if self.out_var.get().strip() else (ROOT / "build" / "exe")
        path.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform == "win32":
                os.startfile(str(path))
            elif sys.platform == "darwin":
                subprocess.run(["open", str(path)], check=False)
            else:
                subprocess.run(["xdg-open", str(path)], check=False)
        except Exception as e:
            messagebox.showerror("Pasta do exe", str(e))

    def run_build(self, ide=False):
        try:
            plan = self._resolve_current(include_core=not self.no_postprocess_var.get())
            self.log_line(f"Plano OK: {len(plan['binary_patches'])} patches binários, {len(plan['enabled'])} mods.")
        except Exception as e:
            messagebox.showerror("Mods", str(e))
            return
        self.save_profile_selection()
        profile = self.profile_var.get()
        if ide:
            cmd = [sys.executable, str(ROOT / "scripts" / "exe" / "gen_ide.py"), "--profile", profile, "--mods-dir", self.mods_dir_var.get()]
        else:
            cmd = [sys.executable, str(ROOT / "scripts" / "exe" / "build_exe.py"), "--out", self.out_var.get(), "--profile", profile, "--mods-dir", self.mods_dir_var.get()]
            if self.local_only_var.get():
                cmd.append("--local-only")
            if self.no_postprocess_var.get():
                cmd.append("--no-postprocess")
        tc = self.toolchain_var.get().strip()
        if tc:
            cmd += ["--toolchain", tc]
        self.set_status("Executando...")
        self._run_process(cmd)

    def _run_process(self, cmd):
        if self.proc and self.proc.poll() is None:
            messagebox.showinfo("Processo", "Já existe um processo em execução.")
            return
        self.log_line("$ " + " ".join(cmd))
        env = os.environ.copy()
        vendor = str(ROOT / "tools" / "vendor" / "python")
        env["PYTHONPATH"] = vendor + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        if self.local_only_var.get():
            env["RODECOMP_OFFLINE"] = "1"
        try:
            self.proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, env=env)
        except Exception as e:
            self.log_line(f"Falha ao iniciar processo: {e}")
            self.set_status("Erro")
            return
        threading.Thread(target=self._reader_thread, daemon=True).start()

    def _reader_thread(self):
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            self.queue.put(("line", line.rstrip("\n")))
        code = self.proc.wait()
        self.queue.put(("done", code))

    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "line":
                    self.log_line(payload)
                elif kind == "done":
                    self.log_line(f"[processo finalizado: {payload}]")
                    self.set_status("Concluído" if payload == 0 else f"Finalizado com erro ({payload})")
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    def stop_process(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.set_status("Interrompendo...")
            self.log_line("Sinal de término enviado.")


def main():
    app = ManagerApp()
    app.mainloop()


if __name__ == "__main__":
    main()
