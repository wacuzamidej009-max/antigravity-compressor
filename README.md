# Antigravity Compressor & Antigravity Commander (v32.0)

Автономный Pure-Python конвейер сжатия входящего и исходящего LLM-трафика и настольное приложение **Antigravity Commander** для работы с IDE Antigravity без потери технических деталей.

Базовый профиль работает на стандартной библиотеке Python 3.12–3.15 без обязательных сторонних зависимостей (с мягким подключением расширений `[pro]`, если они установлены).

## Быстрый старт (Windows — 1 клик)

1. Распакуйте архив `dist/antigravity-commander-v32.0.0.zip` (или клонируйте репозиторий).
2. Дважды кликните по `install_commander.bat` — установщик проверит Python 3.12+, настроит `.venv`, выполнит диагностику `doctor`, создаст ярлык **Antigravity Commander** на Рабочем столе и откроет окно приложения.
3. Повторный запуск без консоли: двойной клик по `launch_commander.pyw` или по ярлыку на Рабочем столе.

Для Linux / macOS:

```bash
chmod +x install_commander.sh
./install_commander.sh
```

## Ежедневный сценарий работы в Antigravity Commander

1. **Подключите проект**: нажмите `+ Добавить папку` (автоматически определяются стек, ветка Git и создаётся `.antigravity/`).
2. **Введите приказ** в главном поле (при необходимости вставьте логи ошибок в нижнее поле).
3. Нажмите **Предпросмотр (без отправки)** для сухого аудита токенов или **▶ В проект → Antigravity** (`Ctrl+Enter`):
   - `SecretSanitizerAgent` маскирует API-ключи, JWT, Bearer и пароли в `<REDACTED_SECRET_N>`.
   - `SymbolGraph` + `ASTSlicer` + `GitDeltaExtractor` находят релевантные файлы, вырезают окна `±35` строк вокруг целевых символов/строк из стектрейса, скелетонизируют соседей и дедуплицируют общие импорты.
   - `SchemaCompactor` сжимает OpenAPI, JSON Schema, SQL DDL (включая типы `DECIMAL(10, 2)`) и GraphQL в компактный DSL.
   - `TestImpactMapper` добавляет сигнатуры затронутых тестов, а `PreFlightCriticAgent` добирает недостающие сигнатуры вызываемых функций.
   - `ContextPruner` + `ToolOutputInterceptor` очищают логи от шума `site-packages`/`node_modules`, схлопывают дубли и переводят JSON-массивы в TSV.
   - `StateCompactorAgent` + `PrefixCacheGuard` замораживают статическую шапку `[SYSTEM_RULES]` + `[PROJECT_STATE]` под KV-кэш провайдера, вынося свежие изменения в `[DELTA_STATE]`.
   - `IntegrityGate` гарантирует 100 % сохранность всех извлечённых якорей (`AnchorGuard`) через блок `[MUST_KEEP_ANCHORS]`.
   - `AntigravityBridge` переключает фокус на окно Antigravity, вставляет сжатый пакет через UTF-16LE буфер обмена (`Ctrl+V`) и отправляет (`Enter`), с резервным сохранением в буфер и `.antigravity/command_queue.json`.
4. **Примите патч**: скопируйте ответ Antigravity → `Ctrl+Shift+V` (вкладка **2. Ответ и Патч**) → **Проверить и применить**. `ResponseCatcher` вырезает `<think>`, восстанавливает замаскированные секреты, а `ResilientPatchApplier` применяет `SEARCH/REPLACE` (exact / indent-normalized / fuzzy) или `unified diff`, проверяет `ast.parse` (+ `ruff` и опционально `pytest`), откатывает файлы при любой ошибке и записывает урок в `.antigravity/NAPKIN.md`.

## CLI (`ag-compress`)

Запуск без установки через `PYTHONPATH=src python -m antigravity_compressor.cli <команда>` или после `pip install -e .` напрямую как `ag-compress`:

| Команда | Назначение |
| --- | --- |
| `ag-compress gui` | Запуск десктоп-приложения Antigravity Commander |
| `ag-compress init [path]` | Инициализация `.antigravity/`, `.antigravityrules` и `config/compressor.toml` |
| `ag-compress doctor` | Диагностика Python, Tkinter, инструментов CLI, `[pro]` и окна Antigravity |
| `ag-compress pack "приказ" --repo .` | Сборка сжатого пакета (сухой прогон в stdout или `--deliver`) |
| `ag-compress solve "приказ" --repo .` | Спекулятивный прогон Ollama → Gemini с песочницей и автозапуском pytest по затронутым тестам |
| `ag-compress apply patch.txt --repo .` | Верифицированное применение патча с автооткатом и записью в `NAPKIN.md` |
| `ag-compress wrap -- pytest -q` | Обёртка терминальной команды: авто-сборка fix-пакета при падении |
| `ag-compress index --repo .` | Инкрементальное обновление SQLite `SymbolGraph` |
| `ag-compress stats [--watch]` | Дашборд экономии токенов, USD, KV-кэша и разгрузки Antigravity |
| `ag-compress benchmark --repo .` | Офлайн-бенчмарк `ShadowSimulator` на реальном репозитории |
| `ag-compress serve --port 8787` | Локальный OpenAI-совместимый HTTP-прокси со свёрткой `messages[]` |
| `ag-compress mcp --repo .` | MCP-сервер (FastMCP или встроенный stdio JSON-RPC) |
| `ag-compress hooks install\|uninstall\|status` | Фоновые Git-хуки (`post-commit`, `post-checkout`, `post-merge`) |
| `ag-compress calibrate --repo .` | Самокалибровка `target_window_lines` и `llmlingua_rate` по `history.db` |
| `ag-compress repomix --repo . --format ir` | Упаковка репозитория в XML, Markdown или ультраплотный Symbolic Machine-IR |
| `ag-compress agents list\|connect\|run --repo .` | Подключение GitHub coding-агентов (Aider, Claude Code, Codex, OpenCode, Cline/Roo, CI) |
| `ag-compress review-pr --repo . --provider auto` | Авторевью PR через Anthropic/Gemini поверх сжатого Machine-IR с публикацией в GitHub PR |
| `ag-compress doc spec.docx --query "..."` | Конвертация MD/HTML/CSV/DOCX/XLSX/PDF и безвекторный выбор разделов PageIndex |
| `ag-compress memory add\|search\|list --repo .` | Эпизодическая SQLite-память проекта (решения, конвенции, грабли) |
| `ag-compress traces --repo .` | Просмотр OpenTelemetry/Langfuse-совместимых трейсов из `.antigravity/traces.jsonl` |
| `ag-compress export-bundle --verify` | Упаковка переносимого `.zip` с SHA-256 `MANIFEST.json` и криптопроверкой |

## Структура проекта

```text
├── pyproject.toml
├── config/compressor.toml
├── launch_commander.pyw
├── install_commander.bat
├── install_commander.sh
├── .antigravityrules
├── .antigravity/{STATE.md, NAPKIN.md, skills/}
├── src/antigravity_compressor/
│   ├── cli.py
│   ├── core/       # PacketIR, AnchorGuard, IntegrityGate, SecretSanitizer, PrefixCacheGuard, ProjectRegistry, BudgetSimulator, SkillLoader, OptionalDeps, Storage
│   ├── modules/    # SymbolGraph, ASTSlicer, GitDelta, SemanticCache, ContextPruner, SchemaCompactor, ToolInterceptor, HistoryCompactor, EgressInterceptor, TestImpact, CommandWrapper, GitHooks, ROIDashboard, AntigravityBridge, ResponseCatcher, Gateway, MCP, ShadowSimulator
│   ├── agents/     # StateCompactor, PreFlightCritic, RouterEgress, QuotaCircuitBreaker, AdaptiveBudgeter, SwarmDecomposer, SpeculativeRouter, AdaptiveCompressionTuner
│   └── app/        # CommanderBackend, AppOrchestrator, ResilientPatchApplier, TelemetryLogger, AntigravityCommanderApp (GUI), BundleExporter
└── tests/          # Полное тестовое покрытие v0.1–v32.0 (unittest & pytest)
```

## Запуск тестов

```bash
PYTHONPATH=src python -m unittest discover -s tests -p "test_*.py" -v
```
