# Dusk

Desktop music player for Windows.

**English** | [Русский](README.ru.md)

[![Release](https://img.shields.io/github/v/release/bomjik017/dusk?style=flat-square&color=fbbf24)](https://github.com/bomjik017/dusk/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/bomjik017/dusk/total?style=flat-square&color=10b981)](https://github.com/bomjik017/dusk/releases)

[Download latest installer (Dusk_Setup.exe)](https://github.com/bomjik017/dusk/releases/latest)

## Screenshots

| Player | Settings |
| :---: | :---: |
| ![Player](assets/main.png) | ![Settings](assets/settings.png) |

## Features

- Playback from YouTube Music, SoundCloud, Spotify (requires API keys), and local audio files
- Playlist import by URL (Spotify, YouTube Music, SoundCloud) and JSON/CSV backup
- Offline track caching with cache size info and quick access to the data folder
- Synced lyrics via LRCLIB
- Equalizer, volume normalization, crossfade, playback speed control, and audio visualizer
- Always-on-top mini-player with configurable progress bar and border effects
- Themes (Midnight, OLED, Graphite), cover-based accent color, and fullscreen Zen mode
- Discord Rich Presence, local and global hotkeys, system tray, Windows autostart, and in-app updates

## Installation

Download `Dusk_Setup.exe` from [Releases](https://github.com/bomjik017/dusk/releases/latest) and run it. Subsequent updates install directly from the app.

## Running from source

```bash
git clone [https://github.com/nightveil017/dusk.git](https://github.com/nightveil017/dusk.git)
cd dusk
pip install -r requirements.txt
python desktop.py
