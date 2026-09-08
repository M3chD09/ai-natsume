# AI Natsume — Claude Code Project Guide

## Environment & Shell Rules

- **OS:** Windows
- **Shell:** Bash (Git Bash / WSL)
- **Path Separator:** ALWAYS use forward slashes (`/`) for ALL commands and paths. DO NOT use backslashes (`\`), as Bash treats them as escape characters.

## Python Virtual Environment (uv)

- uv manages the virtual environment automatically — no manual activation needed
- Run a script: `uv run path/to/script.py`
- Run the app: `uv run python run.py`
- Run tests: `uv run pytest`
- Add a dependency: `uv add <package>`
- Remove a dependency: `uv remove <package>`
- Sync dependencies: `uv sync`
- Format Python: `uv run ruff format .`
- Lint: `uv run ruff check .`

## Node.js (Frontend / Electron)

- Single root `package.json` + `node_modules` (Vite / Electron / electron-builder / js-yaml)
- Dev (HMR + Electron + backend): `npm run dev`
- Build frontend only: `npm run build` (→ `dist/frontend/`, served by the backend at `/`)
- Run frontend tests: `npm test`
- Package installer: `npm run dist` (requires `dist/backend/` to exist first, which embeds `dist/frontend/`)
- Format frontend (JS/Vue/CSS/HTML/JSON/YAML/MD): `npm run format`; check only: `npm run format:check`

## Project Architecture

### Backend (FastAPI)

- **Main entry**: `backend/main.py` — app assembly layer only (~183 lines): creates the FastAPI app, registers `protect_remote_requests` middleware, `include_router`s the 5 APIRouters from `backend/routers/`, owns `lifespan` (init/shutdown), static mounting, and the `run()` entry. It re-exports `AppContext`/`get_context`/`get_context_no_dep`/`ChatRequest` so tests can keep importing from `backend.main`.
- **Chat service**: `backend/chat_service.py` — the full chat business layer: `stream_chat()` generator (request_id dedup → 4-phase pipeline → save reply → memory extract → done/error/[DONE]; client aborts are caught via `except asyncio.CancelledError` and rolled back in a separate task `rollback_turn()` using `Database.delete_messages_after()`), tool registry `TOOL_HANDLERS` (+ `ToolExecContext`, `handle_*`), SSE helpers (`sse_event`, `classify_chat_error`), message/tool assembly (`build_messages`, `build_tools`), and the 4-phase functions:
    1. `phase1_stream()` — LLM streaming + tool call collection; after partial text, a runtime error emits a retryable interruption, marks the turn interrupted, and skips later phases/persistence
    2. `phase2_execute_tools()` — tool dispatch via `TOOL_HANDLERS` registry
    3. `phase3_regenerate_text()` — second pass if tools consumed the first pass (passes `tools` to `chat_stream`; required by the Google adapter so FunctionResponse has a matching declaration)
    4. `phase4_generate_image()` — async image generation
- **Routers**: `backend/routers/` — thin APIRouter package: `chat.py` (thin shell wrapping `stream_chat`), `image.py`, `settings.py` (incl. `POST /api/settings/{section}/restore_preset`), `memory.py`, `misc.py` (TTS/history/recall/system-prompt/expressions/status + `POST /api/diagnostics/check`)
- **Support modules split out of main.py**: `backend/app_context.py` (`AppContext` dataclass + `get_context`/`get_context_no_dep`/`set_context` DI), `backend/prompts.py` (`read_prompt_file`/`get_active_personality`, prompt file cache), `backend/security.py` (`requires_auth`/`protect_remote_requests`/`validate_upstream_url`), `backend/image/persist.py` (`persist_image`/`save_image_and_record`)
- **LLM adapters**: `backend/llm/` — OpenAI (`openai.py`), Google Gemini (`google.py`), LLM call tracker (`tracker.py`)
- **Config**: `backend/config.py` — Pydantic models with YAML + env var overrides; `get_data_dir()` resolves the single runtime data dir (`NATSUME_DATA_DIR` env var > packaged fixed `%APPDATA%/AI Natsume` / dev `config.data_dir` > default `<root>/data`); `chat.db`, `settings.json`, `images/`, `logs/` all live under it. Non-loopback server binds require `server.auth_token`.
- **Settings**: `backend/settings.py` — Runtime settings management (non-secret settings in `settings.json`, API keys/auth token in the OS credential store), apply to config, recreate LLM/Image/TTS at runtime; identity fields still served by the shared preset key are ephemeral (excluded from persistence so remote key rotation keeps working)
- **Remote preset**: `backend/preset.py` — fetches shared LLM/image/TTS config from `config.preset.url` (env `NATSUME_PRESET_URL`) at startup (`init_preset()` in the lifespan); caches to `<data_dir>/preset_cache.json` for offline fallback; fill-empty semantics (never overwrites user values, but overrides Pydantic defaults when the section has no user key); shared keys are never persisted to `settings.json`/keyring; `get_sources()`/`restore_builtin_section()` drive the status badges and the restore endpoint
- **Services**: `backend/services.py` — Unified LLM/Image/TTS/Trigger build & rebuild entry (shared by startup and runtime hot-reload)
- **Factory pattern**: Each subsystem has a `create_*()` factory in its `__init__.py`
- **SSE format**: `POST /api/chat/stream` returns `{"type": "text|done|error|image_pending|image|image_error|expression", "content": ...}`

### Frontend (Vite + Vue 3)

- **Build tool**: Vite (`vite.config.mjs` + root `package.json`, the only package.json/node_modules in the repo, `@vitejs/plugin-vue`). Dev: `npm run dev` (dev server 5173 + Electron + HMR); build: `npm run build` → `dist/frontend/` (served by the backend at `/`; both windows load from it)
- `frontend/index.html` — chat UI entry: loads the vendored Live2D libs under `public/` via classic `<script>` tags (pixi v7 / cubismcore / pixi-live2d-display + `window.process` shim), entry is a single module script `/src/main.js`; body is just the `<div id="app">` mount point (all markup lives in SFCs)
- `frontend/mascot.html` — mascot entry (Vite second page), entry module `/js/mascot-renderer.js`; **stays vanilla JS** (no UI state, Vue adds nothing)
- `frontend/public/` — static assets copied verbatim (`assets/live2d/*` vendored libs + `rlmlr/` model, `favicon.ico`); model/expression URLs fetched at runtime resolve to `/assets/...`
- `frontend/src/main.js` — bootstrap: fetch expressions → `Live2DRenderer.configure()` → `createApp(App).mount('#app')` → loadHistory + status check (`checkStatus()` opens the setup wizard when the LLM API key isn't configured — `llm_configured === false`); when everything is ready it runs `POST /api/diagnostics/check` in the background and surfaces failures only for configured services
- `frontend/src/stores/` — plain `reactive()` singleton stores (no Pinia): `chat.js` (messages/SSE streaming/speech session wiring/TTS LRU cache/draw dialog/image viewer), `settings.js` (form state: JSON deep-clone of `currentData` as editable copy — not `structuredClone`, which throws DataCloneError on reactive Proxies; tabs remount per open via a `formVersion` `:key` and stay mounted with v-show across tab switches; `fetchStatus()`/`normalizeStatus()` drive the settings-modal connection-status overview; setup-wizard state + `openSetupWizard`/`saveSetupWizard`), `ui.js` (`confirmBox()` promise-based confirm dialog + personality-modal visibility)
- `frontend/src/utils/` — pure frontend logic: `speechText.js` (sentence segmentation for streamed TTS), `speechSession.js` (speech session state machine for queueing, prefetch, replay, and invalidation)
- `frontend/src/components/` — SFCs reusing the global style.css classes for visual parity: `Live2DStage.vue` (wraps live2d.js via onMounted; container/canvas IDs unchanged), `EmoteBar.vue`, `chat/*` (ChatPanel/ChatToolbar/MessageList/MessageItem/InputArea/DrawDialog), `modals/*` (SettingsModal + 5 tabs/SetupWizardModal/PersonalityModal/ImageViewer/ConfirmDialog), `fields/*` (FieldShell/TextField/SelectField/NumberField/CheckboxField/ModelField with fetch-models state machine/PresetBanner config-source banner + restore builtin/SizeField/VoiceMapField/AdvancedSection collapsible region)
- `frontend/js/api.js` (HTTP + SSE client), `live2d.js` (`Live2DRenderer`, web/mascot dual-mode), `toast.js`, `mascot-renderer.js` — kept vanilla and framework-agnostic; imported directly by stores/components
- Emotion mapping: `EMOTE_MAP` in live2d.js ↔ `emotionsConfig` in desktop/main.js (populated dynamically by `loadEmotions()` from `GET /api/expressions`, not a hardcoded constant)
- **Emotion single source of truth**: `GET /api/expressions` (driven by `EXPRESSIONS` in `backend/tools.py`), consumed by both the desktop context menu, the EmoteBar, and the settings voice_map
- TTS audio cache: module-level LRU Map in `src/stores/chat.js` (capped at 20 blob URLs)
- **Dev server proxy**: `vite.config.mjs` proxies `/api` to the backend port (read from config.yaml) and rewrites the `Origin` header to the backend origin — otherwise the backend's CSRF check (Origin==Host) would 403 all state-changing requests

### Desktop (Electron)

- `main.js` — Main process (backend subprocess management, window management, system tray incl. a log-directory shortcut). Both windows load the renderer over HTTP: dev uses `VITE_DEV_SERVER_URL` (Vite dev server), otherwise the backend URL
- `preload.js` — IPC bridge exposing `window.mascotAPI`
- The mascot window loads `/mascot.html` (served by the backend / Vite dev server); `mascot.html`/`mascot-renderer.js`/`mascot.css` live under `frontend/`

### Packaging (PyInstaller + Electron)

- `natsume_packaged.py` — PyInstaller entry point (uses `sys._MEIPASS` for path resolution)
- `backend.spec` — PyInstaller spec (bundles the `dist/frontend/` build output + `prompts/`, excludes unused libs)
- `scripts/build.py` — One-click build script
- **Build flow**: `npm run build` (Vite → `dist/frontend/`) → `pyinstaller backend.spec --clean` → `npx electron-builder` (repo root) → `dist/electron/*.exe`
- **Preset URL bundling**: when `NATSUME_PRESET_URL` is set (CI injects it from secrets/vars), `scripts/build.py` writes it into `dist/backend/.env` — the installer carries only the preset URL, never the shared keys
- **Single node_modules**: the root `package.json` holds all JS deps (electron/electron-builder/vite); no per-directory node_modules anymore
- `desktop/main.js` auto-detects the PyInstaller EXE and falls back to Python dev mode
- **Static hosting**: backend `server.static_dir` defaults to `./dist/frontend` (Vite build output); `data/settings.json` has a runtime override — after a refactor it must point to `./dist/frontend`

### System Prompt System (templates + module assembly)

- **Single source of truth**: `backend/system_prompt.py` — `SYSTEM_PROMPT_MODES` (mode list), `DEFAULT_SYSTEM_PROMPT_MODE` (default mode), `PROMPT_FILE_BY_MODE` (mode → template file), `MODE_LABELS` (display names), plus parenthetical-description `PAREN_OPTIONS`/`DEFAULT_PAREN` and relationship-stage `PROMPT_STAGES`/`DEFAULT_STAGE`/`STAGE_LABELS`
- **Entry**: `get_active_personality(ctx)` in `backend/prompts.py` selects by the DB's `system_prompt_mode`, reads `system_prompt_paren`/`system_prompt_stage` from the DB, then calls `assemble_system_prompt()` to compose the full prompt
- **Two modes**: `ja` (`prompts/llm/template_ja.md`), `zh` (`prompts/llm/template_zh.md`)
- **Template system**: `template_*.md` contain placeholders `{{STAGE_SECTION}}` (section 4), `{{PAREN_SECTION}}` (section 7), `{{RELATION_RULE}}` (section 8); `prompts/llm/prompt_modules.json` describes module file paths (relative to `prompts/`, all prefixed `llm/modules/`); module files live in `prompts/llm/modules/{paren,stage,relation}/`, split into ja/zh
- **One relationship-stage option drives both the `stage` and `relation` modules** (order `crush → new_lovers → dating → long_term`, i.e. the frontend render order)
- API: `GET/PUT /api/system-prompt/mode`; GET mode returns `available`, `labels` plus `paren`/`stage`/`paren_options`/`paren_labels`/`stage_options`/`stage_labels`
- **Frontend**: matching methods in `api.js` + `PersonalityModal.vue` (`frontend/src/components/modals/`; mode radios rendered dynamically from the API; paren checkbox and stage select bound with v-model; save compares against prev values to decide whether to clear history)
- Switching mode / parenthetical description / relationship stage clears chat history (to avoid context inconsistency)
- **Changing the default prompt language**: only edit `DEFAULT_SYSTEM_PROMPT_MODE` in `system_prompt.py`
- **Adding a prompt mode**: add one entry each to `SYSTEM_PROMPT_MODES`, `PROMPT_FILE_BY_MODE`, `MODE_LABELS` in `system_prompt.py`, place the template file; the backend `available` list and frontend rendering pick it up automatically
- **Note**: `_prompt_cache` is a process-level cache; after editing templates/modules under `prompts/llm/`, restart the backend for changes to take effect

### Long-Term Memory System (`backend/memory/`)

- **Purpose**: persist facts/episodes across sessions (memories table) + rolling conversation summary (conversation_summary table), both injected into the LLM context each turn
- **Module split**:
    - `store.py` — `MemoryStore`: SQLite CRUD (`upsert` dedups by content taking max importance), summary get/set, LIKE search, pruning
    - `retriever.py` — `KeywordRetriever` (LIKE substring; CJK n-gram 2/3-gram + space-split for Western text); `BaseRetriever` interface + `create_retriever()` in `memory/__init__.py` dispatch on `config.memory.retrieval` (future: `embedding`)
    - `extractor.py` — `MemoryExtractor`: LLM extraction/summarization using `prompts/llm/memory/extract.md` + `summarize.md` (`{{EXISTING_MEMORIES}}` placeholder), scheduled background work
    - `service.py` — `MemoryService`: orchestration (context injection / extract cursor / summary fold / throttle / remember (optional `prune=False` for batch writes) / prune / clear)
    - `protocol.py` — `MemoryServiceProtocol` (typing.Protocol, structural subtyping) consumed by `main.py` for decoupling
- **Config**: `config.memory` (see `config.example.yaml`) — `enabled`, `retrieval`, `max_context_memories`, `core_memories`, `extract_every_n_turns`, `summary_trigger_messages`, `summary_keep_recent`, `max_memories`
- **Trigger flow**: `REMEMBER_TOOL` (explicit, tool call) + periodic batch extraction in `maybe_extract()` (scheduled as `asyncio.create_task` after reply save; tasks tracked in `AppContext.memory_tasks` and cancelled at shutdown)
- **API**: `GET/POST /api/memories`, `PUT/DELETE /api/memories/{id}`, `POST /api/memories/clear`, `GET /api/memories/summary`, `POST /api/memories/summary/reset`, `GET /api/memories/export`, `POST /api/memories/import` (batch: per-item `remember(prune=False)` + one final `prune()`); settings page has a **🧠 Memory** tab (management + import/export + voice-map-style list)
- **Tests**: `tests/test_memory.py` (store CRUD/dedup/prune, retriever CJK+English, extractor parse, service orchestration); `backend.spec` includes `backend.memory.*` in hidden imports

## Key Conventions

### Code Style

- Python: PEP 8, type hints required for all functions; formatting unified by `ruff format` (double quotes, 4-space indent, line-length 120)
- JavaScript/Vue/CSS/HTML: formatting unified by Prettier (`npm run format`, config in `.prettierrc.json` — no semicolons, single quotes, 4-space indent, line-width 120; YAML overrides: 2-space indent + double quotes, matching its original convention); vendored libs under `frontend/public/assets/live2d/` and prompt files under `prompts/` are excluded via `.prettierignore`. Use `const`/`let` over `var`.
- CSS: CSS custom properties for theming (`--bg-*`, `--text-*`, `--accent-*`)

### Adding a New Emotion

1. Add to `EXPRESSIONS` in `backend/tools.py` (single source of truth, auto-generates `EMOTIONS`)
2. Add the `.exp3.json` expression file to `frontend/public/assets/live2d/rlmlr/EXPs/`
3. If the exp3 filename ≠ emotion id, add one `EMOTE_MAP` line to `frontend/js/live2d.js` (the `setExpression` fallback treats id as filename, so id-named files need no mapping)
4. (Optional) Add a `voice_map` entry to `config.example.yaml`
5. No changes needed in `frontend/index.html`, `frontend/js/live2d.js` `_keyToEmote()`, or `desktop/main.js` — emote buttons (EmoteBar.vue), number keys, and the context menu are all driven dynamically by `GET /api/expressions` (number keys support `0-9` at the code level, mapped by expression index with out-of-range no-op; they surface as 0-6 only because 6 emotions are currently defined)

### Adding a New Scene

1. Add to `prompts/image/prompts.yaml` (with `label` and `scene_part`)
2. Scene label is served via `GET /api/image/scenes` — no frontend changes needed

### Adding a New Image Provider

1. Add a subclass of `BaseImageGenerator` in `backend/image/`
2. Register in `create_image_generator()` in `backend/image/__init__.py`

### Testing

- Python tests live in `tests/`; run `uv run pytest`
- Frontend tests live in `frontend/tests/`; run `npm test`
- Test scripts in `scripts/` for manual LLM tool call testing
- `tests/test_preset.py` covers preset fetch/cache fallback, fill-empty semantics, source detection, restore flow, and ephemeral-key persistence

## Event Flow: SSE Chat Stream

```
user message → phase1_stream (text + tool_calls)
             → phase2_execute_tools (set_expression, generate_image)
             → phase3_regenerate_text (if first_pass empty)
             → phase4_generate_image (image_pending → image/image_error)
             → save_reply + done event + [DONE]
```

If phase 1 fails after partial text has streamed, `stream_chat()` returns after the retryable error event without executing later phases, saving the reply, or emitting `done`.

## Config Priority

user layers (settings.json / keyring / env vars) > remote preset (fills empty identity fields only) > config.yaml > default value
