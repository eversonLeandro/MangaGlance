# MangaGlance

Traductor flotante ultrarrápido para leer manga en inglés en **Windows 10/11** sin perder el ritmo de lectura.

Coloca el cursor sobre una palabra o selecciona un globo completo y obtén la traducción contextual al español al instante, **sin cambiar de ventana ni robar el foco** de tu navegador o lector.

---

## ¿Qué hace?

- **Dos gestos simples sobre cualquier app:**
  - **`Alt + Arrastrar`**: selecciona un recuadro sobre una frase o globo de diálogo completo.
  - **`Alt + Clic rápido`**: traduce al vuelo la palabra exacta bajo el cursor usando el globo como contexto.
- **Rápido y preciso:** usa **RapidOCR** local + **Google Gemini** (modo *Híbrido* por defecto) y cambia automáticamente a **Gemini Vision** cuando encuentra fuentes difíciles o efectos de sonido (SFX).
- **Cero interrupciones:** el tooltip aparece sobre tu lector, no roba foco, se queda visible mientras lees y desaparece en cuanto mueves el mouse.
- **Anki en 1 tecla (opcional):** pulsa **`S`** mientras ves la traducción para guardar la palabra y su contexto en tu mazo de Anki.

---

## Instalación rápida

**Necesitas:** Windows 10/11, Python 3.11+ y una clave gratuita de [Google AI Studio](https://aistudio.google.com/apikey).

```powershell
git clone https://github.com/eversonLeandro/MangaGlance.git
cd MangaGlance

python -m venv .venv
.\.venv\Scripts\Activate.ps1   # En CMD usa: .venv\Scripts\activate.bat

pip install -r requirements.txt
Copy-Item .env.example .env    # En CMD usa: copy .env.example .env
```

Abre `.env`, pega tu `GEMINI_API_KEY` y ejecútalo:

```powershell
python main.py
```

> **Tip:** para correrlo en segundo plano sin ventana de consola usa `.\.venv\Scripts\pythonw.exe main.py`.

---

## Controles

| Acción | Qué hace |
| --- | --- |
| **`Alt + Arrastrar`** | Traduce todo el texto dentro del recuadro que dibujes. |
| **`Alt + Clic izquierdo`** | Traduce la palabra exacta bajo el cursor en contexto. |
| **Mover el mouse / Clic / `Esc`** | Cierra el tooltip (o cancela un recuadro en curso). |
| **`S`** *(tooltip visible)* | Guarda la palabra en Anki (opcional). |
| **Clic derecho en icono `M` (bandeja)** | Cambia entre modo *Híbrido* y *Visión*, pausa o cierra la app. |

---

## Guardar vocabulario en Anki *(opcional)*

1. Instala el complemento **AnkiConnect** en Anki (código **`2055492159`**) y reinicia Anki.
2. Deja Anki abierto mientras lees.
3. Pulsa **`S`** cuando aparezca una traducción: se guardará en el mazo `MangaGlance` (evitando duplicados).

Si no usas Anki, puedes ocultar el aviso poniendo `ANKI_ENABLED=false` en `.env`.

---

<details>
<summary><strong>Configuración avanzada (.env) y estructura del proyecto</strong></summary>

### Variables principales en `.env` (ver [`.env.example`](.env.example))

| Variable | Por defecto | Descripción |
| --- | --- | --- |
| `GEMINI_API_KEY` | *(obligatoria)* | Clave de Google AI Studio. |
| `OCR_MODE` | `hybrid` | `hybrid` (OCR local + texto) o `vision` (imagen directa). |
| `AUTO_FALLBACK_VISION` | `true` | Reintenta con Vision si el OCR local no detecta texto. |
| `GEMINI_HYBRID_MODEL` | `gemini-3.5-flash-lite` | Modelo para modo híbrido. |
| `GEMINI_VISION_MODEL` | `gemini-3.8-flash` | Modelo para modo visión / fallback. |
| `TARGET_LANGUAGE` | `español` | Idioma destino de la traducción. |
| `TRIGGER_MODIFIER` | `alt` | Modificador del gesto (`alt`, `ctrl` o `shift`). |
| `AUTO_DISMISS_MS` | `0` | `0` lo deja visible hasta mover el mouse; `> 0` añade temporizador. |
| `DISMISS_RADIUS_PX` | `20` | Distancia en px al mover el mouse para cerrar el tooltip. |
| `ANKI_ENABLED` / `ANKI_DECK` | `true` / `MangaGlance` | Activa AnkiConnect y define el mazo destino. |

### Archivos

```text
MangaGlance/
├── main.py          # Hooks globales, configuración y orquestador
├── capture.py       # Captura rápida multi-monitor con soporte DPI (mss)
├── ocr_engine.py    # RapidOCR local y localización de palabra bajo el cursor
├── translator.py    # Cliente Gemini (híbrido/visión), esquema JSON y caché LRU
├── overlay.py       # Recuadro de selección, tooltip sin foco e icono en bandeja
├── anki_sync.py     # Integración opcional con AnkiConnect
├── requirements.txt # Dependencias
└── .env.example     # Plantilla de configuración
```

</details>

<details>
<summary><strong>Solución de problemas comunes</strong></summary>

- **Error de modelo no disponible:** cambia `GEMINI_HYBRID_MODEL` o `GEMINI_VISION_MODEL` en `.env` por un modelo activo en tu cuenta de AI Studio.
- **No detecta texto decorativo o SFX:** cambia temporalmente a **Modo Visión Directa** desde el icono `M` en la bandeja del sistema.
- **El atajo no responde en un lector:** si tu lector se ejecuta como Administrador, inicia MangaGlance con los mismos permisos (o abre el lector sin privilegios elevados).
- **`Anki no está abierto`:** verifica que Anki esté abierto con AnkiConnect (`2055492159`) instalado en `http://localhost:8765`.

</details>
