import array
import ctypes
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import wave
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from xml.sax.saxutils import escape


class WindowsWavePlayer:
    def __init__(self, normal_path, corrupt_path, temp_dir):
        self.normal_path = normal_path
        self.corrupt_path = corrupt_path
        self.freeze_path = os.path.join(temp_dir, "freeze.wav")
        self.alias = f"retrotts{id(self):x}"
        self.mode = "normal"
        self.resume_mode = "normal"
        self.saved_position = 0
        self.opened = False
        self.lock = threading.RLock()
        self.finished = threading.Event()
        self.error = None

        self.winmm = ctypes.WinDLL("winmm")
        self.mci_send = self.winmm.mciSendStringW
        self.mci_send.argtypes = [
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_uint,
            ctypes.c_void_p,
        ]
        self.mci_send.restype = ctypes.c_uint
        self.mci_error = self.winmm.mciGetErrorStringW
        self.mci_error.argtypes = [
            ctypes.c_uint,
            ctypes.c_wchar_p,
            ctypes.c_uint,
        ]
        self.mci_error.restype = ctypes.c_bool

        with wave.open(normal_path, "rb") as audio:
            self.duration_ms = round(audio.getnframes() * 1000 / audio.getframerate())
        try:
            self._switch(normal_path, 0)
        except RuntimeError:
            if self.opened:
                try:
                    self._command(f"close {self.alias}")
                except RuntimeError:
                    pass
                self.opened = False
            raise

    def _command(self, command):
        result = ctypes.create_unicode_buffer(256)
        error_code = self.mci_send(command, result, len(result), None)
        if error_code:
            error_text = ctypes.create_unicode_buffer(256)
            if self.mci_error(error_code, error_text, len(error_text)):
                detail = error_text.value
            else:
                detail = f"MCI error {error_code}"
            raise RuntimeError(f"{command}: {detail}")
        return result.value

    def _open(self, path):
        self._command(
            f'open "{os.path.abspath(path)}" type waveaudio alias {self.alias}'
        )
        self.opened = True

    def _switch(self, path, position):
        if self.opened:
            self._close_device()
        self._open(path)
        self.current_path = path
        position = min(max(0, int(position)), max(0, self.duration_ms - 1))
        if position:
            self._command(f"seek {self.alias} to {position}")
        self._command(f"play {self.alias}")

    def _position(self):
        value = self._command(f"status {self.alias} position")
        return int(value or 0)

    def toggle_corrupt(self):
        with self.lock:
            if self.mode == "freeze":
                target = "normal" if self.resume_mode == "corrupt" else "corrupt"
                position = self.saved_position
            else:
                target = "normal" if self.mode == "corrupt" else "corrupt"
                position = self._position()
            path = self.corrupt_path if target == "corrupt" else self.normal_path
            self._switch(path, position)
            self.mode = target
            self.resume_mode = target
            return self.mode

    def toggle_freeze(self):
        with self.lock:
            if self.mode == "freeze":
                target = self.resume_mode
                position = self.saved_position
                path = self.corrupt_path if target == "corrupt" else self.normal_path
                self._switch(path, position)
                self.mode = target
                try:
                    os.remove(self.freeze_path)
                except FileNotFoundError:
                    pass
                return self.mode

            self.saved_position = self._position()
            self.resume_mode = self.mode
            source = self.corrupt_path if self.mode == "corrupt" else self.normal_path
            create_freeze_audio(source, self.freeze_path, self.saved_position)
            self._switch(self.freeze_path, 0)
            self.mode = "freeze"
            return self.mode

    def stop(self):
        with self.lock:
            try:
                if self.opened:
                    self._command(f"stop {self.alias}")
            finally:
                self.finished.set()

    def close(self):
        self.finished.set()
        with self.lock:
            self._close_device()

    def _close_device(self):
        if not self.opened:
            return
        error = None
        try:
            self._command(f"stop {self.alias}")
        except RuntimeError as caught:
            error = caught
        try:
            self._command(f"close {self.alias}")
        except RuntimeError as caught:
            if error is None:
                error = caught
        self.opened = False
        if error is not None:
            raise error

    def poll(self):
        with self.lock:
            if not self.opened:
                self.finished.set()
                return self.duration_ms
            if self.finished.is_set():
                return (
                    self.saved_position if self.mode == "freeze" else self.duration_ms
                )
            mode = self._command(f"status {self.alias} mode")
            if mode.lower() == "stopped":
                if self.mode == "freeze":
                    self._command(f"seek {self.alias} to 0")
                    self._command(f"play {self.alias}")
                    return self.saved_position
                else:
                    self.finished.set()
                    return self.duration_ms
            if self.mode == "freeze":
                return self.saved_position
            return self._position()


def create_corrupt_audio(source_path, output_path):
    with wave.open(source_path, "rb") as source:
        params = source.getparams()
        if params.sampwidth != 2 or params.comptype != "NONE":
            raise RuntimeError("Corrupt mode requires 16-bit PCM WAV audio.")
        samples = array.array("h")
        samples.frombytes(source.readframes(params.nframes))

    if sys.byteorder == "big":
        samples.byteswap()
    channels = params.nchannels
    frame_count = len(samples) // channels
    hold_frames = max(1, params.framerate // 300)
    for frame_start in range(0, frame_count, hold_frames):
        frame_end = min(frame_count, frame_start + hold_frames)
        for channel in range(channels):
            sample = samples[frame_start * channels + channel]
            crushed_sample = (sample // 1024) * 1024
            for frame in range(frame_start, frame_end):
                samples[frame * channels + channel] = crushed_sample
    if sys.byteorder == "big":
        samples.byteswap()

    with wave.open(output_path, "wb") as output:
        output.setparams(params)
        output.writeframes(samples.tobytes())


def create_freeze_audio(source_path, output_path, position_ms):
    with wave.open(source_path, "rb") as source:
        params = source.getparams()
        if params.sampwidth != 2 or params.comptype != "NONE":
            raise RuntimeError("Freeze mode requires 16-bit PCM WAV audio.")
        frame_count = max(1, params.framerate // 4)
        start_frame = int(position_ms * params.framerate / 1000)
        start_frame = min(start_frame, max(0, params.nframes - frame_count))
        source.setpos(start_frame)
        section = source.readframes(frame_count)
        if not section:
            raise RuntimeError("No audio is available at the current position.")

    with wave.open(output_path, "wb") as output:
        output.setparams(params)
        output.writeframes(section * 2)


def build_speech_word_timings(text, duration_ms, settings, ssml=False):
    source_offsets = None
    if ssml:
        speech_parts = []
        source_offsets = []
        cursor = 0
        for tag in re.finditer(r"<(?:[^\"'>]|\"[^\"]*\"|'[^']*')*>", text):
            speech_parts.append(text[cursor : tag.start()])
            source_offsets.extend(range(cursor, tag.start()))
            cursor = tag.end()
        speech_parts.append(text[cursor:])
        source_offsets.extend(range(cursor, len(text)))
        speech_text = "".join(speech_parts)
        words = [
            word
            for word in re.finditer(
                r"(?<![\w&])\w+(?:['’-]\w+)*(?![\w;])",
                speech_text,
                re.UNICODE,
            )
        ]
    else:
        speech_text = text
        words = list(re.finditer(r"\w+(?:['’-]\w+)*", speech_text, re.UNICODE))
    if not words or duration_ms <= 0:
        return []

    word_positions = [
        (
            source_offsets[word.start()]
            if source_offsets is not None
            else word.start(),
            source_offsets[word.end() - 1] + 1
            if source_offsets is not None
            else word.end(),
        )
        for word in words
    ]
    speed = max(1, settings["speed"])
    syllable_ms = 60000 / (speed * 1.5)
    word_gap_ms = settings["word_gap"] * 10
    leading_gap = len(re.findall(r"\s+", speech_text[: words[0].start()])) * word_gap_ms
    segments = []
    total_weight = leading_gap

    for index, word in enumerate(words):
        letters = word.group().lower()
        syllables = len(re.findall(r"[aeiouy]+", letters))
        if (
            syllables > 1
            and letters.endswith("e")
            and not letters.endswith(("le", "ye"))
        ):
            syllables -= 1
        word_weight = max(1, syllables) * syllable_ms

        next_start = (
            words[index + 1].start() if index + 1 < len(words) else len(speech_text)
        )
        separator = speech_text[word.end() : next_start]
        pause_weight = len(re.findall(r"\s+", separator)) * word_gap_ms
        if re.search(r"[.!?]", separator):
            pause_weight += 180
        elif re.search(r"[,;:]", separator):
            pause_weight += 90
        elif re.search(r"[—–]", separator):
            pause_weight += 120

        word_start, word_end = word_positions[index]
        segments.append((word_start, word_end, word_weight, pause_weight))
        total_weight += word_weight + pause_weight

    if total_weight <= 0:
        return []

    scale = duration_ms / total_weight
    cursor = leading_gap
    timings = []
    for word_start, word_end, word_weight, pause_weight in segments:
        start_ms = cursor * scale
        cursor += word_weight
        timings.append((start_ms, cursor * scale, word_start, word_end))
        cursor += pause_weight
    return timings


def build_ssml_reading_text(text):
    display_parts = []
    source_to_display = [0] * (len(text) + 1)
    display_length = 0
    cursor = 0
    token_pattern = re.compile(
        r"<(?:[^\"'>]|\"[^\"]*\"|'[^']*')*>|"
        r"&(?:#(?:x[0-9a-fA-F]+|\d+)|[a-zA-Z][a-zA-Z0-9]+);"
    )

    for token in token_pattern.finditer(text):
        for source_index in range(cursor, token.start()):
            source_to_display[source_index] = display_length
            display_parts.append(text[source_index])
            display_length += 1
            source_to_display[source_index + 1] = display_length

        if token.group().startswith("<"):
            for source_index in range(token.start(), token.end() + 1):
                source_to_display[source_index] = display_length
            tag = re.match(r"</?\s*([\w:.-]+)", token.group())
            if (
                tag is not None
                and tag.group(1).lower() in {"break", "br", "p", "s"}
                and display_parts
                and not display_parts[-1][-1].isspace()
            ):
                display_parts.append("\n")
                display_length += 1
                source_to_display[token.end()] = display_length
        else:
            entity = html.unescape(token.group())
            source_to_display[token.start()] = display_length
            display_parts.append(entity)
            display_length += len(entity)
            for source_index in range(token.start() + 1, token.end()):
                source_to_display[source_index] = source_to_display[token.start()]
            source_to_display[token.end()] = display_length
        cursor = token.end()

    for source_index in range(cursor, len(text)):
        source_to_display[source_index] = display_length
        display_parts.append(text[source_index])
        display_length += 1
        source_to_display[source_index + 1] = display_length

    return "".join(display_parts), source_to_display


def build_espeak_word_timings(
    espeak_path, text, voice, settings, duration_ms, custom_options=None
):
    library_path = Path(espeak_path).with_name("libespeak-ng.dll")
    if not library_path.is_file():
        return None

    class EventId(ctypes.Union):
        _fields_ = [
            ("number", ctypes.c_int),
            ("name", ctypes.c_char_p),
            ("string", ctypes.c_char * 8),
        ]

    class Event(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.c_int),
            ("unique_identifier", ctypes.c_uint),
            ("text_position", ctypes.c_int),
            ("length", ctypes.c_int),
            ("audio_position", ctypes.c_int),
            ("sample", ctypes.c_int),
            ("user_data", ctypes.c_void_p),
            ("id", EventId),
        ]

    callback_type = ctypes.CFUNCTYPE(
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_short),
        ctypes.c_int,
        ctypes.POINTER(Event),
    )
    word_events = []

    @callback_type
    def collect_word_events(_samples, _sample_count, events):
        if events:
            index = 0
            while True:
                event = events[index]
                if event.type == 0:
                    break
                if event.type == 1:
                    word_events.append(
                        (event.audio_position, event.text_position, event.length)
                    )
                index += 1
        return 0

    dll_directory = os.add_dll_directory(str(library_path.parent))
    try:
        library = ctypes.WinDLL(str(library_path))
        library.espeak_Initialize.argtypes = [
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_int,
        ]
        library.espeak_Initialize.restype = ctypes.c_int
        library.espeak_SetSynthCallback.argtypes = [callback_type]
        library.espeak_SetVoiceByName.argtypes = [ctypes.c_char_p]
        library.espeak_SetVoiceByName.restype = ctypes.c_int
        library.espeak_SetParameter.argtypes = [
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
        ]
        library.espeak_SetParameter.restype = ctypes.c_int
        library.espeak_SetPunctuationList.argtypes = [ctypes.c_wchar_p]
        library.espeak_SetPunctuationList.restype = ctypes.c_int
        library.espeak_Synth.argtypes = [
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.POINTER(ctypes.c_uint),
            ctypes.c_void_p,
        ]
        library.espeak_Synth.restype = ctypes.c_int
        library.espeak_Terminate.restype = ctypes.c_int

        data_path = os.path.dirname(os.path.abspath(espeak_path))
        sample_rate = library.espeak_Initialize(2, 0, os.fsencode(data_path), 0)
        if sample_rate <= 0:
            raise RuntimeError("Could not initialize eSpeak word timing.")
        try:
            if library.espeak_SetVoiceByName(voice.encode("utf-8")) != 0:
                raise RuntimeError(f"Could not select eSpeak voice '{voice}'.")
            parameters = [
                (1, settings["speed"]),
                (2, settings["volume"]),
                (3, settings["pitch"]),
                (4, settings["inflection"]),
                (7, settings["word_gap"]),
            ]
            if custom_options is not None:
                if custom_options["capitals"]:
                    parameters.append((6, custom_options["capitals"]))
                parameters.extend(
                    [
                        (13, custom_options["line_length"]),
                        (10, custom_options["ssml_break"]),
                    ]
                )
                punctuation_mode = custom_options["punctuation_mode"]
                if punctuation_mode == "All":
                    parameters.append((5, 1))
                elif punctuation_mode == "Custom characters":
                    parameters.append((5, 2))
                    if (
                        library.espeak_SetPunctuationList(
                            custom_options["punctuation_chars"]
                        )
                        != 0
                    ):
                        return None
            for parameter, value in parameters:
                if library.espeak_SetParameter(parameter, value, 0) != 0:
                    return None

            flags = 1
            if custom_options is not None and custom_options["ssml"]:
                flags |= 0x10
            if custom_options is None or not custom_options["no_final_pause"]:
                flags |= 0x1000
            library.espeak_SetSynthCallback(collect_word_events)
            encoded_text = text.encode("utf-8")
            text_buffer = ctypes.create_string_buffer(encoded_text + b"\0")
            unique_identifier = ctypes.c_uint()
            result = library.espeak_Synth(
                text_buffer,
                len(encoded_text) + 1,
                0,
                1,
                0,
                flags,
                ctypes.byref(unique_identifier),
                None,
            )
            if result != 0:
                raise RuntimeError("Could not retrieve eSpeak word timings.")
        finally:
            library.espeak_Terminate()
    finally:
        dll_directory.close()

    if custom_options is not None and custom_options["ssml"]:
        source_words = []
        cursor = 0
        word_pattern = re.compile(r"(?<![\w&])\w+(?:['’-]\w+)*(?![\w;])", re.UNICODE)
        for tag in re.finditer(r"<(?:[^\"'>]|\"[^\"]*\"|'[^']*')*>", text):
            source_words.extend(
                (cursor + word.start(), cursor + word.end())
                for word in word_pattern.finditer(text[cursor : tag.start()])
            )
            cursor = tag.end()
        source_words.extend(
            (cursor + word.start(), cursor + word.end())
            for word in word_pattern.finditer(text[cursor:])
        )
    else:
        source_words = [
            (word.start(), word.end())
            for word in re.finditer(r"\w+(?:['’-]\w+)*", text, re.UNICODE)
        ]

    words = []
    for audio_position, position, length in word_events:
        if not 1 <= position <= len(text):
            continue
        event_start = position - 1
        event_end = event_start + length
        overlapping_words = [
            word
            for word in source_words
            if word[0] < event_end and word[1] > event_start
        ]
        if not overlapping_words and length == 0:
            source_word = next(
                (word for word in source_words if word[0] <= event_start < word[1]),
                None,
            )
            overlapping_words = [source_word] if source_word is not None else []
        if overlapping_words:
            words.append(
                (
                    overlapping_words[0][0],
                    overlapping_words[-1][1],
                    audio_position,
                )
            )
    return [
        (
            audio_position,
            words[index + 1][2] if index + 1 < len(words) else duration_ms,
            start,
            end,
        )
        for index, (start, end, audio_position) in enumerate(words)
    ]


class RetroSpeechApp:
    CUSTOM_PRESET = "Custom"
    ESPEAK_VOICES = {
        "Stephen Hawking (DECtalk)": "en-us+m3",
        "Speak & Spell (80s Toy)": "en-us+klatt",
        "Eerie Monotone Ghost": "en-us+m1",
        "HAL 9000 (Slow & Deep)": "en-us+m2",
        "Classic Male (eSpeak)": "en-us+m1",
        "Warm Male (eSpeak)": "en-us+m2",
        "Clear Female (eSpeak)": "en-us+f3",
        "Bright Female (eSpeak)": "en-us+f2",
    }
    WINDOWS_PRESET = "Modern (Windows voice)"
    FALLBACK_VARIANTS = tuple(
        [f"en-us+m{number}" for number in range(1, 8)]
        + [f"en-us+f{number}" for number in range(1, 6)]
        + ["en-us+klatt"]
    )
    DEFAULT_CUSTOM_OPTIONS = {
        "voice": "en-us+m3",
        "capitals": 0,
        "line_length": 0,
        "punctuation_mode": "Default",
        "punctuation_chars": "",
        "no_final_pause": False,
        "ssml": False,
        "ssml_break": 100,
    }
    PRESET_DEFAULTS = {
        "Stephen Hawking (DECtalk)": {
            "pitch": 35,
            "speed": 145,
            "inflection": 0,
            "volume": 100,
            "word_gap": 0,
        },
        "Speak & Spell (80s Toy)": {
            "pitch": 62,
            "speed": 130,
            "inflection": 15,
            "volume": 100,
            "word_gap": 0,
        },
        "Eerie Monotone Ghost": {
            "pitch": 18,
            "speed": 105,
            "inflection": 0,
            "volume": 100,
            "word_gap": 0,
        },
        "HAL 9000 (Slow & Deep)": {
            "pitch": 22,
            "speed": 115,
            "inflection": 20,
            "volume": 100,
            "word_gap": 0,
        },
        "Classic Male (eSpeak)": {
            "pitch": 45,
            "speed": 160,
            "inflection": 50,
            "volume": 100,
            "word_gap": 0,
        },
        "Warm Male (eSpeak)": {
            "pitch": 45,
            "speed": 160,
            "inflection": 50,
            "volume": 100,
            "word_gap": 0,
        },
        "Clear Female (eSpeak)": {
            "pitch": 60,
            "speed": 160,
            "inflection": 50,
            "volume": 100,
            "word_gap": 0,
        },
        "Bright Female (eSpeak)": {
            "pitch": 60,
            "speed": 160,
            "inflection": 50,
            "volume": 100,
            "word_gap": 0,
        },
        "Modern (Windows voice)": {
            "pitch": 50,
            "speed": 210,
            "inflection": 50,
            "volume": 100,
            "word_gap": 0,
        },
        "Custom": {
            "pitch": 50,
            "speed": 170,
            "inflection": 50,
            "volume": 100,
            "word_gap": 0,
        },
    }
    SLIDER_LIMITS = {
        "pitch": (0, 99),
        "speed": (80, 260),
        "inflection": (0, 99),
        "volume": (0, 100),
        "word_gap": (0, 50),
    }

    def __init__(self, root):
        self.root = root
        self.root.title("Type To Speech")
        self.root.geometry("760x690")
        self.root.minsize(680, 620)
        self.root.configure(bg="#d9d9d9")

        # Check bundled files first, then system installs.
        base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
        bundled_espeak = os.path.join(base_dir, "espeak-ng", "espeak-ng.exe")
        if os.path.isfile(bundled_espeak):
            self.espeak_path = bundled_espeak
        else:
            self.espeak_path = shutil.which("espeak-ng") or shutil.which("espeak")
        self.powershell_path = shutil.which("powershell.exe")
        if not self.espeak_path:
            # Common default Windows install path fallback
            win_default = r"C:\Program Files\eSpeak NG\espeak-ng.exe"
            if os.path.isfile(win_default):
                self.espeak_path = win_default

        self.task_running = False
        self.custom_voice = self.DEFAULT_CUSTOM_OPTIONS["voice"]
        self.custom_options = self.DEFAULT_CUSTOM_OPTIONS.copy()
        self.custom_window = None
        self.ssml_help_window = None
        self.ssml_reading_window = None
        self.ssml_reading_text_box = None
        self.ssml_source_to_display = None
        self.last_preset = "Stephen Hawking (DECtalk)"
        self.active_speech_text = None
        self.speech_word_timings = []
        self.highlighted_word = None
        self.setup_ui()

    def setup_ui(self):
        main = ttk.Frame(self.root, padding=10)
        main.pack(fill=tk.BOTH, expand=True)

        ttk.Label(main, text="Text To Speech.", font=("Courier New", 12, "bold")).pack(
            anchor=tk.W, pady=(0, 8)
        )

        preset_frame = ttk.Frame(main)
        preset_frame.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(preset_frame, text="Voice preset:").pack(side=tk.LEFT, padx=(0, 6))
        self.preset_var = tk.StringVar(value="Stephen Hawking (DECtalk)")
        preset_menu = ttk.Combobox(
            preset_frame,
            textvariable=self.preset_var,
            values=list(self.PRESET_DEFAULTS),
            state="readonly",
            width=34,
        )
        preset_menu.pack(side=tk.LEFT, fill=tk.X, expand=True)
        preset_menu.bind("<<ComboboxSelected>>", self.apply_preset)

        text_frame = ttk.LabelFrame(main, text="Text", padding=6)
        text_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
        self.text_box = tk.Text(
            text_frame,
            height=8,
            wrap=tk.WORD,
            undo=True,
        )
        text_scrollbar = ttk.Scrollbar(
            text_frame, orient=tk.VERTICAL, command=self.text_box.yview
        )
        self.text_box.configure(yscrollcommand=text_scrollbar.set)
        self.text_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        text_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.text_box.insert("1.0", "Hello, This Is A Test. ")
        self.text_box.tag_configure("speaking_word", background="#ffe680")
        self.text_box.tag_raise("speaking_word")
        self.text_box.edit_modified(False)
        self.text_box.bind("<<Modified>>", self.text_content_modified)

        controls = ttk.LabelFrame(main, text="Speech controls", padding=6)
        controls.pack(fill=tk.X, pady=(0, 8))
        self.scales = {}
        slider_specs = [
            ("pitch", "Pitch", 0, 99),
            ("speed", "Speed (words/min)", 80, 260),
            ("inflection", "Inflection", 0, 99),
            ("volume", "Volume (%)", 0, 100),
            ("word_gap", "Word gap (10 ms units)", 0, 50),
        ]
        for index, (key, label, minimum, maximum) in enumerate(slider_specs):
            row, pair = divmod(index, 2)
            column = pair * 2
            ttk.Label(controls, text=label).grid(
                row=row, column=column, sticky=tk.W, padx=(2, 6), pady=2
            )
            scale = tk.Scale(
                controls,
                from_=minimum,
                to=maximum,
                orient=tk.HORIZONTAL,
                showvalue=True,
                resolution=1,
                length=230,
                highlightthickness=0,
            )
            scale.grid(row=row, column=column + 1, sticky=tk.EW, padx=(0, 12), pady=2)
            controls.columnconfigure(column + 1, weight=1)
            self.scales[key] = scale

        actions = ttk.Frame(main)
        actions.pack(fill=tk.X)
        self.speak_btn = ttk.Button(
            actions, text="Speak", command=self.start_speech_thread
        )
        self.speak_btn.grid(row=0, column=0, sticky=tk.EW, padx=2, pady=2)
        self.stop_btn = ttk.Button(
            actions,
            text="Stop",
            command=self.stop_audio,
            state=tk.DISABLED,
        )
        self.stop_btn.grid(row=0, column=1, sticky=tk.EW, padx=2, pady=2)
        self.corrupt_btn = ttk.Button(
            actions,
            text="Distort",
            command=self.toggle_corrupt,
            state=tk.DISABLED,
        )
        self.corrupt_btn.grid(row=0, column=2, sticky=tk.EW, padx=2, pady=2)
        self.freeze_btn = ttk.Button(
            actions,
            text="Freeze",
            command=self.toggle_freeze,
            state=tk.DISABLED,
        )
        self.freeze_btn.grid(row=1, column=0, sticky=tk.EW, padx=2, pady=2)
        self.import_text_btn = ttk.Button(
            actions, text="Import text", command=self.import_text
        )
        self.import_text_btn.grid(row=1, column=1, sticky=tk.EW, padx=2, pady=2)
        self.export_text_btn = ttk.Button(
            actions, text="Export text", command=self.export_text
        )
        self.export_text_btn.grid(row=1, column=2, sticky=tk.EW, padx=2, pady=2)
        self.import_settings_btn = ttk.Button(
            actions, text="Import settings", command=self.import_settings
        )
        self.import_settings_btn.grid(row=2, column=0, sticky=tk.EW, padx=2, pady=2)
        self.export_settings_btn = ttk.Button(
            actions, text="Export settings", command=self.export_settings
        )
        self.export_settings_btn.grid(row=2, column=1, sticky=tk.EW, padx=2, pady=2)
        self.export_audio_btn = ttk.Button(
            actions, text="Export WAV", command=self.export_audio
        )
        self.export_audio_btn.grid(row=2, column=2, sticky=tk.EW, padx=2, pady=2)
        for column in range(3):
            actions.columnconfigure(column, weight=1)
        self.task_buttons = [self.speak_btn, self.export_audio_btn]
        self.playback_buttons = [
            self.stop_btn,
            self.corrupt_btn,
            self.freeze_btn,
        ]
        self.player = None
        self.stop_requested = False
        self.playback_requested = False

        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(main, textvariable=self.status_var, anchor=tk.W).pack(
            fill=tk.X, pady=(6, 0)
        )

        self.apply_preset()

    def apply_preset(self, event=None):
        choice = self.preset_var.get()
        if choice == self.CUSTOM_PRESET:
            self.open_custom_window()
            return
        for key, value in self.PRESET_DEFAULTS[choice].items():
            self.scales[key].set(value)
        if choice in self.ESPEAK_VOICES:
            self.custom_voice = self.ESPEAK_VOICES[choice]
        self.last_preset = choice

    def get_espeak_variants(self):
        if not self.espeak_path:
            return list(self.FALLBACK_VARIANTS)
        try:
            result = subprocess.run(
                [self.espeak_path, "--voices=variant"],
                check=True,
                capture_output=True,
                text=True,
            )
        except (OSError, subprocess.CalledProcessError) as error:
            detail = (
                error.stderr.strip()
                if isinstance(error, subprocess.CalledProcessError) and error.stderr
                else str(error)
            )
            messagebox.showerror("Voice list unavailable", detail)
            return None

        variants = set()
        for line in result.stdout.splitlines():
            fields = line.split()
            if len(fields) >= 5 and fields[1].lower() == "variant":
                variant_file = fields[4].replace("\\", "/").rsplit("/", 1)[-1]
                if variant_file:
                    variants.add(f"en-us+{variant_file}")
            elif len(fields) >= 4 and "+" in fields[3]:
                variants.add(fields[3])
        if not variants:
            messagebox.showerror(
                "Voice list unavailable",
                "eSpeak did not report any voice variants.",
            )
            return None
        return sorted(variants)

    def open_custom_window(self):
        if self.custom_window is not None and self.custom_window.winfo_exists():
            self.custom_window.lift()
            return
        variants = self.get_espeak_variants()
        if variants is None:
            self.preset_var.set(self.last_preset)
            return

        window = tk.Toplevel(self.root)
        self.custom_window = window
        window.title("Custom voice and cadence")
        window.geometry("570x700")
        window.minsize(520, 620)
        window.transient(self.root)
        window.protocol("WM_DELETE_WINDOW", self.cancel_custom_settings)
        window.grab_set()

        body = ttk.Frame(window, padding=10)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(
            body,
            text="Custom eSpeak controls",
            font=("Courier New", 11, "bold"),
        ).pack(anchor=tk.W, pady=(0, 8))

        voice_frame = ttk.LabelFrame(body, text="eSpeak voice variant", padding=6)
        voice_frame.pack(fill=tk.X, pady=(0, 8))
        voice_values = list(variants)
        if self.custom_voice not in voice_values:
            voice_values.insert(0, self.custom_voice)
        voice_var = tk.StringVar(value=self.custom_voice)
        ttk.Combobox(
            voice_frame,
            textvariable=voice_var,
            values=voice_values,
            state="readonly",
        ).pack(fill=tk.X)

        tone_frame = ttk.LabelFrame(body, text="Tone and timing", padding=6)
        tone_frame.pack(fill=tk.X, pady=(0, 8))
        custom_scales = {}
        slider_specs = [
            ("pitch", "Pitch", 0, 99),
            ("speed", "Speed (words/min)", 80, 260),
            ("inflection", "Pitch range", 0, 99),
            ("volume", "Amplitude", 0, 100),
            ("word_gap", "Word gap (10 ms units)", 0, 50),
            ("ssml_break", "SSML break multiplier (%)", 1, 200),
        ]
        for row, (key, label, minimum, maximum) in enumerate(slider_specs):
            ttk.Label(tone_frame, text=label).grid(
                row=row, column=0, sticky=tk.W, padx=(0, 8), pady=1
            )
            scale = tk.Scale(
                tone_frame,
                from_=minimum,
                to=maximum,
                orient=tk.HORIZONTAL,
                showvalue=True,
                resolution=1,
                length=310,
                highlightthickness=0,
            )
            value = (
                self.custom_options["ssml_break"]
                if key == "ssml_break"
                else self.scales[key].get()
            )
            scale.set(value)
            scale.grid(row=row, column=1, sticky=tk.EW, padx=(0, 4), pady=1)
            tone_frame.columnconfigure(1, weight=1)
            custom_scales[key] = scale

        advanced = ttk.LabelFrame(body, text="Pronunciation and cadence", padding=6)
        advanced.pack(fill=tk.X, pady=(0, 8))
        capitals_var = tk.IntVar(value=self.custom_options["capitals"])
        ttk.Label(
            advanced,
            text="Capital mode (-k: 0 off, 1 sound, 2 word, 3+ pitch):",
        ).grid(row=0, column=0, sticky=tk.W)
        tk.Spinbox(advanced, from_=0, to=100, textvariable=capitals_var, width=6).grid(
            row=0, column=1, sticky=tk.W, padx=6
        )

        line_length_var = tk.IntVar(value=self.custom_options["line_length"])
        ttk.Label(advanced, text="Clause line length (0 = automatic):").grid(
            row=1, column=0, sticky=tk.W
        )
        tk.Spinbox(
            advanced, from_=0, to=200, textvariable=line_length_var, width=6
        ).grid(row=1, column=1, sticky=tk.W, padx=6)

        punctuation_var = tk.StringVar(value=self.custom_options["punctuation_mode"])
        ttk.Label(advanced, text="Punctuation:").grid(
            row=2, column=0, sticky=tk.W, pady=(4, 0)
        )
        punctuation_menu = ttk.Combobox(
            advanced,
            textvariable=punctuation_var,
            values=("Default", "All", "Custom characters"),
            state="readonly",
            width=20,
        )
        punctuation_menu.grid(row=2, column=1, sticky=tk.W, padx=6, pady=(4, 0))
        punctuation_chars_var = tk.StringVar(
            value=self.custom_options["punctuation_chars"]
        )
        ttk.Entry(advanced, textvariable=punctuation_chars_var).grid(
            row=3, column=0, columnspan=2, sticky=tk.EW, pady=(4, 0)
        )
        advanced.columnconfigure(0, weight=1)

        no_final_pause_var = tk.BooleanVar(value=self.custom_options["no_final_pause"])
        ttk.Checkbutton(
            advanced,
            text="Omit final sentence pause",
            variable=no_final_pause_var,
        ).grid(row=4, column=0, columnspan=2, sticky=tk.W, pady=(4, 0))
        ssml_var = tk.BooleanVar(value=self.custom_options["ssml"])
        ttk.Checkbutton(
            advanced,
            text="Treat input as SSML/markup",
            variable=ssml_var,
            command=lambda: self.maybe_show_ssml_cheat_sheet(ssml_var, window),
        ).grid(row=5, column=0, columnspan=2, sticky=tk.W)

        if not self.espeak_path:
            ttk.Label(
                body,
                text="eSpeak NG is not installed; listed variants are the built-in choices.",
                wraplength=520,
            ).pack(anchor=tk.W, pady=(0, 6))

        buttons = ttk.Frame(body)
        buttons.pack(fill=tk.X, side=tk.BOTTOM, pady=(8, 0))
        ttk.Button(
            buttons,
            text="Cancel",
            command=self.cancel_custom_settings,
        ).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(
            buttons,
            text="Apply custom settings",
            command=lambda: self.apply_custom_settings(
                window,
                voice_var,
                custom_scales,
                capitals_var,
                line_length_var,
                punctuation_var,
                punctuation_chars_var,
                no_final_pause_var,
                ssml_var,
            ),
        ).pack(side=tk.RIGHT)

    def maybe_show_ssml_cheat_sheet(self, ssml_var, parent):
        if ssml_var.get() and messagebox.askyesno(
            "SSML cheat sheet",
            "Would you like to open an SSML basics cheat sheet?",
            parent=parent,
        ):
            self.open_ssml_cheat_sheet()

    def open_ssml_cheat_sheet(self):
        if self.ssml_help_window is not None and self.ssml_help_window.winfo_exists():
            self.ssml_help_window.lift()
            return

        window = tk.Toplevel(self.root)
        self.ssml_help_window = window
        window.title("SSML basics cheat sheet")
        window.geometry("900x500")
        window.minsize(720, 360)
        window.transient(self.root)
        window.protocol("WM_DELETE_WINDOW", self.close_ssml_cheat_sheet)

        body = ttk.Frame(window, padding=10)
        body.pack(fill=tk.BOTH, expand=True)
        ttk.Label(
            body,
            text="Use these markup snippets in your text. Support can vary by voice and speech engine.",
            wraplength=860,
        ).pack(anchor=tk.W, pady=(0, 8))
        ttk.Label(
            body,
            text=(
                'Paired tags: <tag attribute="value">words</tag>\n'
                'Self-closing tags: <break time="500ms"/>\n'
                "Escape special text characters: &amp; for &, &lt; for <, "
                "&gt; for >. Keep paired tags properly nested."
            ),
            font=("Courier New", 9),
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(0, 8))

        table_frame = ttk.Frame(body)
        table_frame.pack(fill=tk.BOTH, expand=True)
        columns = ("tag", "example", "purpose")
        ttk.Style(window).configure("SSML.Treeview", font=("Courier New", 9))
        table = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings",
            height=10,
            style="SSML.Treeview",
        )
        table.heading("tag", text="Markup")
        table.heading("example", text="Example")
        table.heading("purpose", text="What it does")
        table.column("tag", width=110, stretch=False)
        table.column("example", width=360, stretch=True)
        table.column("purpose", width=300, stretch=True)

        examples = (
            ("plain text", "Hello there.", "Text can be spoken without markup."),
            (
                "speak",
                "<speak>Hello there.</speak>",
                "A minimal SSML document.",
            ),
            ("sentence", "<s>Good morning.</s>", "Marks a sentence."),
            (
                "paragraph",
                "<p>This is a paragraph.</p>",
                "Groups text into a paragraph.",
            ),
            (
                "paired tag",
                "<emphasis>hello</emphasis>",
                "Wrap text between opening and closing tags.",
            ),
            ("break", '<break time="500ms"/>', "Adds a short pause."),
            ("break", '<break strength="strong"/>', "Adds a longer pause."),
            (
                "emphasis",
                '<emphasis level="strong">important</emphasis>',
                "Emphasizes the enclosed words.",
            ),
            (
                "say-as",
                '<say-as interpret-as="characters">ABC</say-as>',
                "Reads the letters individually.",
            ),
            (
                "say-as",
                '<say-as interpret-as="cardinal">42</say-as>',
                "Reads a number as a whole number.",
            ),
            (
                "prosody",
                '<prosody rate="slow">take your time</prosody>',
                "Slows the speaking rate.",
            ),
            (
                "prosody",
                '<prosody pitch="high">hello</prosody>',
                "Raises the pitch.",
            ),
            (
                "prosody",
                '<prosody volume="soft">quietly</prosody>',
                "Lowers the volume.",
            ),
            (
                "phoneme",
                '<phoneme alphabet="ipa" ph="...">word</phoneme>',
                "Specifies a pronunciation.",
            ),
            (
                "sub",
                '<sub alias="doctor">Dr.</sub>',
                "Speaks the alias instead of the written text.",
            ),
            (
                "nested",
                '<prosody rate="slow"><emphasis level="strong">stop</emphasis></prosody>',
                "Combines tags; close them in reverse order.",
            ),
        )
        for example in examples:
            table.insert("", tk.END, values=example)

        vertical_scrollbar = ttk.Scrollbar(
            table_frame, orient=tk.VERTICAL, command=table.yview
        )
        horizontal_scrollbar = ttk.Scrollbar(
            table_frame, orient=tk.HORIZONTAL, command=table.xview
        )
        table.configure(
            yscrollcommand=vertical_scrollbar.set,
            xscrollcommand=horizontal_scrollbar.set,
        )
        table.grid(row=0, column=0, sticky=tk.NSEW)
        vertical_scrollbar.grid(row=0, column=1, sticky=tk.NS)
        horizontal_scrollbar.grid(row=1, column=0, sticky=tk.EW)
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

    def close_ssml_cheat_sheet(self):
        if self.ssml_help_window is not None:
            self.ssml_help_window.destroy()
            self.ssml_help_window = None

    def cancel_custom_settings(self):
        if self.custom_window is not None:
            self.custom_window.grab_release()
            self.custom_window.destroy()
            self.custom_window = None
        self.preset_var.set(self.last_preset)

    def apply_custom_settings(
        self,
        window,
        voice_var,
        custom_scales,
        capitals_var,
        line_length_var,
        punctuation_var,
        punctuation_chars_var,
        no_final_pause_var,
        ssml_var,
    ):
        voice = voice_var.get().strip()
        if not voice:
            messagebox.showerror("Invalid voice", "Select an eSpeak voice variant.")
            return
        if (
            punctuation_var.get() == "Custom characters"
            and not punctuation_chars_var.get()
        ):
            messagebox.showerror(
                "Invalid punctuation",
                "Enter the punctuation characters to speak, or choose another mode.",
            )
            return

        try:
            capitals = int(capitals_var.get())
            line_length = int(line_length_var.get())
        except (tk.TclError, ValueError):
            messagebox.showerror(
                "Invalid custom settings",
                "Capital marker and line length must be whole numbers.",
            )
            return
        if not 0 <= capitals <= 100 or not 0 <= line_length <= 200:
            messagebox.showerror(
                "Invalid custom settings",
                "Capital marker must be 0-100 and line length must be 0-200.",
            )
            return
        if punctuation_var.get() not in ("Default", "All", "Custom characters"):
            messagebox.showerror("Invalid punctuation", "Select a punctuation mode.")
            return

        self.custom_voice = voice
        for key in ("pitch", "speed", "inflection", "volume", "word_gap"):
            self.scales[key].set(custom_scales[key].get())
        self.custom_options.update(
            {
                "voice": voice,
                "capitals": capitals,
                "line_length": line_length,
                "punctuation_mode": punctuation_var.get(),
                "punctuation_chars": punctuation_chars_var.get(),
                "no_final_pause": no_final_pause_var.get(),
                "ssml": ssml_var.get(),
                "ssml_break": custom_scales["ssml_break"].get(),
            }
        )
        self.preset_var.set(self.CUSTOM_PRESET)
        self.last_preset = self.CUSTOM_PRESET
        self.status_var.set(f"Custom voice: {voice}")
        window.grab_release()
        window.destroy()
        self.custom_window = None

    def start_speech_thread(self):
        text = self.text_box.get("1.0", "end-1c")
        if not text.strip():
            return

        if os.name != "nt":
            messagebox.showerror(
                "Playback unavailable",
                "Interactive playback controls currently require Windows.",
            )
            return
        preset = self.preset_var.get()
        if not self.check_engine(preset):
            return

        settings = self.get_settings()
        ssml = preset == self.CUSTOM_PRESET and self.custom_options["ssml"]
        self.playback_requested = True
        self.start_background_task(
            lambda: self.generate_and_play(text, preset, settings, ssml),
            "Generating audio...",
            "Speech finished.",
        )

    def check_engine(self, preset):
        if preset == self.WINDOWS_PRESET and not self.powershell_path:
            messagebox.showerror(
                "Windows Speech Unavailable",
                "PowerShell was not found, so Windows built-in speech cannot be used.",
            )
            return False
        if preset != self.WINDOWS_PRESET and not self.espeak_path:
            messagebox.showerror(
                "Engine Not Found",
                "eSpeak NG was not found on your system.\nPlease install eSpeak NG and restart the app.",
            )
            return False
        return True

    def get_settings(self):
        return {key: int(scale.get()) for key, scale in self.scales.items()}

    def start_background_task(self, operation, working_message, done_message):
        if self.task_running:
            return
        self.task_running = True
        self.stop_requested = False
        self.status_var.set(working_message)
        for button in self.task_buttons:
            button.config(state=tk.DISABLED)
        for button in self.playback_buttons:
            button.config(state=tk.DISABLED)
        if self.playback_requested:
            self.stop_btn.config(state=tk.NORMAL)
        threading.Thread(
            target=self.run_background_task,
            args=(operation, done_message),
            daemon=True,
        ).start()

    def run_background_task(self, operation, done_message):
        try:
            operation()
        except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
            detail = (
                error.stderr.strip()
                if isinstance(error, subprocess.CalledProcessError) and error.stderr
                else str(error)
            )
            self.root.after(0, lambda: self.finish_background_task(detail, None))
        else:
            self.root.after(0, lambda: self.finish_background_task(None, done_message))

    def finish_background_task(self, error, done_message):
        self.task_running = False
        self.playback_requested = False
        for button in self.task_buttons:
            button.config(state=tk.NORMAL)
        for button in self.playback_buttons:
            button.config(state=tk.DISABLED)
        self.corrupt_btn.config(text="Distort")
        self.freeze_btn.config(text="Freeze")
        if error:
            self.status_var.set("Error")
            messagebox.showerror("Speech Error", error)
        elif self.stop_requested:
            self.status_var.set("Stopped.")
        else:
            self.status_var.set(done_message)

    def generate_and_play(self, text, preset, settings, ssml=False):
        if self.stop_requested:
            return
        playback_dir = tempfile.TemporaryDirectory(prefix="retro-tts-")
        normal_path = os.path.join(playback_dir.name, "speech.wav")
        corrupt_path = os.path.join(playback_dir.name, "corrupt.wav")
        player = None
        try:
            self.synthesize(text, preset, settings, normal_path)
            if self.stop_requested:
                return
            create_corrupt_audio(normal_path, corrupt_path)
            if self.stop_requested:
                return
            with wave.open(normal_path, "rb") as audio:
                duration_ms = round(audio.getnframes() * 1000 / audio.getframerate())
            if preset == self.WINDOWS_PRESET:
                word_timings = None
            else:
                voice = (
                    self.custom_voice
                    if preset == self.CUSTOM_PRESET
                    else self.ESPEAK_VOICES[preset]
                )
                custom_options = (
                    self.custom_options if preset == self.CUSTOM_PRESET else None
                )
                if ssml and "+" in voice:
                    voice = voice.split("+", 1)[0]
                word_timings = build_espeak_word_timings(
                    self.espeak_path,
                    text,
                    voice,
                    settings,
                    duration_ms,
                    custom_options,
                )
            if not word_timings:
                word_timings = build_speech_word_timings(
                    text, duration_ms, settings, ssml=ssml
                )
            player_ready = threading.Event()
            player_result = {}
            self.root.after(
                0,
                lambda: self.open_audio_player(
                    normal_path,
                    corrupt_path,
                    playback_dir.name,
                    player_result,
                    player_ready,
                    text,
                    word_timings,
                    ssml,
                ),
            )
            player_ready.wait()
            if "error" in player_result:
                raise player_result["error"]
            player = player_result.get("player")
            if player is None:
                return
            player.finished.wait()
            if player.error:
                raise RuntimeError(str(player.error))
        finally:
            try:
                if player is not None:
                    player_closed = threading.Event()
                    close_errors = []
                    self.root.after(
                        0,
                        lambda: self.close_audio_player(
                            player, player_closed, close_errors
                        ),
                    )
                    player_closed.wait()
                    if close_errors:
                        raise close_errors[0]
            finally:
                playback_dir.cleanup()
                self.root.after(0, self.playback_finished)

    def open_audio_player(
        self,
        normal_path,
        corrupt_path,
        temp_dir,
        result,
        ready_event,
        text,
        word_timings,
        ssml,
    ):
        try:
            if self.stop_requested:
                return
            player = WindowsWavePlayer(normal_path, corrupt_path, temp_dir)
            self.player = player
            if self.text_box.get("1.0", "end-1c") == text:
                self.active_speech_text = text
                self.speech_word_timings = word_timings
                self.highlighted_word = None
            if ssml:
                self.open_ssml_reading_window(text)
            else:
                self.close_ssml_reading_window()
            result["player"] = player
            self.playback_started()
            self.monitor_playback()
        except (OSError, RuntimeError) as error:
            result["error"] = error
        finally:
            ready_event.set()

    def close_audio_player(self, player, ready_event, errors):
        if self.player is player:
            try:
                player.close()
            except RuntimeError as error:
                errors.append(error)
            finally:
                self.player = None
        ready_event.set()

    def monitor_playback(self):
        player = self.player
        if player is None:
            return
        try:
            position_ms = player.poll()
        except RuntimeError as error:
            player.error = error
            player.finished.set()
            self.clear_speech_highlight()
        else:
            if player.finished.is_set():
                self.clear_speech_highlight()
            else:
                self.update_speech_highlight(position_ms)
        if not player.finished.is_set():
            self.root.after(40, self.monitor_playback)

    def open_ssml_reading_window(self, text):
        display_text, source_to_display = build_ssml_reading_text(text)
        if (
            self.ssml_reading_window is None
            or not self.ssml_reading_window.winfo_exists()
        ):
            window = tk.Toplevel(self.root)
            self.ssml_reading_window = window
            window.title("Speech reading view")
            window.geometry("800x520")
            window.minsize(520, 320)
            window.transient(self.root)
            window.protocol("WM_DELETE_WINDOW", self.close_ssml_reading_window)

            frame = ttk.Frame(window, padding=10)
            frame.pack(fill=tk.BOTH, expand=True)
            text_box = tk.Text(
                frame,
                wrap=tk.WORD,
                font=("Segoe UI", 13),
                state=tk.DISABLED,
            )
            scrollbar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=text_box.yview)
            text_box.configure(yscrollcommand=scrollbar.set)
            text_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
            text_box.tag_configure("speaking_word", background="#ffe680")
            text_box.tag_raise("speaking_word")
            self.ssml_reading_text_box = text_box

        text_box = self.ssml_reading_text_box
        text_box.configure(state=tk.NORMAL)
        text_box.delete("1.0", tk.END)
        text_box.insert("1.0", display_text)
        text_box.tag_remove("speaking_word", "1.0", tk.END)
        text_box.configure(state=tk.DISABLED)
        self.ssml_source_to_display = source_to_display
        self.highlighted_word = None
        self.ssml_reading_window.lift()

    def close_ssml_reading_window(self):
        window = self.ssml_reading_window
        self.ssml_reading_window = None
        self.ssml_reading_text_box = None
        self.ssml_source_to_display = None
        if window is not None and window.winfo_exists():
            window.destroy()

    def update_speech_highlight(self, position_ms):
        if self.active_speech_text is None:
            return
        if self.text_box.get("1.0", "end-1c") != self.active_speech_text:
            self.clear_speech_highlight()
            self.active_speech_text = None
            self.speech_word_timings = []
            return

        word_index = next(
            (
                index
                for index, (start_ms, end_ms, _, _) in enumerate(
                    self.speech_word_timings
                )
                if start_ms <= position_ms < end_ms
            ),
            None,
        )
        if word_index == self.highlighted_word:
            return

        self.text_box.tag_remove("speaking_word", "1.0", tk.END)
        if self.ssml_reading_text_box is not None:
            self.ssml_reading_text_box.tag_remove("speaking_word", "1.0", tk.END)
        self.highlighted_word = word_index
        if word_index is not None:
            _, _, start, end = self.speech_word_timings[word_index]
            start_index = f"1.0+{start}c"
            self.text_box.tag_add("speaking_word", start_index, f"1.0+{end}c")
            if self.ssml_reading_text_box is None:
                self.text_box.see(start_index)
            elif self.ssml_source_to_display is not None:
                offsets = self.ssml_source_to_display
                display_start = offsets[min(max(start, 0), len(offsets) - 1)]
                display_end = offsets[min(max(end, 0), len(offsets) - 1)]
                if display_start < display_end:
                    reading_start = f"1.0+{display_start}c"
                    self.ssml_reading_text_box.tag_add(
                        "speaking_word",
                        reading_start,
                        f"1.0+{display_end}c",
                    )
                    self.ssml_reading_text_box.see(reading_start)

    def clear_speech_highlight(self):
        self.text_box.tag_remove("speaking_word", "1.0", tk.END)
        if self.ssml_reading_text_box is not None:
            self.ssml_reading_text_box.tag_remove("speaking_word", "1.0", tk.END)
        self.highlighted_word = None

    def text_content_modified(self, _event=None):
        if not self.text_box.edit_modified():
            return
        self.text_box.edit_modified(False)
        if (
            self.active_speech_text is not None
            and self.text_box.get("1.0", "end-1c") != self.active_speech_text
        ):
            self.clear_speech_highlight()
            self.active_speech_text = None
            self.speech_word_timings = []

    def playback_started(self):
        self.status_var.set("Playing...")
        for button in self.playback_buttons:
            button.config(state=tk.NORMAL)

    def playback_finished(self):
        self.clear_speech_highlight()
        self.active_speech_text = None
        self.speech_word_timings = []
        for button in self.playback_buttons:
            button.config(state=tk.DISABLED)
        self.corrupt_btn.config(text="Distort")
        self.freeze_btn.config(text="Freeze")

    def stop_audio(self):
        if self.player is not None:
            self.stop_requested = True
            self.status_var.set("Stopping...")
            try:
                self.player.stop()
            except RuntimeError as error:
                messagebox.showerror("Playback error", str(error))
            self.clear_speech_highlight()
            self.active_speech_text = None
            self.speech_word_timings = []
        elif self.task_running and self.playback_requested:
            self.stop_requested = True
            self.status_var.set("Stopping after synthesis...")

    def toggle_corrupt(self):
        if self.player is None:
            return
        try:
            mode = self.player.toggle_corrupt()
        except RuntimeError as error:
            messagebox.showerror("Playback error", str(error))
            self.stop_audio()
            return
        self.corrupt_btn.config(text="Distort: ON" if mode == "corrupt" else "Distort")
        self.freeze_btn.config(text="Resume" if mode == "freeze" else "Freeze")
        self.status_var.set(
            "Frozen tone"
            if mode == "freeze"
            else "Playing distorted audio"
            if mode == "corrupt"
            else "Playing..."
        )

    def toggle_freeze(self):
        if self.player is None:
            return
        try:
            mode = self.player.toggle_freeze()
        except (OSError, RuntimeError) as error:
            messagebox.showerror("Playback error", str(error))
            self.stop_audio()
            return
        self.freeze_btn.config(text="Resume" if mode == "freeze" else "Freeze")
        corrupt_active = (
            self.player.resume_mode == "corrupt"
            if mode == "freeze"
            else mode == "corrupt"
        )
        self.corrupt_btn.config(text="Distort: ON" if corrupt_active else "Distort")
        self.status_var.set(
            "Frozen tone"
            if mode == "freeze"
            else "Playing distorted audio"
            if mode == "corrupt"
            else "Playing..."
        )

    def synthesize(self, text, preset, settings, output_path=None):
        if preset == self.WINDOWS_PRESET:
            self.synthesize_with_windows(text, settings, output_path)
            return

        voice = (
            self.custom_voice
            if preset == self.CUSTOM_PRESET
            else self.ESPEAK_VOICES[preset]
        )
        if (
            preset == self.CUSTOM_PRESET
            and self.custom_options["ssml"]
            and "+" in voice
        ):
            voice = voice.split("+", 1)[0]
        command = [
            self.espeak_path,
            "-v",
            voice,
            "-p",
            str(settings["pitch"]),
            "-s",
            str(settings["speed"]),
            "-P",
            str(settings["inflection"]),
            "-a",
            str(settings["volume"]),
            "-g",
            str(settings["word_gap"]),
        ]
        if preset == self.CUSTOM_PRESET:
            if self.custom_options["capitals"]:
                command.extend(["-k", str(self.custom_options["capitals"])])
            command.extend(["-l", str(self.custom_options["line_length"])])
            punctuation_mode = self.custom_options["punctuation_mode"]
            if punctuation_mode == "All":
                command.append("--punct")
            elif punctuation_mode == "Custom characters":
                command.append(f"--punct={self.custom_options['punctuation_chars']}")
            if self.custom_options["no_final_pause"]:
                command.append("-z")
            if self.custom_options["ssml"]:
                command.append("-m")
            if self.custom_options["ssml_break"] != 100:
                command.append(f"--ssml-break={self.custom_options['ssml_break']}")
        if output_path:
            command.extend(["-w", output_path])
        command.append(text)
        subprocess.run(command, check=True, capture_output=True, text=True)

    def synthesize_with_windows(self, text, settings, output_path=None):
        parts = re.split(r"(\s+)", text)
        formatted_text = []
        pause_ms = settings["word_gap"] * 10
        for part in parts:
            formatted_text.append(escape(part))
            if pause_ms and part.isspace():
                formatted_text.append(f'<break time="{pause_ms}ms"/>')

        rate = round((settings["speed"] / 170 - 1) * 100)
        pitch = settings["pitch"] - 50
        inflection = (settings["inflection"] - 50) * 2
        rate_value = f"{rate:+d}%" if rate else "0%"
        pitch_value = f"{pitch:+d}%" if pitch else "0%"
        inflection_value = f"{inflection:+d}%" if inflection else "0%"
        ssml = (
            '<speak version="1.0" '
            'xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US">'
            f'<prosody rate="{rate_value}" pitch="{pitch_value}" '
            f'range="{inflection_value}">'
            f"{''.join(formatted_text)}"
            "</prosody></speak>"
        )

        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", suffix=".xml", delete=False
        ) as ssml_file:
            ssml_file.write(ssml)
            ssml_path = ssml_file.name

        escaped_ssml_path = ssml_path.replace("'", "''")
        command = [
            "$ErrorActionPreference = 'Stop';",
            "Add-Type -AssemblyName System.Speech;",
            "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer;",
            "$voices = $synth.GetInstalledVoices() | Where-Object { $_.Enabled };",
            "$voice = $voices | Where-Object { $_.VoiceInfo.Name -match 'Natural|Neural|Online' } | Select-Object -First 1;",
            "if (-not $voice) { $voice = $voices | Select-Object -First 1 };",
            "if ($voice) { $synth.SelectVoice($voice.VoiceInfo.Name) };",
            f"$synth.Volume = {settings['volume']};",
            f"$ssml = [System.IO.File]::ReadAllText('{escaped_ssml_path}', [System.Text.Encoding]::UTF8);",
        ]
        if output_path:
            escaped_output_path = output_path.replace("'", "''")
            command.append(f"$synth.SetOutputToWaveFile('{escaped_output_path}');")
        command.extend(["$synth.SpeakSsml($ssml);", "$synth.Dispose()"])
        try:
            subprocess.run(
                [
                    self.powershell_path,
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    " ".join(command),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        finally:
            os.remove(ssml_path)

    def import_text(self):
        path = filedialog.askopenfilename(
            title="Import text",
            filetypes=(("Text files", "*.txt"), ("All files", "*.*")),
        )
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as error:
            messagebox.showerror("Import failed", f"Could not read text:\n{error}")
            return
        self.text_box.delete("1.0", tk.END)
        self.text_box.insert("1.0", text)
        self.status_var.set(f"Imported text: {Path(path).name}")

    def export_text(self):
        path = filedialog.asksaveasfilename(
            title="Export text",
            defaultextension=".txt",
            filetypes=(("Text files", "*.txt"), ("All files", "*.*")),
        )
        if not path:
            return
        try:
            Path(path).write_text(self.text_box.get("1.0", "end-1c"), encoding="utf-8")
        except OSError as error:
            messagebox.showerror("Export failed", f"Could not save text:\n{error}")
            return
        self.status_var.set(f"Exported text: {Path(path).name}")

    def export_settings(self):
        path = filedialog.asksaveasfilename(
            title="Export settings",
            defaultextension=".json",
            filetypes=(("TTS settings", "*.json"), ("All files", "*.*")),
        )
        if not path:
            return
        profile = {
            "version": 1,
            "preset": self.preset_var.get(),
            "text": self.text_box.get("1.0", "end-1c"),
            "settings": self.get_settings(),
            "custom": {
                **self.custom_options,
                "voice": self.custom_voice,
            },
        }
        try:
            Path(path).write_text(
                json.dumps(profile, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError as error:
            messagebox.showerror("Export failed", f"Could not save settings:\n{error}")
            return
        self.status_var.set(f"Exported settings: {Path(path).name}")

    def import_settings(self):
        path = filedialog.askopenfilename(
            title="Import settings",
            filetypes=(("TTS settings", "*.json"), ("All files", "*.*")),
        )
        if not path:
            return
        try:
            profile = json.loads(Path(path).read_text(encoding="utf-8"))
            validated = self.validate_profile(profile)
        except (OSError, UnicodeError, ValueError) as error:
            messagebox.showerror(
                "Import failed", f"Could not import settings:\n{error}"
            )
            return
        self.preset_var.set(validated["preset"])
        self.last_preset = validated["preset"]
        self.text_box.delete("1.0", tk.END)
        self.text_box.insert("1.0", validated["text"])
        self.custom_voice = validated["custom"]["voice"]
        self.custom_options = validated["custom"]
        for key, value in validated["settings"].items():
            self.scales[key].set(value)
        self.status_var.set(f"Imported settings: {Path(path).name}")

    def validate_profile(self, profile):
        if not isinstance(profile, dict) or type(profile.get("version")) is not int:
            raise ValueError("The file is not a supported TTS settings profile.")
        if profile["version"] != 1:
            raise ValueError(f"Unsupported settings version: {profile['version']}")
        preset = profile.get("preset")
        text = profile.get("text")
        settings = profile.get("settings")
        if (
            not isinstance(preset, str)
            or preset not in self.PRESET_DEFAULTS
            or not isinstance(text, str)
        ):
            raise ValueError("The profile has an invalid preset or text value.")
        if not isinstance(settings, dict):
            raise ValueError("The profile has no slider settings.")

        validated_settings = {}
        for key, (minimum, maximum) in self.SLIDER_LIMITS.items():
            value = settings.get(key)
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError(
                    f"{key} must be an integer from {minimum} to {maximum}."
                )
            validated_settings[key] = value

        custom_data = profile.get("custom", {})
        if not isinstance(custom_data, dict):
            raise ValueError("The profile contains invalid custom voice settings.")
        custom = self.DEFAULT_CUSTOM_OPTIONS.copy()
        custom.update(custom_data)
        if (
            not isinstance(custom["voice"], str)
            or not custom["voice"]
            or type(custom["capitals"]) is not int
            or not 0 <= custom["capitals"] <= 100
            or type(custom["line_length"]) is not int
            or not 0 <= custom["line_length"] <= 200
            or custom["punctuation_mode"] not in ("Default", "All", "Custom characters")
            or not isinstance(custom["punctuation_chars"], str)
            or type(custom["no_final_pause"]) is not bool
            or type(custom["ssml"]) is not bool
            or type(custom["ssml_break"]) is not int
            or not 1 <= custom["ssml_break"] <= 200
        ):
            raise ValueError("The profile contains invalid custom voice settings.")
        if (
            custom["punctuation_mode"] == "Custom characters"
            and not custom["punctuation_chars"]
        ):
            raise ValueError("Custom punctuation mode requires punctuation characters.")
        validated_custom = {key: custom[key] for key in self.DEFAULT_CUSTOM_OPTIONS}
        return {
            "preset": preset,
            "text": text,
            "settings": validated_settings,
            "custom": validated_custom,
        }

    def export_audio(self):
        text = self.text_box.get("1.0", tk.END).strip()
        if not text:
            messagebox.showinfo("No text", "Enter text before exporting audio.")
            return
        path = filedialog.asksaveasfilename(
            title="Export speech audio",
            defaultextension=".wav",
            filetypes=(("WAV audio", "*.wav"),),
        )
        if not path:
            return
        preset = self.preset_var.get()
        if not self.check_engine(preset):
            return
        settings = self.get_settings()
        self.playback_requested = False
        self.start_background_task(
            lambda: self.synthesize(text, preset, settings, path),
            "Exporting WAV...",
            f"Exported WAV: {Path(path).name}",
        )


if __name__ == "__main__":
    root = tk.Tk()
    app = RetroSpeechApp(root)
    root.mainloop()
