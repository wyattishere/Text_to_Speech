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

1. **Pick a Voice:** Select a preset from the **Voice preset** dropdown at the top, or choose **Custom** to configure eSpeak voice variants, punctuation rules, and SSML markup.
2. **Enter Your Text:** Type directly into the **Text** box or click **Import text** to load an existing `.txt` file.
3. **Adjust the Controls:** Use the sliders to set your preferred **Pitch**, **Speed**, **Inflection**, **Volume**, and **Word gap**.
4. **Play & Apply Effects:** Click **Speak** to hear your text with live word highlighting. While audio is playing, use **Distort**, **Freeze**, or **Stop** to manipulate playback on the fly.
5. **Save Your Work:**
   * Click **Export WAV** to render and save the speech as a `.wav` audio file.
   * Click **Export settings** to save your current voice preset, sliders, and text as a `.json` profile (or **Import settings** to reload one).
   * Click **Export text** to save your script as a `.txt` file.

---

## System Requirements

* **OS:** Windows 10 or Windows 11
