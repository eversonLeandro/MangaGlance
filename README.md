# MangaGlance

![Windows 10/11](https://img.shields.io/badge/Windows-10%20%2F%2011-0078D6?style=flat-square&logo=windows)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![PySide6](https://img.shields.io/badge/UI-PySide6-41CD52?style=flat-square&logo=qt&logoColor=white)
![Google Gemini](https://img.shields.io/badge/AI-Google%20Gemini-6366F1?style=flat-square)

A lightweight, low-latency floating translator for reading English manga on **Windows 10/11** without breaking your reading flow.

Hover over a word or drag a box over an entire speech bubble to get an instant contextual translation — **without switching windows, stealing focus, or triggering accidental clicks/back-navigation in your browser**.

---

## Features

- **Effortless one-gesture translation over any app:**
  - **Hold & Drag:** draw a translucent box over a phrase or full speech bubble to translate all of it.
  - **Quick Click:** instantly translate the exact word under your cursor using the surrounding bubble as context.
- **Customizable mouse shortcut (one-hand friendly):**
  - Bind the translate action to **`Mouse 4`** (side back button), **`Mouse 5`**, **`Mouse 3`**, or **`Modifier + Mouse Click`** (default: `Alt + Left Click`) straight from the system tray.
  - While MangaGlance is active, **`Mouse 4/5` won't trigger Back/Forward** in your browser and dragging won't grab background images. Pause from the tray anytime to restore normal button behavior.
- **Fast & accurate:** uses local **RapidOCR** + **Google Gemini** (*Hybrid* mode by default) and automatically falls back to **Gemini Vision** for stylized fonts or SFX.
- **Zero interruptions:** passive dark tooltip stays visible while you read and disappears the moment you move your mouse. Runs as a single background instance in the system tray.
- **One-key Anki export *(optional)*:** press **`S`** while a translation is visible to save the word, translation, and bubble sentence to Anki.

---

## Quick Start

**Requirements:** Windows 10/11, Python 3.11+, and a [Google AI Studio](https://aistudio.google.com/apikey) API key.

```powershell
git clone https://github.com/eversonLeandro/MangaGlance.git
cd MangaGlance

python -m venv .venv
.\.venv\Scripts\Activate.ps1   # In CMD use: .venv\Scripts\activate.bat

pip install -r requirements.txt
Copy-Item .env.example .env    # In CMD use: copy .env.example .env
```

Open `.env` and paste your `GEMINI_API_KEY` *(or launch directly and paste it in the tray settings window)*:

```powershell
python src/main.py
```

> **Tip:** Run without a console window using `.\.venv\Scripts\pythonw.exe src\main.py`, or build a standalone portable executable (`dist\MangaGlance\MangaGlance.exe`) with:
> ```powershell
> powershell -ExecutionPolicy Bypass -File .\scripts\build_exe.ps1
> ```

---

## Controls

| Action | What it does |
| --- | --- |
| **Translate shortcut + Drag** *(default `Alt + Left Click`, or `Mouse 4`)* | Captures and translates all text inside the box you draw. |
| **Translate shortcut (Quick Click)** | Translates the exact word under your cursor in context. |
| **Move mouse / Click / `Esc`** | Dismisses the tooltip (or cancels an active box selection). |
| **`S`** *(while tooltip is visible)* | Saves the current word & context sentence to Anki *(optional)*. |
| **Double-click `M` tray icon** *(or Right-click → Shortcut)* | Opens the compact shortcut picker to bind `Mouse 4/5/3` or `Modifier + Click`. |
| **Right-click `M` tray icon** | Switch between *Hybrid* and *Vision* mode, pause/resume, or quit. |

---

## Save Vocabulary to Anki *(Optional)*

1. In Anki, install the **AnkiConnect** add-on (code **`2055492159`**) and restart Anki.
2. Keep Anki open in the background while reading.
3. Press **`S`** whenever a translation tooltip is visible to add the card to the `MangaGlance` deck (duplicates are skipped automatically).

If you don't use Anki, set `ANKI_ENABLED=false` in `.env` to hide the prompt.

---

<details>
<summary><strong>Advanced configuration (.env) & project structure</strong></summary>

### Environment variables in `.env` (see [`.env.example`](.env.example))

| Variable | Default | Description |
| --- | --- | --- |
| `GEMINI_API_KEY` | *(required)* | Google AI Studio API key. |
| `OCR_MODE` | `hybrid` | `hybrid` (local RapidOCR + text) or `vision` (direct image). |
| `AUTO_FALLBACK_VISION` | `true` | Automatically retries with Gemini Vision if local OCR finds no text. |
| `GEMINI_HYBRID_MODEL` | `gemini-3.5-flash-lite` | Fast text model used in Hybrid mode. |
| `GEMINI_VISION_MODEL` | `gemini-3.8-flash` | Multimodal model used in Direct Vision / fallback mode. |
| `TARGET_LANGUAGE` | `español` | Target translation language. |
| `TRIGGER_MODIFIER` | `alt` | Default modifier (`alt`, `ctrl`, or `shift`) when no custom mouse shortcut is saved in `settings.json`. |
| `AUTO_DISMISS_MS` | `0` | `0` keeps the tooltip open until you move the mouse; `> 0` adds an auto-hide timer. |
| `DISMISS_RADIUS_PX` | `20` | Mouse movement threshold (px) to dismiss the tooltip. |
| `ANKI_ENABLED` / `ANKI_DECK` | `true` / `MangaGlance` | Enables AnkiConnect and sets the destination deck. |

### Project structure

```text
MangaGlance/
├── src/
│   ├── main.py            # Global Win32 hooks, single-instance guard, and orchestrator
│   ├── shortcut_config.py # Mouse shortcut validation, settings.json & .env persistence
│   ├── capture.py         # Fast DPI-aware multi-monitor screen capture (mss)
│   ├── ocr_engine.py      # Local RapidOCR engine and cursor-to-word localization
│   ├── translator.py      # Google Gemini client (Hybrid/Vision), JSON schema & LRU cache
│   ├── overlay.py         # Selection box, passive tooltip, shortcut/API dialog & tray icon
│   └── anki_sync.py       # Optional AnkiConnect integration
├── assets/
│   └── mangaglance.ico    # Application icon
├── scripts/
│   └── build_exe.ps1      # PyInstaller script to build portable MangaGlance.exe
├── .env.example           # Configuration template
├── requirements.txt       # Python dependencies
└── README.md
```

</details>

<details>
<summary><strong>Troubleshooting</strong></summary>

- **Model not available error:** Update `GEMINI_HYBRID_MODEL` or `GEMINI_VISION_MODEL` in `.env` to an active model available on your Google AI Studio account.
- **Stylized text or SFX not recognized in Hybrid mode:** Switch temporarily to **Direct Vision Mode** from the `M` tray icon (or ensure `AUTO_FALLBACK_VISION=true`).
- **Mouse 4/5 still navigates Back/Forward:** Make sure your mouse vendor software (Logi Options+, G HUB, Synapse) keeps the side button set to standard **Back / Forward (`Mouse 4 / 5`)** rather than a custom keyboard macro.
- **Shortcut doesn't work over a specific reader:** If your manga reader runs as Administrator, Windows (UIPI) blocks hooks from non-elevated apps — run both at the same privilege level.
- **`Anki is not open`:** Make sure Anki is running with AnkiConnect (`2055492159`) listening on `http://localhost:8765`.

</details>
