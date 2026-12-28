import importlib.util
import os
import queue
import sys
import tkinter as tk
from tkinter import messagebox, ttk

import ctypes, platform  # used by rnnoise.py; listed so PyInstaller bundles them
import numpy as np
import sounddevice as sd


MEETING_APPS = ("zoom", "chrome", "msedge", "firefox", "brave")
MIC_KEY = (r"SOFTWARE\Microsoft\Windows\CurrentVersion"
           r"\CapabilityAccessManager\ConsentStore\microphone")
SETTINGS = os.path.join(os.path.expanduser("~"), ".voiceclean_mic")


def meeting_using_mic(path=MIC_KEY):
    # Windows records which apps are using the mic; stop time 0 means "in use now"
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                name = winreg.EnumKey(key, i)
                sub = path + "\\" + name
                if name == "NonPackaged":
                    if meeting_using_mic(sub):
                        return True
                    continue
                if not any(a in name.split("#")[-1].lower() for a in MEETING_APPS):
                    continue
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub) as app:
                        if winreg.QueryValueEx(app, "LastUsedTimeStop")[0] == 0:
                            return True
                except OSError:
                    pass
    except OSError:
        pass
    return False


def load_rnnoise():
    # Load only the low-level wrapper, skipping the package's heavy extras
    folder = os.path.dirname(importlib.util.find_spec("pyrnnoise").origin)
    spec = importlib.util.spec_from_file_location("rn", os.path.join(folder, "rnnoise.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rn = load_rnnoise()
RATE, FRAME = 48000, rn.FRAME_SIZE  # 10 ms blocks


class App:
    def __init__(self, root):
        self.root = root
        self.streams = []
        self.state = None
        self.buffer = queue.Queue(maxsize=10)
        self.clean = tk.BooleanVar(value=True)
        self.denoise = True

        root.title("VoiceClean")
        root.resizable(False, False)
        box = ttk.Frame(root, padding=16)
        box.grid()

        api = sd.query_hostapis(sd.default.hostapi)
        devices = [(i, sd.query_devices(i)) for i in api["devices"]]
        self.inputs = {d["name"]: i for i, d in devices if d["max_input_channels"] > 0}
        self.outputs = {d["name"]: i for i, d in devices if d["max_output_channels"] > 0}

        ttk.Label(box, text="Your microphone").grid(sticky="w")
        self.mic = ttk.Combobox(box, values=list(self.inputs), width=45, state="readonly")
        self.mic.grid(pady=(0, 8))
        ttk.Label(box, text="Send clean audio to").grid(sticky="w")
        self.out = ttk.Combobox(box, values=list(self.outputs), width=45, state="readonly")
        self.out.grid(pady=(0, 8))

        default_in = api["default_input_device"]
        for name, i in self.inputs.items():
            if i == default_in:
                self.mic.set(name)
        try:
            with open(SETTINGS, encoding="utf-8") as f:
                saved = f.read()
            if saved in self.inputs:
                self.mic.set(saved)
        except OSError:
            pass
        cable = [n for n in self.outputs if "CABLE Input" in n or "BlackHole" in n]
        if cable:
            self.out.set(cable[0])

        ttk.Checkbutton(box, text="Noise removal on", variable=self.clean,
                        command=self.toggle).grid(sticky="w")
        self.button = ttk.Button(box, text="Start", command=self.start_stop)
        self.button.grid(sticky="ew", pady=8)
        hint = "Ready" if cable else "Virtual cable not found. Install VB-CABLE, then restart."
        self.status = ttk.Label(box, text=hint)
        self.status.grid(sticky="w")
        self.auto = False       # True when a meeting started the noise removal
        self.in_meeting = False
        root.protocol("WM_DELETE_WINDOW", root.iconify)  # keep watching
        ttk.Button(box, text="Quit", command=self.close).grid(sticky="e")
        self.watch()

    def watch(self):
        now = meeting_using_mic()
        if now and not self.in_meeting and not self.streams:
            self.start_stop(quiet=True)
            self.auto = bool(self.streams)
            if not self.auto:
                now = False  # try again on the next check
        elif not now and self.auto:
            self.stop()
        self.in_meeting = now
        self.root.after(2000, self.watch)

    def toggle(self):
        self.denoise = self.clean.get()

    def capture(self, data, frames, time, status):
        samples = data[:, 0].copy()
        if self.denoise:
            samples, _ = rn.process_mono_frame(self.state, samples)
        if self.buffer.full():  # drop old audio so delay does not build up
            try:
                self.buffer.get_nowait()
            except queue.Empty:
                pass
        self.buffer.put_nowait(samples)

    def play(self, data, frames, time, status):
        try:
            data[:, 0] = self.buffer.get_nowait()
        except queue.Empty:
            data.fill(0)

    def start_stop(self, quiet=False):
        if self.streams:
            self.stop()
            return
        self.auto = False
        if self.mic.get() not in self.inputs or self.out.get() not in self.outputs:
            self.status.config(text="Choose both devices first.")
            return
        try:
            self.state = rn.create()
            common = dict(samplerate=RATE, blocksize=FRAME, channels=1, dtype="int16")
            self.streams.append(sd.InputStream(device=self.inputs[self.mic.get()],
                                               callback=self.capture, **common))
            self.streams.append(sd.OutputStream(device=self.outputs[self.out.get()],
                                                callback=self.play, **common))
            for s in self.streams:
                s.start()
        except Exception as e:
            self.stop()
            self.status.config(text="Could not start audio")
            if not quiet:
                messagebox.showerror("VoiceClean", f"Could not start audio:\n{e}")
            return
        try:
            with open(SETTINGS, "w", encoding="utf-8") as f:
                f.write(self.mic.get())
        except OSError:
            pass
        self.button.config(text="Stop")
        self.status.config(text="Running")

    def stop(self):
        for s in self.streams:
            s.close()
        self.streams = []
        self.auto = False
        if self.state:
            rn.destroy(self.state)
            self.state = None
        self.buffer = queue.Queue(maxsize=10)
        self.button.config(text="Start")
        self.status.config(text="Stopped")

    def close(self):
        self.stop()
        self.root.destroy()


if __name__ == "__main__":
    if "--selftest" in sys.argv:  # used by the build to check the bundle
        state = rn.create()
        rn.process_mono_frame(state, np.zeros(FRAME, dtype=np.int16))
        rn.destroy(state)
        sys.exit(0)
    window = tk.Tk()
    App(window)
    if "--background" in sys.argv:
        window.iconify()
    window.mainloop()
