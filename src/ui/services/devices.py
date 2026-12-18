"""Recording devices: the picker entries, the chosen microphone, rescans."""
import threading
import time

import app_log
import gui_logic
import power_point_voice_controller as engine

log = app_log.get(__name__)

DEFAULT_DEVICE_LABEL = "Windows default recording device"


class Devices:
    """``entries`` fill the picker (``index`` is the chosen one, 0 = the
    Windows default); the recognition worker reads the chosen device
    through choose_for_engine(). Emits "devices" after every change."""

    def __init__(self, app):
        self.app = app
        self.entries = []
        self.index = 0
        settings = app.settings
        self._selected = gui_logic.remembered_device(
            settings.last_device_name, settings.last_device_hostapi)
        self._lock = threading.Lock()       # _selected is read by the worker
        self.last_scan = time.monotonic()
        self.rescan_running = False

    @property
    def selected_device(self):
        """The chosen device dict, or None for the Windows default."""
        with self._lock:
            return self._selected

    @property
    def selected_entry(self):
        if 0 <= self.index < len(self.entries):
            return self.entries[self.index]
        return None

    def selected_is_absent(self):
        entry = self.selected_entry
        return entry is not None and not entry.connected

    @staticmethod
    def is_bluetooth(entry):
        """True when a DeviceEntry is a Bluetooth microphone."""
        device = getattr(entry, "device", None)
        if not device:
            return False
        try:
            return bool(engine.is_bluetooth_device(device["name"]))
        except Exception:
            log.debug("is_bluetooth failed for %r", device, exc_info=True)
            return False

    def refresh(self, rescan=True):
        """Re-scan the recording devices and emit "devices".

        RESCAN makes PortAudio re-read the device list first (about 80 ms,
        skipped while listening), so a microphone connected since the app
        started shows up."""
        if rescan:
            engine.rescan_devices()
        try:
            devices = engine.get_all_input_devices()
        except Exception as exc:
            log.warning("Could not list devices", exc_info=True)
            print(f"[ERROR] Could not list devices: {exc}")
            devices = []
        default = None
        try:
            default = engine.get_default_input_device()
        except Exception:
            log.debug("No default input device", exc_info=True)

        self.entries, self.index = gui_logic.build_device_entries(
            devices, default, self.selected_device, DEFAULT_DEVICE_LABEL,
            engine.is_bluetooth_device,
        )
        self._set_selected(self.index, save=False)
        self.last_scan = time.monotonic()
        self.app.emit("devices", self.entries)

    def rescan_in_background(self):
        """Re-read the device list off the Tk thread, then refresh."""
        self.rescan_running = True

        def work():
            try:
                engine.rescan_devices()
            finally:
                self.app.post(finish)

        def finish():
            self.rescan_running = False
            if not self.app.quitting:
                self.refresh(rescan=False)

        threading.Thread(target=work, name="device-rescan",
                         daemon=True).start()

    def select(self, index):
        """Use entries[INDEX] (0 = Windows default), save it and switch the
        running recogniser to it."""
        self._set_selected(index, save=True)
        if self.app.is_running():
            print("[DEVICE] Switching recording device...")
            engine.device_selection_requested.set()
        self.app.emit("devices", self.entries)

    def _set_selected(self, index, save):
        if index < 0 or index >= len(self.entries):
            index = 0
        self.index = index
        device = self.entries[index].device if self.entries else None
        with self._lock:
            self._selected = device          # None = Windows default
        if save:
            settings = self.app.settings
            settings.last_device_name = device["name"] if device else ""
            settings.last_device_hostapi = device["hostapi"] if device else ""
            self.app.save_settings()

    def follow_settings(self):
        """After the settings were reloaded (profile import): use the device
        they name. Returns True when that changed the choice."""
        settings = self.app.settings
        device = gui_logic.remembered_device(
            settings.last_device_name, settings.last_device_hostapi)
        with self._lock:
            changed = (
                (device is None) != (self._selected is None)
                or (device is not None and gui_logic.device_key(device)
                    != gui_logic.device_key(self._selected))
            )
            self._selected = device
        if changed:
            self.refresh()
            if self.app.is_running():
                engine.device_selection_requested.set()
        return changed

    def choose_for_engine(self):
        """engine.device_chooser: runs on the worker thread whenever the
        engine needs a device. Blocks until the chosen device is available
        (or the user stops); never falls back to another device."""
        announced = False
        while not engine.stop_event.is_set():
            engine.rescan_devices()     # see a microphone connected meanwhile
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
