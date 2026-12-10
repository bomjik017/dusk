### Русский

- **Исправлен критический баг запуска (`ERR_CONNECTION_REFUSED`)**: в сборке без консоли (`Dusk.exe`) `uvicorn` падал на старте при `sys.stdout = None` (`AttributeError: 'NoneType' object has no attribute 'isatty'`). Теперь `stdio` безопасно перенаправляется, а `uvicorn` запускается с `log_config=None`.
- **Логирование ошибок запуска**: при любых сбоях старта локального сервера подробный traceback сохраняется в `%APPDATA%\Dusk\error.log`, а вместо пустого экрана ошибки показывается понятное системное уведомление.

### English

- **Fixed critical startup crash (`ERR_CONNECTION_REFUSED`)**: in consoleless PyInstaller builds (`Dusk.exe`), `uvicorn` crashed on startup when `sys.stdout` was `None` (`AttributeError: 'NoneType' object has no attribute 'isatty'`). `stdio` is now safely initialized and `uvicorn` runs with `log_config=None`.
- **Startup error logging**: server startup failures are now logged to `%APPDATA%\Dusk\error.log` and display a clear error dialog instead of an empty connection error page.
