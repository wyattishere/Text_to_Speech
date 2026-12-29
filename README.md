# Type To Speech

A lightweight, retro-inspired desktop Text-to-Speech (TTS) application for Windows built with Python and Tkinter. Powered by **eSpeak NG** and **Windows Speech Synthesis**, Type To Speech lets you synthesize classic robotic voices alongside modern Windows voices, tweak vocal cadence, apply real-time audio effects, follow along with live word-by-word highlighting, and export your creations to WAV files.

---

## Features

* **Classic & Modern Voice Presets:** Choose from built-in presets including *Stephen Hawking (DECtalk)*, *Speak & Spell (80s Toy)*, *Eerie Monotone Ghost*, *HAL 9000 (Slow & Deep)*, classic male/female eSpeak voices, or your system's installed **Modern Windows voice** (Neural/Natural/SAPI).
* **Deep Custom Voice Controls:** Select **Custom** from the preset dropdown to unlock every eSpeak voice variant (`en-us+m1` through `f5`, `klatt`, etc.), capital letter announcements, clause line lengths, punctuation reading rules, and final pause behavior.
* **Granular Vocal Sliders:** Fine-tune **Pitch** (0–99), **Speed** (80–260 words/min), **Inflection** (0–99), **Volume** (0–100%), and **Word Gap** (0–500 ms).
* **Live Audio Effects:**
  * **Distort:** Toggle bit-crushed, sample-and-hold audio corruption in real time without losing your playback position.
  * **Freeze:** Loop a stuttered audio frame at the current timestamp and resume seamlessly.
* **Synchronized Word Highlighting:** Highlights each word in the text box as it is spoken so you can easily follow along.
* **SSML Markup Support:** Enable SSML mode in Custom settings to control pauses (`<break/>`), emphasis, rate, pitch, character spelling (`<say-as>`), and pronunciation aliases (`<sub>`), complete with a built-in **SSML Cheat Sheet** and a clean **Speech Reading View** window.
* **Import & Export Tools:** Save generated speech directly as uncompressed `.wav` audio, load or save `.txt` scripts, and export/import full voice profiles as `.json` files.

---

## Installation

1. Go to the **Releases** page on this repository and download `TypeToSpeech-Setup.exe`.
2. Run the installer and follow the setup prompts (eSpeak NG is bundled automatically—no separate setup required).
3. Launch **Type To Speech** from your Desktop or Start Menu.

---

## How to Use

### 1. Selecting a Voice Preset
Use the **Voice preset** dropdown at the top of the window to choose the vocal engine and character style:
* **Retro & Character Voices (eSpeak NG):**
  * *Stephen Hawking (DECtalk)* – Classic synthesized cadence (`en-us+m3`, low pitch, flat inflection).
  * *Speak & Spell (80s Toy)* – Buzzy Klatt-style synthesizer voice (`en-us+klatt`).
  * *Eerie Monotone Ghost* – Deep, slow, zero-inflection delivery (`en-us+m1`).
  * *HAL 9000 (Slow & Deep)* – Measured, calm, low-pitched delivery (`en-us+m2`).
  * *Classic Male / Warm Male / Clear Female / Bright Female* – Standard eSpeak NG vocal profiles.
* **Modern (Windows voice):** Switches from eSpeak NG to your system's built-in Windows Speech Synthesis engine, automatically prioritizing installed Neural/Natural voices before falling back to standard SAPI voices.
* **Custom:** Opens the **Custom voice and cadence** configuration window for granular control over eSpeak NG's engine flags (see *Section 4* below).

---

### 2. Entering & Managing Text
* **Typing Directly:** Type or paste your script into the main **Text** editor. Undo (`Ctrl+Z`) and word-wrapping are enabled automatically.
* **Importing Scripts (`Import text`):** Load any UTF-8 encoded `.txt` file directly into the editor, replacing the current text.
* **Exporting Scripts (`Export text`):** Save the current contents of the text editor to a `.txt` file for backup or external editing.

---

### 3. Adjusting Vocal Controls
Use the five real-time sliders under **Speech controls** to shape how the voice sounds before clicking **Speak** or **Export WAV**:
* **Pitch (`0–99`):** Controls the baseline vocal frequency (lower values sound deeper; higher values sound brighter).
* **Speed (`80–260 words/min`):** Adjusts the speaking rate in words per minute.
* **Inflection (`0–99`):** Sets the pitch range/expressiveness (`0` produces a completely flat robotic monotone; higher values add natural vocal rise and fall).
* **Volume (`0–100%`):** Scales the output amplitude of the generated speech.
* **Word gap (`0–50` in `10 ms` units):** Inserts extra silence between words (e.g., setting this to `20` adds a `200 ms` pause between every word).

---

### 4. Using Custom Voice & SSML Settings
Selecting **Custom** from the **Voice preset** dropdown opens an advanced configuration dialog:
* **eSpeak voice variant:** Choose from every voice variant detected on your bundled eSpeak NG installation (e.g., `en-us+m1`–`m7`, `en-us+f1`–`f5`, `klatt`, etc.).
* **Tone and timing sliders:** Syncs directly with the main window's sliders, plus adds **SSML break multiplier (`1–200%`)** to scale the duration of `<break>` tags in SSML mode.
* **Capital mode (`-k`, `0–100`):** Controls how eSpeak announces capital letters (`0` = off, `1` = click/sound, `2` = speaks the word *"capital"*, `3+` = raises pitch on capitalized words).
* **Clause line length (`0–200`):** Sets the character threshold for automatic clause breaks (`0` uses eSpeak's automatic punctuation detection).
* **Punctuation (`Default` / `All` / `Custom characters`):** Choose whether punctuation is handled normally, spoken aloud (`All`), or spoken only for the specific symbols you enter into the text field below the dropdown.
* **Omit final sentence pause:** Removes the trailing pause at the end of the utterance—useful when chaining audio clips together seamlessly.
* **Treat input as SSML/markup:** Enables Speech Synthesis Markup Language parsing so you can embed tags like `<break time="500ms"/>`, `<emphasis>`, `<say-as>`, `<prosody>`, and `<sub>`.
  * Checking this box prompts you to open the built-in **SSML basics cheat sheet** with copy-ready syntax examples.
  * When speaking with SSML enabled, a separate **Speech reading view** window opens automatically to display the clean, tag-free text with live word highlighting while your raw markup remains intact in the main editor.

---

### 5. Playback, Live Word Highlighting & Real-Time Effects
* **Speak:** Synthesizes your text and begins playback immediately. As the audio plays, each spoken word is highlighted in yellow inside the editor (or in the **Speech reading view** window when using SSML). *Note: Editing the text mid-playback automatically clears the highlight so it never drifts out of sync.*
* **Distort (`Distort` / `Distort: ON`):** Toggles a real-time, sample-and-hold bit-crushed audio effect on and off mid-sentence without losing your current playback position.
* **Freeze (`Freeze` / `Resume`):** Captures a `250 ms` slice of audio at your exact playback timestamp and loops it continuously like a stuck buffer. Clicking **Resume** seamlessly continues playback from the exact point where you froze it (and preserves whether **Distort** was active).
* **Stop:** Immediately halts synthesis or active playback and resets all effect toggles.

---

### 6. Exporting Audio & Saving Voice Profiles
* **Export WAV:** Renders your current text and vocal settings directly to an uncompressed **16-bit PCM `.wav`** audio file without needing to play it back first.
* **Export settings:** Saves a `.json` profile containing your active voice preset, all five slider values, your custom eSpeak/SSML options, and your current text script.
* **Import settings:** Loads and validates a saved `.json` profile, instantly restoring your exact voice configuration and text so you can share custom character voices or pick up where you left off.


## System Requirements

* **OS:** Windows 10 or Windows 11
