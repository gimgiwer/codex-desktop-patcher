# codex-desktop-patcher

[English](README.md) | [Русский](README-ru.md)

---

## Русский

Однофайловая утилита на Python 3 для Linux-версии Codex Desktop (`chatgpt-desktop` / `chatgpt-desktop-bin`). Она разблокирует режим Fast/Speed и диктовку в композере при работе через локальный `codex-lb` с `requires_openai_auth = false`.

Никаких обёрток, лаунчеров и фоновых процессов не нужно. Скрипт патчит `webview.asar` и `app.asar` на диске байт-в-байт, пересчитывает встроенные SHA-256 хеши в JSON-заголовке ASAR и не меняет ни размеры архивов, ни смещения файлов.

### Содержание

- [Что патчится](#что-патчится)
- [Что не трогается](#что-не-трогается)
- [Требования](#требования)
- [Установка](#установка)
- [Использование](#использование)
- [Хук pacman для Arch Linux](#хук-pacman-для-arch-linux)
- [Разработка и тесты](#разработка-и-тесты)

### Что патчится

При `requires_openai_auth = false` в конфиге `codex-lb` клиент Codex Desktop получает `authMethod = null` и прячет функции, которые сам `codex-lb` уже поддерживает. Патчер снимает эти проверки:

- `ui-access`, `request-access`, `queue-default-access` и `queue-explicit-access` в `webview.asar` (15 мест) и `app.asar` (2 места) — возвращает переключатель Fast/Speed и снимает блокировку очереди.
- `dictation-access` в `webview.asar` (1 место) — убирает проверку `authMethod === "chatgpt"`, но оставляет проверку доступности `getUserMedia` / `MediaRecorder`.
- `dictation-transcribe` в `webview.asar` (3 места) — перенаправляет `POST /transcribe` напрямую в `codex-lb` (по умолчанию `http://127.0.0.1:2455/backend-api/transcribe`) и убирает `expectedIdentity`, чтобы запросы шли через пул аккаунтов и их прокси.

### Что не трогается

- **macOS и Windows (только Linux).** На macOS и Windows Electron вшивает SHA-256 заголовка ASAR прямо в подписанный бинарник. В Linux-пакете `chatgpt-desktop` проверяются только внутренние SHA-256 хеши файлов внутри заголовка ASAR, и утилита их пересчитывает.
- **Realtime Voice Mode.** В `codex-lb` нет `/wham/realtime/calls` и `/settings/voices`, а аудиопоток WebRTC шёл бы напрямую по UDP/ICE в обход прокси аккаунтов.
- **Облачные и веб-функции ChatGPT.** Разделы вроде `chatgpt`, `cloud.execution`, `automations.cloud`, `image-generation` и `read-aloud` требуют живой веб-сессии ChatGPT или first-party API, которых в `codex-lb` нет.

### Требования

- Linux с установленным `chatgpt-desktop` или `chatgpt-desktop-bin` в `/usr/lib/chatgpt/resources/` (`webview.asar` и `app.asar`).
- Python 3.10+ (только стандартная библиотека, без сторонних зависимостей).
- Запущенный `codex-lb` с `prohibitFastMode = false` и доступным `POST /backend-api/transcribe`.

### Установка

На Arch Linux ставится из AUR (пакет сразу ставит `/usr/bin/codex-desktop-patcher` и включает `pacman`-хук в `/usr/share/libalpm/hooks/95-codex-desktop-patcher.hook`):

```bash
paru -S codex-desktop-patcher
```

На других дистрибутивах (или вручную):

```bash
sudo install -Dm 0755 codex-desktop-patcher /usr/local/bin/codex-desktop-patcher
```

### Использование

Перед `apply` или `restore` закрой Codex Desktop, чтобы работающий Electron не держал открытый mmap на перезаписываемом ASAR.

```bash
# Проверить статус патча и целостность ASAR (только чтение)
codex-desktop-patcher check

# Сделать бэкап, пропатчить оба ASAR и удалить старые бэкапы
sudo codex-desktop-patcher apply

# Сменить адрес codex-lb для диктовки (работает на месте поверх уже пропатченного ASAR)
sudo codex-desktop-patcher apply --transcribe-url http://127.0.0.1:2456/backend-api/transcribe

# Хранить 2 последних бэкапа .orig на каждый ASAR (0 отключает чистку; по умолчанию 1)
sudo codex-desktop-patcher apply --keep-backups 2

# Откатить последний оригинальный бэкап
sudo codex-desktop-patcher restore
```

Каталоги бэкапов по умолчанию:

- От `root`: `/var/lib/codex-desktop-patcher/backups`
- От обычного пользователя: `$XDG_STATE_HOME/codex-desktop-patcher/backups` (или `~/.local/state/codex-desktop-patcher/backups`)

Оба пути переопределяются флагами `--resources-dir` и `--backup-dir`. При обновлении частично пропатченного ASAR или смене `--transcribe-url` текущий симлинк `.latest` на оригинал не перезаписывается.

### Хук pacman для Arch Linux

Чтобы патч автоматически перенакладывался при каждом обновлении `webview.asar` или `app.asar`:

```bash
sudo install -Dm 0644 hooks/95-codex-desktop-patcher.hook /etc/pacman.d/hooks/95-codex-desktop-patcher.hook
```

### Разработка и тесты

Тесты собирают синтетические одноблочные и многоблочные ASAR-архивы и проверяют `check`, `apply`, идемпотентный повторный запуск, перепрошивку `--transcribe-url`, чистку `--keep-backups`, обновление `PARTIAL`, дублирующиеся и пустые записи ASAR, полную проверку целостности архива, транзакционный откат, точный SHA-256 после `restore` и отказы при битом/неподдерживаемом архиве.

```bash
python3 -m py_compile codex-desktop-patcher
ruff check codex-desktop-patcher tests
pytest -v
```

### Лицензия

**Лицензия.** Распространяется под лицензией GNU General Public License v3.0 или более поздней версии ([LICENSE](LICENSE)). Для частей, принадлежащих автору проекта, по запросу доступны альтернативные или коммерческие условия лицензирования — свяжитесь с [gimgiwer](https://github.com/gimgiwer).
