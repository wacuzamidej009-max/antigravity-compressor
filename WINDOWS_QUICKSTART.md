# Быстрый старт Antigravity Commander v32.0 на Windows

Шпаргалка по установке и запуску с **Ollama**, **LM Studio**, **SGLang**, **Anthropic Claude** и **Gemini API** без обязательных сторонних зависимостей (Pure-Python 3.12+).

---

## 1. Установка за 1 минуту

1. Установите **Python 3.12+** (при установке отметьте **Add Python to PATH**).
2. Распакуйте `antigravity-commander-v32.0.0.zip` в постоянную папку без пробелов, например `C:\Tools\antigravity-commander\`.
3. Запустите двойным кликом `install_commander.bat`.
   - Скрипт создаст локальное окружение `.venv`, установит `antigravity-compressor` в режиме Pure-Python, выполнит `doctor`, положит ярлык **Antigravity Commander** на Рабочий стол и откроет GUI.
   - Повторный запуск идёт без консольного окна через ярлык или `launch_commander.pyw`.

---

## 2. Подключение локальных и облачных моделей

### Вариант A: Ollama (порт `11434`, включён по умолчанию)

```powershell
ollama pull qwen2.5-coder:7b
ollama list
```

По умолчанию Commander уже настроен на `http://127.0.0.1:11434` и `qwen2.5-coder:7b`. Другую модель можно задать на вкладке **«4. Настройки и Диагностика»**.

### Вариант B: LM Studio (порт `1234`, пресет `lmstudio`)

1. В LM Studio загрузите кодовую модель (например, `qwen2.5-coder-7b-instruct`).
2. Перейдите в **Developer / Local Server** и нажмите **Start Server** (`http://127.0.0.1:1234/v1`).
3. В Commander на вкладке **«4. Настройки и Диагностика»**:
   - **OpenAI-compat пресет**: выберите `lmstudio`.
   - **Модель**: укажите точный `id` модели из `http://127.0.0.1:1234/v1/models`.
   - Нажмите **«Сохранить config/compressor.toml»**.

### Вариант C: SGLang (порт `30000`, пресет `sglang`)

Если локально запущен SGLang (`http://127.0.0.1:30000/v1`), выберите пресет `sglang` и имя загруженной модели (по умолчанию `Qwen/Qwen2.5-Coder-7B-Instruct`).

### Вариант D (опционально): Gemini API и Anthropic Claude

```powershell
# Для Gemini API (резервный ярус спекулятивного каскада)
setx GEMINI_API_KEY "ваш_ключ_из_AI_Studio"

# Для Anthropic Messages API (пресет anthropic, модель claude-sonnet-5-5)
setx ANTHROPIC_API_KEY "ваш_ключ_из_Anthropic_Console"
```

После `setx` перезапустите Commander или терминал PowerShell.

Пример секций `[router]` и `[speculative_router]` в `config/compressor.toml`:

```toml
[router]
ollama_url = "http://127.0.0.1:11434"
ollama_model = "qwen2.5-coder:7b"
openai_compat_preset = "lmstudio"   # также: sglang, vllm, anthropic, openrouter, deepseek, groq
openai_compat_model = "qwen2.5-coder-7b-instruct"
gemini_model = "gemini-2.5-flash"

[speculative_router]
draft_tiers = ["local_ollama", "openai_compat", "gemini_api"]
run_impacted_tests = true
```

---

## 3. Проверка готовности

На вкладке **«4. Настройки и Диагностика»** нажмите **«Диагностика (Doctor)»** (или выполните в PowerShell):

```powershell
.\.venv\Scripts\python -m antigravity_compressor.cli doctor
```

Ожидаемый статус:
- `Ollama live   : ONLINE (http://127.0.0.1:11434, ...)`
- `OpenAI-compat : READY (openai_compat:lmstudio @ http://127.0.0.1:1234/v1)`
- `Gemini live   : READY (gemini-2.5-flash via GEMINI_API_KEY)` (если ключ задан)

Если работает только LM Studio (без Ollama), каскад автоматически пропустит офлайн-Ollama и сразу пойдёт в LM Studio.

---

## 4. Ежедневный сценарий работы

1. В верхней панели нажмите **«+ Добавить папку»** и выберите рабочий репозиторий.
2. На вкладке **«1. Приказ»** введите задачу и (при необходимости) вставьте traceback/логи терминала.
3. Запустите один из двух режимов:
   - **⚡ Черновик (Ollama→Gemini)**: сжимает контекст (включая Symbolic Machine-IR для read-only зависимостей, память проекта и упомянутые `.md`/`.docx`/`.xlsx`), прогоняет каскад `Ollama -> LM Studio/OpenAI-compat -> Gemini` и проверяет патч в изолированной песочнице (AST, `ruff`, затронутые тесты `pytest`/`unittest`) до изменения реальных файлов и без расхода квоты Antigravity.
   - **▶ В проект → Antigravity**: сжимает пакет и доставляет его прямо в окно Antigravity IDE (или в буфер + очередь).
4. На вкладке **«2. Ответ и Патч»** перехватите ответ из буфера и нажмите **«Применить патч»** (при ошибке синтаксиса или тестов сработает автоматический откат).

---

## 5. Полезные команды PowerShell

```powershell
# Спекулятивное решение с песочницей (dry-run, без изменения рабочих файлов)
.\.venv\Scripts\python -m antigravity_compressor.cli solve --repo C:\Projects\my_app "Исправь расчёт скидки в billing.py"

# Автоприменение только после успешного прохождения всех проверок в песочнице
.\.venv\Scripts\python -m antigravity_compressor.cli solve --repo C:\Projects\my_app --apply "Исправь баг в billing.py"

# Компактный Symbolic Machine-IR снимок всего репозитория (~94% экономии токенов)
.\.venv\Scripts\python -m antigravity_compressor.cli repomix --repo C:\Projects\my_app --format ir --output repo_ir.txt

# Извлечение релевантных разделов документации (MD/HTML/CSV/DOCX/XLSX/PDF)
.\.venv\Scripts\python -m antigravity_compressor.cli doc docs\spec.docx --query "billing VAT"

# Подключение GitHub coding-агентов (Aider, Claude Code, Codex, OpenCode, Cline/Roo)
.\.venv\Scripts\python -m antigravity_compressor.cli agents connect all --repo C:\Projects\my_app

# Опционально: расширенные библиотеки (tiktoken, ruff, pytest, markitdown)
.\.venv\Scripts\pip install -e ".[pro,docs]"
```

---

## 6. Частые вопросы на Windows

- **Окно Antigravity не находится автоматически**: на вкладке «4. Настройки» добавьте фрагмент заголовка окна IDE в поле *«Подсказки заголовка окна Antigravity»* через запятую и сохраните `config/compressor.toml`. До этого текст безопасно копируется в буфер обмена и очередь `.antigravity/command_queue.jsonl`.
- **LM Studio возвращает `404` / `model not found`**: откройте `http://127.0.0.1:1234/v1/models` в браузере и скопируйте точный `id` модели в настройки Commander.
- **В проекте не установлен `pytest`**: песочница автоматически использует встроенный Pure-Python раннер `unittest`, отключать проверку тестов не нужно.
