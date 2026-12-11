import sys
import queue
import threading
import datetime
import tkinter as tk
from tkinter import ttk, filedialog, scrolledtext

# ------------------------------------------------------------
# Redirect stdout/stderr BEFORE the engine prints anything.
# (A windowed exe has no console, so sys.stdout may be None.)
# ------------------------------------------------------------

log_queue = queue.Queue()


class QueueWriter:
    def __init__(self):
        self._buffer = ""

    def write(self, text):
        if not text:
            return 0
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            log_queue.put(line)
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False


sys.stdout = QueueWriter()
sys.stderr = QueueWriter()

import power_point_voice_controller as engine  # noqa: E402
from _version import __version__  # noqa: E402


COLOR_GREY = "#9a9a9a"
COLOR_RED = "#e03b3b"
COLOR_GREEN = "#2fb344"

DEFAULT_LABEL = "Windows default recording device"

COMMAND_HELP = (
    ("Next slide (please)", "Advances one slide"),
    ("Previous slide (please)", "Goes back one slide"),
    ("Go to the beginning", "Jumps to the first slide"),
    ("End / Stop presentation", "Exits the slideshow"),
)


class App:
    def __init__(self, root):
        self.root = root
        root.title(f"{engine.APP_NAME}  v{__version__}")
        root.geometry("820x560")
        root.minsize(640, 420)

        self.model = None
        self.worker = None
        self.devices = []
        self.selected_device = None
        self.selected_lock = threading.Lock()
        self.last_command = "-"

        self.listener = engine.start_hotkey_listener()
        engine.device_chooser = self.choose_device_for_engine

        self.build_ui()
        self.refresh_devices()
        self.poll()

        root.protocol("WM_DELETE_WINDOW", self.on_close)

    # --------------------------------------------------------
    # UI
    # --------------------------------------------------------

    def build_ui(self):
        notebook = ttk.Notebook(self.root)
        notebook.pack(fill="both", expand=True, padx=8, pady=8)

        control = ttk.Frame(notebook, padding=12)
        live = ttk.Frame(notebook, padding=8)
        notebook.add(control, text="Control")
        notebook.add(live, text="Live Capture")

        # ---- Control tab ----
        device_box = ttk.LabelFrame(
            control, text="Recording device", padding=10
        )
        device_box.pack(fill="x")

        self.device_var = tk.StringVar()
        self.device_combo = ttk.Combobox(
            device_box, textvariable=self.device_var, state="readonly"
        )
        self.device_combo.pack(side="left", fill="x", expand=True)
        self.device_combo.bind(
            "<<ComboboxSelected>>", self.on_device_changed
        )

        ttk.Button(
            device_box, text="Refresh", command=self.refresh_devices
        ).pack(side="left", padx=(8, 0))

        buttons = ttk.Frame(control)
        buttons.pack(fill="x", pady=12)

        self.start_button = ttk.Button(
            buttons, text="Start", command=self.toggle_running
        )
        self.start_button.pack(side="left")

        self.pause_button = ttk.Button(
            buttons,
            text="Pause voice (F8)",
            command=self.toggle_recognition,
            state="disabled",
        )
        self.pause_button.pack(side="left", padx=8)

        status_box = ttk.LabelFrame(control, text="Status", padding=10)
        status_box.pack(fill="x")

        self.indicator = tk.Canvas(
            status_box, width=22, height=22, highlightthickness=0
        )
        self.indicator.grid(row=0, column=2, rowspan=3, padx=(30, 0))
        self.indicator_dot = self.indicator.create_oval(
            3, 3, 19, 19, fill=COLOR_GREY, outline="#555555"
        )
        self.indicator_text = tk.StringVar(value="No device")
        ttk.Label(status_box, textvariable=self.indicator_text).grid(
            row=0, column=3, rowspan=3, padx=(8, 0)
        )

        self.status_var = tk.StringVar(value="Stopped")
        self.heard_var = tk.StringVar(value="-")
        self.command_var = tk.StringVar(value="-")

        for row, (label, var) in enumerate((
            ("State:", self.status_var),
            ("Last heard:", self.heard_var),
            ("Last command:", self.command_var),
        )):
            ttk.Label(status_box, text=label).grid(
                row=row, column=0, sticky="w", padx=(0, 10), pady=2
            )
            ttk.Label(status_box, textvariable=var).grid(
                row=row, column=1, sticky="w", pady=2
            )

        help_box = ttk.LabelFrame(
            control, text="Voice commands", padding=10
        )
        help_box.pack(fill="x", pady=12)

        for row, (phrase, meaning) in enumerate(COMMAND_HELP):
            ttk.Label(help_box, text=f'"{phrase}"').grid(
                row=row, column=0, sticky="w", padx=(0, 20), pady=1
            )
            ttk.Label(help_box, text=meaning).grid(
                row=row, column=1, sticky="w", pady=1
            )

        ttk.Label(
            control,
            text=(
                "Commands only run while a PowerPoint window is in the "
                "foreground.  Hotkey: F8 pauses/resumes voice commands."
            ),
            wraplength=720,
        ).pack(anchor="w")

        # ---- Live capture tab ----
        self.log = scrolledtext.ScrolledText(
            live,
            state="disabled",
            wrap="word",
            font=("Consolas", 10),
            background="#1e1e1e",
            foreground="#d4d4d4",
        )
        self.log.pack(fill="both", expand=True)
        self.log.tag_config("recognized", foreground="#9cdcfe")
        self.log.tag_config(
            "command", foreground="#6ad66a", font=("Consolas", 10, "bold")
        )
        self.log.tag_config("error", foreground="#f48771")
        self.log.tag_config("info", foreground="#d4d4d4")

        bar = ttk.Frame(live)
        bar.pack(fill="x", pady=(6, 0))

        self.autoscroll = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            bar, text="Auto-scroll", variable=self.autoscroll
        ).pack(side="left")
        ttk.Button(bar, text="Save log...", command=self.save_log).pack(
            side="right"
        )
        ttk.Button(bar, text="Clear", command=self.clear_log).pack(
            side="right", padx=6
        )

    # --------------------------------------------------------
    # Devices
    # --------------------------------------------------------

    def refresh_devices(self):
        try:
            self.devices = engine.get_all_input_devices()
        except Exception as exc:
            print(f"[ERROR] Could not list devices: {exc}")
            self.devices = []

        default = None
        try:
            default = engine.get_default_input_device()
        except Exception:
            pass

        labels = [DEFAULT_LABEL]

        for device in self.devices:
            marker = (
                " [default]"
                if engine.same_device(device, default)
                else ""
            )
            kind = (
                " (Bluetooth)"
                if engine.is_bluetooth_device(device["name"])
                else ""
            )
            labels.append(
                f"{device['name']}{kind} - {device['hostapi']}{marker}"
            )

        self.device_combo["values"] = labels

        if self.device_combo.current() < 0 or self.device_combo.current() >= len(labels):
            self.device_combo.current(0)

        self.update_selected_from_combo()

    def update_selected_from_combo(self):
        index = self.device_combo.current()

        with self.selected_lock:
            if index <= 0 or index - 1 >= len(self.devices):
                self.selected_device = None  # Windows default
            else:
                self.selected_device = self.devices[index - 1]

    def on_device_changed(self, _event=None):
        self.update_selected_from_combo()

        if self.is_running():
            print("[DEVICE] Switching recording device...")
            engine.device_selection_requested.set()

    def choose_device_for_engine(self):
        """
        Called from the worker thread whenever the engine needs a
        device. Blocks until the chosen device is available (or the
        user stops), so the indicator stays grey meanwhile.
        """

        announced = False

        while not engine.stop_event.is_set():
            with self.selected_lock:
                selected = self.selected_device

            if selected is not None:
                device = engine.refresh_device(selected)
            else:
                device = engine.get_default_input_device()

            if device is not None:
                return device

            engine.set_audio_state(engine.AUDIO_NONE)

            if not announced:
                print("[DEVICE] No recording device available. Waiting...")
                announced = True

            engine.stop_event.wait(1.0)

        return None

    # --------------------------------------------------------
    # Run / stop
    # --------------------------------------------------------

    def is_running(self):
        return self.worker is not None and self.worker.is_alive()

    def toggle_running(self):
        if self.is_running():
            self.stop()
        else:
            self.start()

    def start(self):
        engine.stop_event.clear()
        engine.device_selection_requested.clear()
        engine.set_audio_state(engine.AUDIO_NONE)
        self.status_var.set("Starting...")
        self.start_button.config(text="Stop")
        self.pause_button.config(state="normal")

        self.worker = threading.Thread(target=self.run_worker, daemon=True)
        self.worker.start()

    def stop(self):
        self.status_var.set("Stopping...")
        engine.stop_event.set()

    def run_worker(self):
        # WASAPI callback streams only open from a thread that has
        # initialised COM (the main thread already has).
        com_ready = False

        try:
            import pythoncom
            pythoncom.CoInitialize()
            com_ready = True
        except Exception as exc:
            print(f"[WARNING] COM initialisation failed: {exc}")

        try:
            if self.model is None:
                print("[INFO] Loading speech recognition model...")
                self.model = engine.load_model()

            device = self.choose_device_for_engine()

            if device is not None:
                engine.run_audio_recognition(self.model, device)

        except Exception as exc:
            print(f"[ERROR] {exc}")

        if com_ready:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass

        print("[INFO] Capture stopped.")

    def toggle_recognition(self):
        if engine.recognition_enabled.is_set():
            engine.recognition_enabled.clear()
            print("[VOICE] Recognition DISABLED")
        else:
            engine.recognition_enabled.set()
            print("[VOICE] Recognition ENABLED")

    # --------------------------------------------------------
    # Log handling
    # --------------------------------------------------------

    def append_log(self, line):
        stamp = datetime.datetime.now().strftime("%H:%M:%S")

        if line.startswith("[RECOGNIZED]"):
            tag = "recognized"
            self.heard_var.set(line[len("[RECOGNIZED]"):].strip())
        elif line.startswith("[COMMAND]"):
            tag = "command"
            self.command_var.set(
                f"{line[len('[COMMAND]'):].strip()}  ({stamp})"
            )
        elif "ERROR" in line:
            tag = "error"
        else:
            tag = "info"

        self.log.config(state="normal")
        self.log.insert("end", f"{stamp}  {line}\n", tag)

        # Keep the widget from growing without bound.
        if int(self.log.index("end-1c").split(".")[0]) > 5000:
            self.log.delete("1.0", "1000.0")

        self.log.config(state="disabled")

        if self.autoscroll.get():
            self.log.see("end")

    def clear_log(self):
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")

    def save_log(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Text files", "*.txt")],
            initialfile="voice_controller_log.txt",
        )

        if path:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(self.log.get("1.0", "end"))

    def poll(self):
        for _ in range(200):
            try:
                self.append_log(log_queue.get_nowait())
            except queue.Empty:
                break

        running = self.is_running()

        self.update_indicator(running)

        if running:
            if engine.recognition_enabled.is_set():
                self.status_var.set("Listening")
                self.pause_button.config(text="Pause voice (F8)")
            else:
                self.status_var.set("Paused (F8 to resume)")
                self.pause_button.config(text="Resume voice (F8)")
        else:
            self.status_var.set("Stopped")
            self.start_button.config(text="Start")
            self.pause_button.config(state="disabled")

        self.root.after(100, self.poll)

    def update_indicator(self, running):
        state = engine.audio_state if running else engine.AUDIO_NONE

        if state == engine.AUDIO_READY:
            color, text = COLOR_GREEN, "Device ready"
        elif state == engine.AUDIO_NOT_READY:
            color, text = COLOR_RED, "Device not ready"
        else:
            color, text = COLOR_GREY, "No device available"

        self.indicator.itemconfig(self.indicator_dot, fill=color)
        self.indicator_text.set(text)

    def on_close(self):
        engine.stop_event.set()

        try:
            self.listener.stop()
        except Exception:
            pass

        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
