### Русский

- **Надёжное хранение библиотеки**: плейлисты, избранное, история и настройки теперь автоматически сохраняются на диск (`%APPDATA%\Dusk\library.json`) с автовосстановлением при очистке кэша WebView.
- **Безопасность**: добавлено экранирование HTML во всех списках треков, плейлистов, артистов, статистики и релизов (защита от XSS).
- **Архитектура фронтенда**: `index.html` разделён на отдельные `static/css/style.css` и `static/js/app.js`.
- **Улучшения бэкенда и Windows-интеграции**:
  - потокобезопасный кэш стримов с ограничением размера;
  - единый фоновый воркер для Discord Rich Presence вместо создания потоков на каждый запрос;
  - потоковая загрузка локальных аудиофайлов с проверкой формата и лимитом 100 МБ;
  - новый эндпоинт `/api/cache/prune` для очистки старого офлайн-кэша по лимиту размера;
  - точный поиск окна Dusk по PID процесса (не конфликтует с другими окнами с таким же заголовком);
  - единый источник версии приложения (`version.py`).
- **Инфраструктура и документация**: добавлены `requirements.txt`, unit-тесты, автосборка релизов через GitHub Actions, обновлены ссылки на `nightveil017/dusk` и исправлена инструкция в README.

### English

- **Reliable library storage**: playlists, favorites, history, and settings are now automatically synced to disk (`%APPDATA%\Dusk\library.json`) with automatic recovery if WebView storage is cleared.
- **Security**: added HTML escaping across track lists, playlists, artists, stats, and release notes to prevent XSS.
- **Modular frontend**: split `index.html` into separate `static/css/style.css` and `static/js/app.js` files.
- **Backend & Windows integration improvements**:
  - thread-safe bounded stream cache;
  - single background worker for Discord Rich Presence instead of spawning threads per request;
  - streamed local audio uploads with format validation and a 100 MB size limit;
  - added `/api/cache/prune` endpoint to trim oldest offline cache files by size limit;
  - PID-verified Dusk window lookup to avoid colliding with other windows sharing the same title;
  - single source of truth for app version (`version.py`).
- **Tooling & docs**: added `requirements.txt`, unit tests, automated GitHub Actions releases, updated repo links to `nightveil017/dusk`, and fixed README instructions.
