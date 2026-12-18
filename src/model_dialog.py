"""First-run dialog that downloads the speech model.

The dialog is modal for the user (it grabs input) but never blocks the Tk
event loop: the download runs on a worker thread and reports back through
``post`` (the GUI's thread-safe "run this on the Tk thread" queue). The worker
never touches Tk.
"""
import threading
import tkinter as tk
from tkinter import ttk

import app_log
import gui_logic
import languages
import model_manager
import theme
from ui import theme as ui_theme

log = app_log.get(__name__)

INTRO, DOWNLOADING, CANCELLING, ERROR = "intro", "downloading", "cancelling", "error"


class ModelDownloadDialog:
    def __init__(self, parent, post, on_installed, on_closed,
                 dark=False):
        """on_installed(path) runs after a successful install (dialog closed);
        on_closed() runs when the user closes it without a model."""
        self.parent = parent
        self.post = post
        self.on_installed = on_installed
        self.on_closed = on_closed
        self.closed = False
        self.state = INTRO
        self.cancel_event = None
        self.worker = None
        self.attempt = 0
        # The model of the language active when the dialog opened.
        self.language = languages.current()
        self.spec = self.language.model

        top = tk.Toplevel(parent)
        self.top = top
        top.title("Speech model required")
        top.resizable(False, False)
        top.configure(background=ui_theme.palette()["base"],
                      padx=ui_theme.px(parent, 18), pady=ui_theme.px(parent, 16))
        try:
            if parent.winfo_viewable():
                top.transient(parent)
        except tk.TclError:
            pass
        top.protocol("WM_DELETE_WINDOW", self.on_window_close)

        ttk.Label(
            top, text="Download the speech model",
            font=("Segoe UI", 12, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            top,
            text=gui_logic.model_intro_text(
                self.spec.name, self.spec.size, language=self.language.name
            ),
            wraplength=460, justify="left",
        ).pack(anchor="w", pady=(6, 10))

        # Rows are shown/hidden with grid_remove, which keeps their order.
        body = ttk.Frame(top)
        body.pack(fill="x")
        body.columnconfigure(0, weight=1)

        self.message_var = tk.StringVar()
        self.message_label = ttk.Label(
            body, textvariable=self.message_var, wraplength=460,
            justify="left",
        )
        self.message_label.grid(row=0, column=0, sticky="w")

        self.progress = ttk.Progressbar(
            body, orient="horizontal", mode="determinate", maximum=1000,
            length=460,
        )
        self.progress.grid(row=1, column=0, sticky="ew", pady=(4, 2))
        self.progress_var = tk.StringVar()
        self.progress_label = ttk.Label(body, textvariable=self.progress_var)
        self.progress_label.grid(row=2, column=0, sticky="w")

        self.manual = ttk.Frame(body)
        self.manual.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        ttk.Label(
            self.manual,
            text=gui_logic.manual_install_text(self.spec.url),
            wraplength=460, justify="left", style="Muted.TLabel",
        ).pack(anchor="w")
        self.folder_var = tk.StringVar(value=self._model_folder())
        folder = ttk.Entry(self.manual, textvariable=self.folder_var,
                           state="readonly", width=70)
        folder.pack(fill="x", pady=(4, 0))

        buttons = ttk.Frame(top)
        buttons.pack(fill="x", pady=(14, 0))
        self.cancel_button = ttk.Button(
            buttons, text="Cancel", command=self.on_cancel
        )
        self.cancel_button.pack(side="right")
        self.download_button = ttk.Button(
            buttons, text="Download", command=self.start_download
        )
        self.download_button.pack(side="right", padx=(0, 8))

        self._show_state(INTRO)
        top.update_idletasks()
        self._center()
        theme.set_dark_title_bar(theme.toplevel_hwnd(top), dark)
        try:
            top.grab_set()
        except tk.TclError:
            pass
        top.lift()
        top.focus_force()
        self.download_button.focus_set()

    # ---------- helpers ----------

    def _model_folder(self):
        try:
            return str(model_manager.user_model_dir(self.spec))
        except OSError:
            return self.spec.name

    def _center(self):
        top, parent = self.top, self.parent
        try:
            if parent.winfo_viewable():
                x = parent.winfo_rootx() + (parent.winfo_width()
                                            - top.winfo_reqwidth()) // 2
                y = parent.winfo_rooty() + (parent.winfo_height()
                                            - top.winfo_reqheight()) // 3
            else:
                x = (top.winfo_screenwidth() - top.winfo_reqwidth()) // 2
                y = (top.winfo_screenheight() - top.winfo_reqheight()) // 3
            top.geometry(f"+{max(0, x)}+{max(0, y)}")
        except tk.TclError:
            pass

    def _show_state(self, state, message="", error=False):
        self.state = state
        self.message_var.set(message)
        self.message_label.config(style="Error.TLabel" if error else "TLabel")
        busy = state in (DOWNLOADING, CANCELLING)
        rows = (
            (self.message_label, bool(message)),
            (self.progress, busy),
            (self.progress_label, busy),
            (self.manual, state == ERROR),
        )
        for widget, visible in rows:
            if visible:
                widget.grid()
            else:
                widget.grid_remove()

        if state == INTRO:
            self.download_button.config(text="Download", state="normal")
            self.cancel_button.config(text="Cancel", state="normal")
        elif state == ERROR:
            self.download_button.config(text="Retry", state="normal")
            self.cancel_button.config(text="Close", state="normal")
        elif state == DOWNLOADING:
            self.download_button.config(state="disabled")
            self.cancel_button.config(text="Cancel", state="normal")
        else:  # CANCELLING
            self.download_button.config(state="disabled")
            self.cancel_button.config(state="disabled")

    # ---------- user actions ----------

    def start_download(self):
        if self.closed or self.state in (DOWNLOADING, CANCELLING):
            return
        self.attempt += 1
        self.cancel_event = threading.Event()
        self.progress.config(value=0)
        self.progress_var.set("Connecting to alphacephei.com...")
        self._show_state(DOWNLOADING, "Downloading the speech model...")
        self.worker = threading.Thread(
            target=self._work, args=(self.attempt, self.cancel_event),
            name="ModelDownload", daemon=True,
        )
        self.worker.start()

    def on_cancel(self):
        if self.state == DOWNLOADING:
            self.cancel_event.set()
            self.progress_var.set("Cancelling...")
            self._show_state(CANCELLING, "Cancelling the download...")
        elif self.state == INTRO or self.state == ERROR:
            self.close()

    def on_window_close(self):
        self.close()

    def close(self, notify=True):
        """Close the dialog (cancels a running download)."""
        if self.closed:
            return
        self.closed = True
        if self.cancel_event is not None:
            self.cancel_event.set()
        try:
            self.top.grab_release()
        except tk.TclError:
            pass
        try:
            self.top.destroy()
        except tk.TclError:
            pass
        if notify and self.on_closed is not None:
            self.on_closed()

    # ---------- worker thread (no Tk here) ----------

    def _work(self, attempt, cancel_event):
        throttle = gui_logic.ProgressThrottle()

        def progress(done, total):
            if throttle.ready(done, total):
                self.post(self._on_progress, attempt, done, total)

        try:
            path = model_manager.download_model(
                progress=progress, cancel_event=cancel_event, model=self.spec
            )
        except model_manager.ModelDownloadCancelled:
            self.post(self._on_cancelled, attempt)
        except model_manager.ModelDownloadError as exc:
            self.post(self._on_failed, attempt, str(exc))
        except Exception as exc:  # never leave the dialog hanging
            log.debug("ModelDownloadDialog._work failed", exc_info=True)
            self.post(self._on_failed, attempt,
                      f"The download failed unexpectedly: {exc}")
        else:
            self.post(self._on_done, attempt, path)

    # ---------- results (Tk thread) ----------

    def _current(self, attempt):
        return not self.closed and attempt == self.attempt

    def _on_progress(self, attempt, done, total):
        if not self._current(attempt) or self.state != DOWNLOADING:
            return
        self.progress.config(
            value=int(gui_logic.download_fraction(done, total) * 1000)
        )
        self.progress_var.set(gui_logic.download_progress_text(done, total))

    def _on_cancelled(self, attempt):
        if self._current(attempt):
            self._show_state(INTRO, "The download was cancelled.")

    def _on_failed(self, attempt, message):
        if self._current(attempt):
            self._show_state(ERROR, message, error=True)

    def _on_done(self, attempt, path):
        if self.closed:
            return
        if not model_manager.is_installed():
            self._show_state(
                ERROR, "The model was downloaded but could not be found "
                "afterwards. Try again.", error=True,
            )
            return
        self.close(notify=False)
        if self.on_installed is not None:
            self.on_installed(path)
