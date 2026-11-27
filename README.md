# MangaGlance

**Traductor flotante de baja latencia para leer manga en inglés en Windows**, diseñado para traducir palabras, *phrasal verbs* o globos de diálogo completos sin salir del lector ni perder el foco de la ventana.

Combina captura ultrarrápida consciente de DPI, OCR local con localización exacta de palabra (**RapidOCR**), traducción contextual con **Google Gemini** y guardado en un toque hacia **Anki** mediante **AnkiConnect**.

---

## Características principales

- **Dos gestos naturales sobre cualquier ventana** (modificador configurable: `Alt`, `Ctrl` o `Shift`):
  - **`Alt + Arrastrar`**: dibuja un recuadro translúcido *click-through* (~60 FPS) para capturar y traducir una expresión, frase o globo completo.
  - **`Alt + Clic rápido`**: captura un recorte centrado en el cursor (`320×160` px por defecto), detecta automáticamente la palabra exacta bajo el puntero y la traduce usando el resto del globo como contexto.
- **Dos modos de operación intercambiables al vuelo**:
  - **Modo Híbrido (`hybrid`, por defecto)**: extrae el texto localmente con **RapidOCR + ONNX Runtime** en CPU y envía solo texto a Gemini (`gemini-3.5-flash-lite`), minimizando latencia y consumo de tokens.
  - **Modo Visión Directa (`vision`)**: comprime el recorte en memoria a WebP/JPEG y lo envía directamente a Gemini Vision (`gemini-3.8-flash`), ideal para onomatopeyas (SFX), fuentes decorativas o texto inclinado.
  - **Fallback automático a Visión**: si el modo híbrido no detecta texto legible, reintenta automáticamente con Gemini Vision (`AUTO_FALLBACK_VISION=true`).
- **Traducción contextual y caché en memoria**:
  - Esquema JSON estricto validado con **Pydantic** (`target_word`, `translation`, `context_note`).
  - Detecta *phrasal verbs*, modismos y jerga, añadiendo una nota contextual breve (≤ 75 caracteres) solo cuando aporta valor.
  - Cliente HTTP persistente (`google-genai`) y caché LRU en memoria (256 entradas) para respuestas instantáneas en palabras repetidas.
- **Interfaz flotante sin robo de foco (PySide6 + Win32)**:
  - Tooltip oscuro minimalista *always-on-top* que usa banderas Win32 (`WS_EX_NOACTIVATE` y `WS_EX_TOOLWINDOW`) para no robar el foco ni aparecer en `Alt+Tab`.
  - Soporte **Per-Monitor DPI Awareness V2** para alinear coordenadas físicas en monitores con escalado 125%/150%/200% y configuraciones multimonitor.
  - Icono en la bandeja del sistema para cambiar de modo, pausar/reanudar capturas o cerrar la aplicación.
- **Integración opcional con Anki (AnkiConnect)**:
  - Pulsa `S` mientras el tooltip está visible para guardar la palabra, la oración del globo con la palabra resaltada, su traducción y la nota de contexto directamente en tu mazo de Anki.

---

## Arquitectura y flujo de procesamiento

```mermaid
flowchart TD
    A["Gesto global (pynput + Win32 GetAsyncKeyState)"] --> B["SignalBridge (Qt thread-safe)"]
    B --> C{"¿Arrastre >= 12x12 px?"}
    C -- Sí --> D["SelectionOverlay (PySide6 click-through) -> capture_box()"]
    C -- No --> E["capture_around() centrado en cursor"]
    D --> F["ScreenCapturer (mss + Pillow, DPI V2)"]
    E --> F
    F --> G{"Modo activo"}
    G -- hybrid --> H["LocalOCREngine (RapidOCR + ONNX)"]
    H --> I{"¿Texto detectado?"}
    I -- Sí --> J["MangaTranslator: translate_text / translate_selection (LRU + Gemini)"]
    I -- "No + AUTO_FALLBACK_VISION" --> K["encode_for_vision (WebP/JPEG + marcas de borde)"]
    G -- vision --> K
    K --> L["MangaTranslator: translate_image / translate_image_box (Gemini Vision)"]
    J --> M["MangaTooltip (PySide6 sin foco)"]
    L --> M
    M -- "Tecla S" --> N["AnkiSyncClient -> AnkiConnect (localhost:8765)"]
```

### Detalles técnicos destacados

1. **Sin autocaptura**: al soltar el recuadro de selección, el overlay se oculta y se espera ~25 ms antes de invocar `mss`; la píldora de carga (`Leyendo...`) se muestra únicamente después de capturar los píxeles.
2. **Cancelación por secuencia**: cada solicitud incrementa un contador secuencial (`_request_seq`). Si realizas una nueva consulta antes de que termine la anterior, la respuesta obsoleta se descarta automáticamente.
3. **Localización precisa en modo híbrido**: RapidOCR devuelve polígonos a nivel de línea; `ocr_engine.py` aplica interpolación bilineal por índice de carácter para estimar el bounding box de cada palabra y seleccionar la más cercana al cursor, además de unir palabras partidas con guion al final de línea (`SOME-\nTHING` → `SOMETHING`).
4. **Precisión en modo visión**: en capturas de clic rápido, `encode_for_vision` dibuja marcas rojas de 6 px únicamente en los cuatro bordes externos (sin tapar el texto) alineadas con el cursor para guiar al modelo multimodal.

---

## Requisitos

- **Sistema operativo**: Windows 10 o Windows 11 (utiliza APIs Win32 para DPI Awareness, estado real de teclas modificadoras y ventanas sin activación).
- **Python**: 3.11 o superior (probado con Python 3.13).
- **Clave API de Google Gemini**: obtenible en [Google AI Studio](https://aistudio.google.com/apikey).
- **Opcional (para tarjetas)**: [Anki](https://apps.ankiweb.net/) de escritorio + complemento **AnkiConnect** (código `2055492159`).

---

## Instalación y puesta en marcha

1. **Clonar el repositorio y entrar al directorio**:
   ```powershell
   git clone https://github.com/eversonLeandro/MangaGlance.git
   cd MangaGlance
   ```

2. **Crear y activar el entorno virtual**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. **Instalar dependencias**:
   ```powershell
   pip install -r requirements.txt
   ```

4. **Configurar variables de entorno**:
   ```powershell
   Copy-Item .env.example .env
   ```
   Abre `.env` y asigna tu clave real en `GEMINI_API_KEY`.

5. **Ejecutar MangaGlance**:
   ```powershell
   python main.py
   ```
   > **Consejo**: si deseas ejecutarlo en segundo plano sin ventana de consola, puedes iniciarlo con `.\.venv\Scripts\pythonw.exe main.py`.

Al iniciar en modo `hybrid`, MangaGlance precarga en segundo plano los modelos ONNX de RapidOCR para eliminar el arranque en frío en la primera consulta.

---

## Uso y controles

| Acción / Atajo | Efecto |
| --- | --- |
| **`Alt + Arrastrar`** (botón izquierdo) | Dibuja un recuadro sobre una palabra, expresión o globo completo y lo traduce al soltar. |
| **`Alt + Clic izquierdo`** (rápido) | Captura el área alrededor del cursor y traduce la palabra exacta bajo el puntero en contexto. |
| **`S`** (con el tooltip visible) | Guarda la traducción actual como tarjeta en Anki (sin `Ctrl` ni `Alt` presionados). |
| **`Esc`** | Cancela un recuadro en curso o cierra el tooltip abierto. |
| **Mover el mouse** (> 20 px) o **hacer clic** | Cierra el tooltip automáticamente para no estorbar la lectura. |
| **Clic derecho en icono `M` (bandeja)** | Permite alternar entre *Modo Híbrido* y *Modo Visión Directa*, pausar/reanudar capturas o salir. |
| **`Ctrl + C`** (en consola) | Detiene listeners, hilos y cierra la aplicación limpiamente. |

*(El modificador `Alt` y la tecla `S` pueden personalizarse mediante `TRIGGER_MODIFIER` y `ANKI_HOTKEY` en `.env`.)*

---

## Configuración (`.env`)

Todas las opciones se leen desde `.env` al arrancar (ver plantilla en [`.env.example`](.env.example)):

| Variable | Por defecto | Valores / Formato | Descripción |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | *(obligatoria)* | Clave de Google AI Studio | Credencial para llamadas a la API de Gemini. |
| `OCR_MODE` | `hybrid` | `hybrid` \| `vision` | Modo inicial de extracción y traducción. |
| `AUTO_FALLBACK_VISION` | `true` | `true` \| `false` | Si `hybrid` no detecta texto, reintenta automáticamente con Gemini Vision. |
| `GEMINI_HYBRID_MODEL` | `gemini-3.5-flash-lite` | ID de modelo Gemini | Modelo rápido usado para traducciones de texto en modo híbrido. |
| `GEMINI_VISION_MODEL` | `gemini-3.8-flash` | ID de modelo Gemini | Modelo multimodal usado en modo visión directa y fallback. |
| `TARGET_LANGUAGE` | `español` | Nombre de idioma | Idioma destino para las traducciones. |
| `CAPTURE_WIDTH` | `320` | Entero (`64`–`1920`) | Ancho en píxeles físicos del recorte en modo clic rápido. |
| `CAPTURE_HEIGHT` | `160` | Entero (`64`–`1080`) | Alto en píxeles físicos del recorte en modo clic rápido. |
| `VISION_IMAGE_FORMAT` | `WEBP` | `WEBP` \| `JPEG` | Formato de compresión en memoria para modo visión. |
| `VISION_IMAGE_QUALITY` | `80` | Entero (`1`–`100`) | Calidad de compresión de imagen enviada a Gemini Vision. |
| `TRIGGER_MODIFIER` | `alt` | `alt` \| `ctrl` \| `shift` | Tecla modificadora para el gesto de captura. |
| `AUTO_DISMISS_MS` | `0` | Milisegundos (`>= 0`) | `0` mantiene el tooltip hasta mover el mouse, hacer clic o pulsar `Esc`. Si es `> 0`, añade tiempo proporcional para traducciones largas (máximo 9000 ms). |
| `DISMISS_RADIUS_PX` | `20` | Entero (`>= 6`) | Distancia en píxeles lógicos que debe moverse el cursor para cerrar el tooltip. |
| `SHOW_LOADING_INDICATOR` | `true` | `true` \| `false` | Muestra la píldora `Leyendo...` inmediatamente después de capturar. |
| `ANKI_ENABLED` | `true` | `true` \| `false` | Habilita o deshabilita el guardado rápido en Anki. |
| `ANKI_CONNECT_URL` | `http://localhost:8765` | URL HTTP | Endpoint local de AnkiConnect. |
| `ANKI_DECK` | `MangaGlance` | Nombre del mazo | Mazo destino (se crea automáticamente si no existe). |
| `ANKI_MODEL` | `Basic` | Nombre del tipo de nota | Tipo de nota en Anki (debe incluir los campos `Front` y `Back`). |
| `ANKI_TAGS` | `mangaglance,manga,english` | Lista separada por comas | Etiquetas añadidas a cada tarjeta creada. |
| `ANKI_HOTKEY` | `s` | 1 carácter | Tecla para enviar la tarjeta actual a Anki. |

---

## Integración con Anki (AnkiConnect)

1. Abre **Anki** en tu PC.
2. Ve a **Herramientas → Complementos → Obtener complementos...** e instala el código **`2055492159`** (AnkiConnect).
3. Reinicia Anki y déjalo abierto en segundo plano mientras lees manga.
4. Cuando aparezca un tooltip de MangaGlance, pulsa `S`:
   - **Anverso (`Front`)**: palabra o expresión detectada + oración del globo con el término objetivo resaltado en negrita y subrayado.
   - **Reverso (`Back`)**: traducción contextual + nota idiomática (si existe).
   - **Control de duplicados**: evita tarjetas repetidas dentro del mismo mazo (`duplicateScope: "deck"`).
   - **Indicadores visuales en el tooltip**: `✓ Guardado en '<mazo>'`, `• Ya existe en Anki` o `✕ Anki no está abierto`.

---

## Estructura del proyecto

```text
MangaGlance/
├── main.py            # Punto de entrada, configuración (.env), hooks globales y orquestador
├── capture.py         # DPI Awareness V2 en Windows, captura mss multimonitor y compresión WebP/JPEG
├── ocr_engine.py      # Motor RapidOCR local, interpolación de palabras y reconstrucción de globos
├── translator.py      # Cliente Google Gemini (híbrido y visión), esquema Pydantic y caché LRU
├── overlay.py         # Recuadro click-through, tooltip flotante sin foco y menú de bandeja (PySide6)
├── anki_sync.py       # Cliente HTTP para AnkiConnect v6 con formateo HTML y detección de duplicados
├── requirements.txt   # Dependencias de Python
├── .env.example       # Plantilla de configuración documentada
└── README.md          # Documentación del proyecto
```

---

## Solución de problemas

- **`Falta GEMINI_API_KEY`**: asegúrate de haber copiado `.env.example` a `.env` y reemplazado `tu_api_key_aqui` por tu clave real de Google AI Studio.
- **Error de modelo no disponible en Gemini**: los nombres por defecto (`gemini-3.5-flash-lite` y `gemini-3.8-flash`) pueden actualizarse según los modelos habilitados en tu cuenta editando `GEMINI_HYBRID_MODEL` y `GEMINI_VISION_MODEL` en `.env`.
- **Texto estilizado o SFX no reconocido en modo híbrido**: confirma que `AUTO_FALLBACK_VISION=true` esté activo o cambia manualmente a **Modo Visión Directa** desde el icono de la bandeja del sistema.
- **No responde el gesto sobre un lector específico**: si el lector de manga se ejecuta como Administrador, Windows restringe los hooks globales desde procesos sin privilegios; ejecuta MangaGlance con el mismo nivel de privilegios o ejecuta el lector de forma normal.
- **`Anki no está abierto` o timeout al pulsar `S`**: verifica que Anki esté abierto, que AnkiConnect (`2055492159`) esté activo y que `ANKI_CONNECT_URL` coincida con el puerto configurado (`http://localhost:8765`).
