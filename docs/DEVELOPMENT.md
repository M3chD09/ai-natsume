# Developer Guide — AI Natsume

> For end users, see the [README](../README.md). This guide covers architecture, project structure, packaging, API reference, and the system prompt system — everything needed to contribute or extend the project.

## Environment & Quick Commands

- **Python**: 3.12+ managed by [uv](https://docs.astral.sh/uv/)
- **Dev install**: `uv sync --group dev` (installs pytest / ruff / mypy / pyinstaller)
- **Run the app**: `uv run python run.py`
- **Run Python tests**: `uv run pytest`
- **Run frontend tests**: `npm test`
- **Lint**: `uv run ruff check`
- **Format**: `uv run ruff format .`
- **Type check**: `uv run mypy`

---

## Project Structure

```
natsume/
├── backend/           # FastAPI backend
│   ├── __main__.py    # CLI entry point (natsume command)
│   ├── main.py        # App assembly only: FastAPI app + middleware + include routers + lifespan + entry
│   ├── app_context.py # AppContext (DI container) + get_context / get_context_no_dep
│   ├── chat_service.py# Chat business layer: stream_chat() generator, 4-phase pipeline, tool registry
│   ├── routers/       # Thin APIRouter layer: chat / image / settings / memory / misc
│   ├── config.py      # Config management (YAML + env vars + Pydantic validation)
│   ├── settings.py    # Runtime settings management (settings.json + hot reload)
│   ├── preset.py      # Remote preset config: fetch / cache / fill-empty apply / restore builtin
│   ├── secrets.py     # OS credential-store wrapper for API keys/auth token
│   ├── security.py    # requires_auth + protect_remote_requests middleware + validate_upstream_url
│   ├── prompts.py     # System prompt assembly: read_prompt_file / get_active_personality
│   ├── system_prompt.py # Prompt mode single source: modes / labels / module assembly
│   ├── services.py    # Unified LLM/Image/TTS/Trigger build & rebuild entry
│   ├── launcher.py    # CLI launcher
│   ├── database.py    # SQLite chat history
│   ├── llm/           # LLM adapters (OpenAI / Google Gemini) + request tracker
│   ├── memory/        # Long-term memory: store / retriever / extractor / service / protocol
│   ├── tts/           # TTS adapter (OpenAI-compatible)
│   ├── image/         # Image generation + scene trigger management + persist + storage
│   └── tools.py       # Function Calling tool definitions + emotion single source of truth
├── frontend/          # Frontend (chat UI: Vue 3; mascot window: vanilla JS)
│   ├── index.html     # Chat UI entry (Vite page 1): vendored Live2D script tags + <div id="app"> mount
│   ├── mascot.html    # Mascot window entry (Vite page 2, vanilla)
│   ├── mascot.css     # Mascot window styles
│   ├── src/           # Vue 3 app (bundled by Vite)
│   │   ├── main.js    # Bootstrap: expressions → Live2DRenderer.configure → createApp → history/status
│   │   ├── App.vue    # Layout root: Live2DStage + ChatPanel + modals
│   │   ├── stores/    # reactive() singletons: chat.js / settings.js / ui.js
│   │   ├── utils/     # Pure frontend logic: speech text splitting + speech session state machine
│   │   └── components/
│   │       ├── Live2DStage.vue / EmoteBar.vue
│   │       ├── chat/  # ChatPanel / ChatToolbar / MessageList / MessageItem / InputArea / DrawDialog
│   │       ├── modals/  # SettingsModal (+ tabs/ / SetupWizardModal) / PersonalityModal / ImageViewer / ConfirmDialog
│   │       └── fields/  # Setting field components (TextField / ModelField / VoiceMapField / ...)
│   ├── js/            # Framework-agnostic ES modules kept vanilla
│   │   ├── api.js     # HTTP + SSE client
│   │   ├── live2d.js  # Live2D rendering (web / mascot dual-mode)
│   │   ├── toast.js   # Toast notifications
│   │   └── mascot-renderer.js  # Mascot entry logic
│   ├── css/           # Dark theme (global style.css, consumed by SFCs via the same classes)
│   └── public/        # Static assets (copied verbatim)
│       ├── favicon.ico
│       └── assets/live2d/ # Live2D model + PixiJS runtime libraries
├── desktop/           # Electron main process (only)
│   ├── main.js        # Main process (backend management + window management)
│   ├── preload.js     # IPC bridge
│   └── icon.ico       # App icon
├── package.json       # Single package.json / node_modules (Vite + Electron)
├── vite.config.mjs    # Vite config (MPA: index + mascot, /api proxy)
├── prompts/           # Prompt templates
│   ├── llm/           # Character personality settings (ja/zh) + modules/ + memory/ + prompt_modules.json
│   └── image/         # Image generation scene config
├── scripts/           # Build & test tools
│   ├── build.py       # One-click build script (PyInstaller + Electron)
│   ├── check_tool_support.py  # LLM tool-call support check
│   ├── helpers.py     # Helper functions
│   ├── moc3_inspect.py # Live2D moc3 binary structure inspector (research tool)
│   ├── test_emotion_tool_calls.py  # Emotion tool-call tests
│   └── test_image_tool_calls.py    # Image tool-call tests
├── natsume_packaged.py # PyInstaller packaging entry
├── backend.spec       # PyInstaller build spec
├── run.py             # Dev startup entry
├── tests/             # Python tests
└── frontend/tests/    # Node tests for speech logic and chat-store integration
```

---

## Architecture

### Backend (FastAPI)

- **Main entry**: `backend/main.py` — app assembly only (~183 lines): creates the FastAPI app, registers the `protect_remote_requests` middleware, `include_router`s the 5 APIRouters from `backend/routers/`, owns `lifespan` (init/shutdown), static mounting, and the `run()` entry. It re-exports `AppContext`/`get_context`/`ChatRequest` so tests keep importing from `backend.main`.
- **Chat business layer**: `backend/chat_service.py` — `stream_chat()` async generator (request_id dedup → 4-phase pipeline → save reply → memory extract → done/error/[DONE]; client aborts roll back the turn's messages in a separate task — see `rollback_turn()` / `Database.delete_messages_after()`), tool registry `TOOL_HANDLERS`, and the 4-phase functions:

```
user message → phase1_stream (text + tool_calls)
             → phase2_execute_tools (set_expression, generate_image)
             → phase3_regenerate_text (if first_pass empty)
             → phase4_generate_image (image_pending → image/image_error)
             → save_reply + done event + [DONE]
```

| Phase | Function                   | Role                                                                                                                                                        |
| ----- | -------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1     | `phase1_stream()`          | Stream LLM output, collect text and tool calls. A runtime error after partial output emits a retryable interruption and skips later phases plus persistence |
| 2     | `phase2_execute_tools()`   | Dispatch tool calls via the `TOOL_HANDLERS` registry                                                                                                        |
| 3     | `phase3_regenerate_text()` | Second LLM pass if tools consumed the first pass                                                                                                            |
| 4     | `phase4_generate_image()`  | Async image generation (120s timeout)                                                                                                                       |

- **Support modules split out of main.py**: `backend/app_context.py` (`AppContext` dataclass + `get_context`/`get_context_no_dep` DI), `backend/prompts.py` (`read_prompt_file`/`get_active_personality`), `backend/security.py` (`requires_auth`/`protect_remote_requests`/`validate_upstream_url`), `backend/image/persist.py` (`persist_image`/`save_image_and_record`).
- **Remote preset**: `backend/preset.py` — fetches shared LLM/image/TTS config from `config.preset.url` (`NATSUME_PRESET_URL`) at startup; caches to `<data_dir>/preset_cache.json` for offline fallback; fills empty identity fields only (user config always wins, Pydantic defaults are overridden when the section has no user key); shared keys are never persisted to `settings.json`/keyring so remote key rotation keeps working. Related endpoints: `POST /api/diagnostics/check` (in `routers/misc.py`, probes LLM/image/TTS connectivity) and `POST /api/settings/{section}/restore_preset` (in `routers/settings.py`, resets a section to builtin values and rebuilds the service).
- **SSE format**: `{"type": "text|done|error|image_pending|image|image_error|expression", "content": ...}`
- **Timeout**: LLM text streams (phase 1/3) are wrapped in `with_timeout` (120s, matching phase 4's image timeout) so a hung provider can't leave the UI stuck on "typing".

### Frontend (Vite + Vue 3)

The chat window is a Vue 3 app (Composition API, `<script setup>` SFCs, plain JS); the mascot window stays vanilla. Vite bundles both pages (root `package.json` + `vite.config.mjs`, `@vitejs/plugin-vue`). Dev: `npm run dev` (dev server + HMR); build: `npm run build` → `dist/frontend/`, served by the backend at `/`.

| Unit                             | Role                                                                                                                                                                                                                                                                                                                                                                                          |
| -------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/main.js`                    | Bootstrap — expressions fetch → `Live2DRenderer.configure()` → `createApp(App).mount('#app')` → loadHistory / status check (`checkStatus()` opens the setup wizard when LLM isn't configured)                                                                                                                                                                                                 |
| `src/App.vue`                    | Layout root — Live2DStage + ChatPanel + modals (incl. SetupWizardModal)                                                                                                                                                                                                                                                                                                                       |
| `src/stores/chat.js`             | Messages array, SSE streaming handlers, speech session wiring, TTS LRU cache (20 blob URLs), draw dialog & image viewer state                                                                                                                                                                                                                                                                 |
| `src/stores/settings.js`         | Settings form (JSON deep-clone of `currentData` as editable copy — not `structuredClone`, which throws DataCloneError on reactive Proxies; save deep-merges back preserving unshown fields), memory tab data, connection-status overview (`fetchStatus`/`normalizeStatus`) + config-source badges (`sources`) and `restorePreset()`, setup-wizard state + `openSetupWizard`/`saveSetupWizard` |
| `src/stores/ui.js`               | Promise-based `confirmBox()` dialog state, personality-modal visibility                                                                                                                                                                                                                                                                                                                       |
| `src/components/Live2DStage.vue` | Wraps `Live2DRenderer` (configure done in main.js; `init()` in onMounted; container/canvas IDs unchanged), embeds `EmoteBar` underneath                                                                                                                                                                                                                                                       |
| `src/components/chat/*`          | ChatPanel / ChatToolbar / MessageList (smart scroll) / MessageItem / InputArea / DrawDialog                                                                                                                                                                                                                                                                                                   |
| `src/components/modals/*`        | SettingsModal (5 tabs, all mounted with v-show; pinned top status+tabs over a scrollable form body) + tabs/LLM·Image·Tts·Logging·Memory, SetupWizardModal (3-step first-run LLM setup), PersonalityModal, ImageViewer, ConfirmDialog                                                                                                                                                          |
| `src/components/fields/*`        | Setting field components: FieldShell / TextField / SelectField / NumberField / CheckboxField / ModelField (fetch-models state machine) / PresetBanner (config-source banner + restore builtin) / SizeField / VoiceMapField / AdvancedSection (collapsible region)                                                                                                                             |
| `src/utils/speechSession.js`     | Pure speech-session state machine: sentence queueing, synthesis prefetch, replay, invalidation, and playing-state callbacks                                                                                                                                                                                                                                                                   |
| `src/utils/speechText.js`        | Pure sentence segmentation for streamed TTS, including CJK/English punctuation, newlines, and decimal handling                                                                                                                                                                                                                                                                                |
| `js/api.js`                      | `API` — HTTP + SSE client (framework-agnostic, kept vanilla)                                                                                                                                                                                                                                                                                                                                  |
| `js/live2d.js`                   | `Live2DRenderer` — PixiJS Live2D rendering, web/mascot dual-mode (kept vanilla)                                                                                                                                                                                                                                                                                                               |
| `js/toast.js`                    | `Toast`/`showToast` — toast notifications (kept vanilla)                                                                                                                                                                                                                                                                                                                                      |
| `js/mascot-renderer.js`          | Mascot entry: configure Live2DRenderer (mascot mode) + IPC events (vanilla page)                                                                                                                                                                                                                                                                                                              |

- Vendored Live2D libs (pixi v7 / live2dcubismcore / pixi-live2d-display) stay as classic `<script>` tags under `frontend/public/assets/live2d/`; the `window.process` shim remains inline.

- Emotion mapping: `EMOTE_MAP` in live2d.js (emotion id → exp3 filename, hardcoded) ↔ `emotionsConfig` in desktop/main.js, the latter populated dynamically by `loadEmotions()` from `GET /api/expressions` — not a hardcoded constant (unlike EMOTE_MAP).
- **Emotion single source of truth**: `GET /api/expressions` (driven by `EXPRESSIONS` in `backend/tools.py`), consumed by the desktop context menu, `EmoteBar.vue`, and the settings voice_map.
- Streaming: SSE chunks append to a reactive message's `content` string — Vue patches just that message's text node. Voice-enabled replies feed the same chunks into the speech session, so playback can start sentence-by-sentence while generation continues.
- Smart scroll: MessageList watches the last message's content and only follows when within 100px of the bottom.

### Desktop (Electron)

- `main.js` — Main process: backend subprocess management, window management, system tray (incl. a log-directory shortcut). Both windows load renderer pages over HTTP (dev: Vite dev server via `VITE_DEV_SERVER_URL`; production: backend URL).
- `preload.js` — IPC bridge exposing `window.mascotAPI`.
- Both windows are sandboxed (`sandbox: true`, contextIsolation, nodeIntegration:false); IPC surface is minimally exposed via `window.mascotAPI` in `preload.js`.
- Mascot window loads `/mascot.html` (from the backend / dev server); `mascot.html`/`mascot-renderer.js`/`mascot.css` live in `frontend/`.

---

## System Prompt System (templates + module assembly)

- **Single source of truth**: `backend/system_prompt.py` defines:
    - `SYSTEM_PROMPT_MODES` (mode list), `DEFAULT_SYSTEM_PROMPT_MODE` (default mode), `PROMPT_FILE_BY_MODE` (mode → template file), `MODE_LABELS` (display names)
    - Parenthetical description: `PAREN_OPTIONS` / `DEFAULT_PAREN`
    - Relationship stage: `PROMPT_STAGES` / `DEFAULT_STAGE` / `STAGE_LABELS`
- **Entry**: `get_active_personality()` in `backend/prompts.py` selects by the DB's `system_prompt_mode`, reads `system_prompt_paren` / `system_prompt_stage` from the DB, then calls `assemble_system_prompt()` to compose the full prompt.
- **Two modes**: `ja` (`prompts/llm/template_ja.md`), `zh` (`prompts/llm/template_zh.md`).
- **Template system**: `template_*.md` contain placeholders:
    - `{{STAGE_SECTION}}` (inserted after section 3, before section 5)
    - `{{PAREN_SECTION}}` (inside section 7)
    - `{{RELATION_RULE}}` (inside section 7, after PAREN)
    - `prompts/llm/prompt_modules.json` describes module file paths (relative to `prompts/`, all prefixed `llm/modules/`); module files live in `prompts/llm/modules/{paren,stage,relation}/`, split into ja/zh.
- **One relationship-stage option drives both the `stage` and `relation` modules** (order `crush → new_lovers → dating → long_term`, i.e. the frontend render order).
- **API**: `GET/PUT /api/system-prompt/mode`; GET mode returns `available`, `labels` plus `paren`/`stage`/`paren_options`/`paren_labels`/`stage_options`/`stage_labels`.
- **Frontend**: matching methods in `api.js` + `PersonalityModal.vue` (`frontend/src/components/modals/`). Mode radios are rendered dynamically from the API; the paren checkbox and stage select are v-model bound — options and labels all come from the API.
- Switching mode / parenthetical description / relationship stage clears chat history (to avoid context inconsistency).

### Editing prompts

- **Changing the default prompt language**: only edit `DEFAULT_SYSTEM_PROMPT_MODE` in `system_prompt.py`.
- **Adding a prompt mode**: add one entry each to `SYSTEM_PROMPT_MODES`, `PROMPT_FILE_BY_MODE`, `MODE_LABELS` in `system_prompt.py`, place the template file. The backend `available` list and frontend rendering pick it up automatically.
- **Note**: `_prompt_cache` (in `backend/prompts.py`) is a process-level cache; after editing templates/modules under `prompts/llm/`, restart the backend for changes to take effect.

---

## API Reference

| Method | Path                                     | Description                                                                           |
| ------ | ---------------------------------------- | ------------------------------------------------------------------------------------- |
| POST   | `/api/chat/stream`                       | SSE streaming chat                                                                    |
| POST   | `/api/tts`                               | Text-to-speech                                                                        |
| POST   | `/api/image/generate`                    | Custom image generation                                                               |
| POST   | `/api/image/generate/scene`              | Scene image generation                                                                |
| GET    | `/api/image/scenes`                      | List available scenes                                                                 |
| GET    | `/api/history`                           | Get chat history                                                                      |
| POST   | `/api/history/clear`                     | Clear chat history                                                                    |
| POST   | `/api/history/recall`                    | Delete the last user message ("stop & recall" during streaming)                       |
| GET    | `/api/status`                            | Service status (includes configured flags + `llm_source`/`image_source`/`tts_source`) |
| GET    | `/api/settings`                          | Get current config (API keys masked)                                                  |
| PUT    | `/api/settings`                          | Save runtime settings                                                                 |
| POST   | `/api/settings/{section}/restore_preset` | Reset a section (llm/image/tts) to builtin preset values                              |
| POST   | `/api/models/list`                       | Fetch model list from an OpenAI-compatible API                                        |
| POST   | `/api/diagnostics/check`                 | Probe LLM/image/TTS connectivity (per-service `{ok, code, hint}`)                     |
| GET    | `/api/images/{filename}`                 | Get a saved image                                                                     |
| GET    | `/api/settings/auto_image`               | Get auto-image config                                                                 |
| PUT    | `/api/settings/auto_image`               | Update auto-image config                                                              |
| GET    | `/api/system-prompt/mode`                | Get system prompt mode (incl. paren/stage settings)                                   |
| PUT    | `/api/system-prompt/mode`                | Set system prompt mode (incl. paren/stage)                                            |
| GET    | `/api/memories`                          | List long-term memories                                                               |
| POST   | `/api/memories`                          | Create a memory                                                                       |
| PUT    | `/api/memories/{memory_id}`              | Update a memory                                                                       |
| DELETE | `/api/memories/{memory_id}`              | Delete a memory                                                                       |
| POST   | `/api/memories/clear`                    | Clear all memories (incl. summary & extract cursor)                                   |
| GET    | `/api/memories/summary`                  | Get rolling conversation summary                                                      |
| POST   | `/api/memories/summary/reset`            | Reset rolling conversation summary                                                    |
| GET    | `/api/memories/export`                   | Export all memories as JSON (backup)                                                  |
| POST   | `/api/memories/import`                   | Import memories from JSON (dedup merge by content)                                    |
| GET    | `/api/expressions`                       | List available expressions (single source of truth)                                   |

---

## Security boundary

The default server bind address is loopback. A non-loopback `server.host` requires `server.auth_token` (or `NATSUME_SERVER_AUTH_TOKEN`); the middleware protects API routes with a Bearer token or same-origin HttpOnly cookie. API keys are stored in the operating-system credential manager rather than `settings.json`. Keep content logging disabled unless temporary diagnostics are necessary, and do not expose the model-list proxy or image URLs to untrusted callers.

---

## Packaging (PyInstaller + Electron)

Package AI Natsume into a Windows installer — users don't need Python or Node.js.

### Prerequisites

```bash
# Install Python dependencies (dev group includes pytest/ruff/mypy/pyinstaller)
uv sync
uv sync --group dev

# Install Electron dependencies (root package.json: Vite + Electron)
npm install
```

### Build

```bash
# One-click build (PyInstaller + Electron installer)
uv run python scripts/build.py

# Or build step by step
npm run build                                       # Vite frontend → dist/frontend/
uv run pyinstaller backend.spec                     # Package Python backend → dist/backend/
npm run dist                                        # Package Electron installer
```

Build artifacts:

- `dist/backend/natsume-backend.exe` — standalone Python backend EXE
- `dist/electron/AI Natsume Setup x.x.x.exe` — NSIS installer

> **Releases:** CI (`build.yml`) runs pytest and the backend build, then frontend tests and the Electron installer build; on a `v*` tag it creates a **draft** GitHub Release with `AI-Natsume-Setup-<version>.exe` — publishing is manual.

> **Preset URL:** when `NATSUME_PRESET_URL` is set (CI injects it from repo secrets/vars), `scripts/build.py` writes it into `dist/backend/.env`; the backend maps it to `preset.url` at startup. The installer carries only the URL — shared keys are fetched at runtime and never shipped.

### Packaged architecture

```
After install:
├── Electron main process (desktop shell)
│   ├── Mascot window (transparent, frameless, always-on-top, Live2D)
│   └── Chat window (loads the backend web page)
└── PyInstaller-packaged Python backend EXE
    ├── FastAPI server
    ├── Frontend static files (HTML/JS/CSS)
    └── Live2D model assets
```

> **Note:** The package does not include `config.yaml` (it may contain provider configuration). After install, users should enter API keys via the web settings page; keys are stored in the operating-system credential manager, while non-secret settings are saved to `%APPDATA%/AI Natsume/settings.json`. User data (chat history, images, logs) is stored in `%APPDATA%/AI Natsume/` and survives uninstall. In dev, runtime data defaults to the project-root `data/` folder and can be redirected via `config.yaml`'s `data_dir` or the `NATSUME_DATA_DIR` env var (which also overrides the packaged location).

---

## Contributing Workflows

### Adding a New Emotion

1. Add to `EXPRESSIONS` in `backend/tools.py` (single source of truth, auto-generates `EMOTIONS`).
2. Add the `.exp3.json` expression file to `frontend/public/assets/live2d/rlmlr/EXPs/`.
3. If the exp3 filename ≠ emotion id, add one `EMOTE_MAP` line to `frontend/js/live2d.js` (the `setExpression` fallback treats id as filename, so id-named files need no mapping).
4. (Optional) Add a `voice_map` entry to `config.example.yaml`.
5. No changes needed in `frontend/index.html`, `frontend/js/live2d.js` `KEY_MAP` (now `_keyToEmote()`), or `desktop/main.js` — emote buttons, number keys, and the context menu are all driven dynamically by `GET /api/expressions`. Note: number-key shortcuts support `0-9` at the code level (`_keyToEmote()` maps by expression index, out-of-range is a no-op); they currently surface as 0-6 because `EXPRESSIONS` defines 6 emotions, and extend automatically when emotions are added.

### Adding a New Scene

1. Add to `prompts/image/prompts.yaml` (with `label` and `scene_part`).
2. The scene label is served via `GET /api/image/scenes` — no frontend changes needed.

### Adding a New Image Provider

1. Add a subclass of `BaseImageGenerator` in `backend/image/`.
2. Register it in `create_image_generator()` in `backend/image/__init__.py`.

### Code Style

- Python: PEP 8, type hints required for all functions. Formatting is managed by `ruff format` (double quotes, 4-space indent, line-length 120), verified in CI via `ruff format --check`.
- JavaScript: single quotes, no semicolons, `const`/`let` over `var`.
- CSS: CSS custom properties for theming (`--bg-*`, `--text-*`, `--accent-*`).
- `backend/services.py` is the single build/rebuild entry for LLM/Image/TTS/Trigger, shared by startup and runtime hot-reload.

---

## Config Priority

user layers (`settings.json` / keyring / env vars) > remote preset (fills empty identity fields only) > `config.yaml` > default value
