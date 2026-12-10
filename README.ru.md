# Dusk

Десктопный музыкальный плеер для Windows.

[English](README.md) | **Русский**

[![Release](https://img.shields.io/github/v/release/bomjik017/dusk?style=flat-square&color=fbbf24)](https://github.com/bomjik017/dusk/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/bomjik017/dusk/total?style=flat-square&color=10b981)](https://github.com/bomjik017/dusk/releases)

[Скачать последнюю версию (Dusk_Setup.exe)](https://github.com/bomjik017/dusk/releases/latest)

## Скриншоты

| Плеер | Настройки |
| :---: | :---: |
| ![Плеер](assets/main.png) | ![Настройки](assets/settings.png) |

## Возможности

- Поиск и воспроизведение из YouTube Music, SoundCloud, Spotify (нужны ключи API) и локальных файлов
- Импорт плейлистов по ссылке (Spotify, YouTube Music, SoundCloud) и бэкап библиотеки в JSON/CSV
- Офлайн-кэш треков с подсчётом размера и быстрым открытием папки данных
- Синхронизированные тексты песен через LRCLIB
- Эквалайзер, нормализация громкости, кроссфейд, скорость воспроизведения и визуализатор
- Мини-плеер поверх окон с настройкой полосы прогресса и рамки
- Темы оформления (Полночь, OLED, Графит), акцент из обложки и полноэкранный режим Zen
- Discord Rich Presence, локальные и глобальные горячие клавиши, трей, автозапуск и автообновление внутри плеера

## Установка

Скачай `Dusk_Setup.exe` на странице [Releases](https://github.com/bomjik017/dusk/releases/latest) и запусти установщик. Дальнейшие обновления ставятся прямо из приложения.

## Запуск из исходников

```bash
git clone [https://github.com/nightveil017/dusk.git](https://github.com/nightveil017/dusk.git)
cd dusk
pip install -r requirements.txt
python desktop.py
