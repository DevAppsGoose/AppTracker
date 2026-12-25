"""Компактний віджет статистики екранного часу для Windows 11.

Витягує реальні іконки .exe, читає людські назви програм із властивостей файлу
(FileDescription через version.dll), об'єднує пов'язані процеси, підтримує
перейменування та об'єднання через aliases.json, режими «День» / «Тиждень»,
міні-календар, плавний скрол, керування схованими програмами та три теми
оформлення: Темна, Світла та Прозора (Glass).
"""

import applog

applog.install("ui")

import calendar
import colorsys
import csv
import ctypes
import gc
import json
import locale
import logging
import os
import queue
import shutil
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox
from ctypes import wintypes
from datetime import date, timedelta
from pathlib import Path

import psutil
import pystray
from pystray._util import win32 as tray_win32
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageTk

BASE_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AppTracker"
BASE_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = BASE_DIR / "time_log.json"
PATHS_PATH = BASE_DIR / "app_paths.json"
EXCLUDED_PATH = BASE_DIR / "excluded.json"
ALIASES_PATH = BASE_DIR / "aliases.json"
SETTINGS_PATH = BASE_DIR / "settings.json"
ICON_PATH = BASE_DIR / "Edit Goose.png"
ALT_ICON_PATH = BASE_DIR / "icon.png"
CUSTOM_ICON_DIR = BASE_DIR / "custom_icons"
CUSTOM_ICON_SIZE = 64
ICON_PATTERNS = "*.png *.jpg *.jpeg *.webp *.bmp *.ico"

REFRESH_MS = 1000
SLOW_EVERY = 5
POLL_MS = 150
CLOCK_DRIFT_LIMIT = 5.0
ERROR_ALREADY_EXISTS = 183

WM_SETICON = 0x0080
ICON_SMALL = 0
ICON_BIG = 1

THEMES: dict[str, dict[str, str | float]] = {
    "dark": {
        "alpha": 1.0,
        "bg": "#18181f",
        "fg": "#ececf1",
        "muted": "#9a9aab",
        "dim": "#55555f",
        "card": "#22222b",
        "card_hover": "#2a2a36",
        "card_border": "#2e2e3a",
        "track": "#353542",
        "accent": "#a594f9",
        "accent_soft": "#6e62ad",
        "on_accent": "#18181f",
    },
    "light": {
        "alpha": 1.0,
        "bg": "#f2f3f8",
        "fg": "#181822",
        "muted": "#646478",
        "dim": "#b4b4c4",
        "card": "#ffffff",
        "card_hover": "#eceef6",
        "card_border": "#dfe2ec",
        "track": "#e4e6f0",
        "accent": "#7b66ee",
        "accent_soft": "#b7abf7",
        "on_accent": "#ffffff",
    },
    "glass": {
        "alpha": 0.88,
        "bg": "#14141c",
        "fg": "#f5f5fa",
        "muted": "#b2b2c4",
        "dim": "#626275",
        "card": "#1f1f2b",
        "card_hover": "#2a2a3a",
        "card_border": "#363648",
        "track": "#323244",
        "accent": "#a594f9",
        "accent_soft": "#7466b8",
        "on_accent": "#14141c",
    },
}

THEME_ORDER = ("dark", "light", "glass")


BROWSERS = {
    "msedge.exe", "chrome.exe", "firefox.exe",
    "opera.exe", "brave.exe", "vivaldi.exe",
}

BASE_EXCLUDED = {
    "explorer.exe", "taskmgr.exe", "pythonw.exe", "python.exe",
    "openwith.exe", "wallpaperui.exe", "wallpaper32.exe", "wallpaper64.exe",
    "steamwebhelper.exe", "snippingtool.exe", "windowsterminal.exe",
    "vscodium.exe",
    "searchhost.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe",
    "dwm.exe", "lockapp.exe", "applicationframehost.exe",
    "searchapp.exe", "searchui.exe", "textinputhost.exe", "sihost.exe",
    "logonui.exe", "winlogon.exe", "csrss.exe", "consent.exe",
    "runtimebroker.exe", "backgroundtaskhost.exe", "widgets.exe",
    "widgetservice.exe", "fontdrvhost.exe", "taskhostw.exe",
}

CUSTOM_NAMES = {
    "virtualboxvm.exe": "VirtualBox",
    "virtualbox.exe": "VirtualBox",
    "msedge.exe": "Microsoft Edge",
    "chrome.exe": "Google Chrome",
    "telegram.exe": "Telegram",
    "capcut.exe": "CapCut",
    "claude.exe": "Claude",
    "notepad.exe": "Notepad",
}


CATEGORIES_PATH = BASE_DIR / "categories.json"
CATEGORIES = {"Робота / Код": "#4f9cf9", "Браузер": "#f59e42",
              "Ігри": "#ef5f7a", "Спілкування": "#3fbf7f"}
CUSTOM_CATS_PATH = BASE_DIR / "custom_categories.json"
CUSTOM_LIMIT = 8
REMOVED_CATS_PATH = BASE_DIR / "removed_categories.json"
DOT_PRESETS = ("#a594f9", "#22b8cf", "#e8c33a", "#e879c6", "#8fbf3f", "#9aa4b2")
BUILTIN_CATS = dict(CATEGORIES)
IDLE_RESET = 300  # стільки секунд без вводу вважається перервою


def read_json_dict(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def write_json(path: Path, data: dict) -> None:
    try:
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except OSError:
        pass


TRANSLATIONS = {
    "uk": {
        "_name": 'Українська',
        "app_title": 'Екранний час',
        "theme_dark": 'Темна',
        "theme_light": 'Світла',
        "theme_glass": 'Прозора',
        "theme_glass_full": 'Прозора (Glass)',
        "theme_btn": 'Тема: {name}',
        "weekdays": 'Пн Вт Ср Чт Пт Сб Нд',
        "months": 'Січень Лютий Березень Квітень Травень Червень Липень Серпень Вересень Жовтень Листопад Грудень',
        "notepad": 'Блокнот',
        "cat_work": 'Робота / Код',
        "cat_browser": 'Браузер',
        "cat_games": 'Ігри',
        "cat_chat": 'Спілкування',
        "no_cat": 'Без категорії',
        "all_cats": 'Усі категорії',
        "day": 'День',
        "week": 'Тиждень',
        "today": 'Сьогодні',
        "yesterday": 'Вчора',
        "last7": 'Останні 7 днів ({start} – {end})',
        "min0": '0 хв',
        "min": '{m} хв',
        "hmin": '{h} г {m:02d} хв',
        "lim_hm": '{h}г {m}хв',
        "lim_h": '{h}г',
        "lim_m": '{m}хв',
        "lim_sample": '23г 59хв / 24г',
        "sort_time": '↓ За часом',
        "sort_name": 'А–Я',
        "avg": 'сер. {time}',
        "week_sub": 'Сер. за добу  •  Усього за тиждень: {time}{trend}',
        "week_cat": 'Усього за тиждень у вибраній категорії',
        "err_cols": 'Немає колонок date;app;seconds',
        "err_list": 'Очікується список записів',
        "err_ext": 'Підтримуються лише .csv та .json',
        "err_row": 'Помилка в записі №{number}',
        "err_empty": 'У файлі немає записів',
        "err_day": 'Пошкоджені дані за {day} у time_log.json',
        "err_log": 'Файл time_log.json має невірний формат',
        "break_msg": 'Ви за ПК вже {m} хв без перерви. Час трохи відпочити.',
        "of_cat": 'категорії «{name}»',
        "lim_done": 'Денний ліміт {name} вичерпано ({limit})',
        "lim_left": 'До ліміту {name} залишилось {left}',
        "daily_limit": 'Денний ліміт',
        "h_unit": 'год',
        "m_unit": 'хв',
        "lim_off": '0 год 0 хв вимикає ліміт',
        "lim_bad": 'Введіть час до 24 годин',
        "save": 'Зберегти',
        "cancel": 'Скасувати',
        "lim_del": 'Видалити ліміт',
        "cat_limits": 'Ліміти категорій',
        "cat_limits_more": 'Ліміти категорій…',
        "no_cats": 'Ще немає категорій.\nДодайте категорію, щоб керувати лімітами',
        "cat": 'Категорія',
        "cat_menu": 'Категорія…',
        "cat_delete": 'Видалити категорію',
        "cat_add": '＋ Додати свою категорію…',
        "cat_hint": 'ПКМ по категорії: видалити',
        "cat_new": 'Нова категорія',
        "cat_color": 'Колір категорії',
        "create": 'Створити',
        "cat_len": 'Назва: від 1 до 24 символів',
        "cat_exists": 'Така категорія вже є',
        "cat_max": 'Можна додати не більше {n} категорій',
        "pick": 'Обрати',
        "ok": 'Гаразд',
        "settings": 'Налаштування',
        "enabled": 'Увімкнено',
        "disabled": 'Вимкнено',
        "break_label": 'Нагадувати про перерву',
        "m30": '30 хв',
        "h1": '1 год',
        "h15": '1.5 год',
        "h2": '2 год',
        "custom_min": 'Своє, хв:',
        "apply": 'Застосувати',
        "export": 'Експорт',
        "import": 'Імпорт',
        "language": 'Мова',
        "no_period": 'За цей період немає даних.',
        "save_fail": 'Не вдалося зберегти файл:\n{error}',
        "import_title": 'Імпорт статистики',
        "read_fail": 'Не вдалося прочитати файл.\n{error}',
        "import_ask": "Записів: {n}  •  днів: {days}\n\nОб'єднати: залишити більший час.\nЗамінити: взяти час із файлу.\nІнші дні та програми не зміняться.",
        "replace": 'Замінити',
        "merge": "Об'єднати",
        "import_fail": 'Імпорт не виконано.\n{error}',
        "imported": 'Імпортовано записів: {n}, днів: {days}.\nОновлено значень часу: {changed}.',
        "open_stats": 'Відкрити статистику',
        "theme_menu": 'Тема оформлення',
        "hidden_apps": 'Сховані програми',
        "settings_export": 'Налаштування та експорт',
        "exit": 'Вихід',
        "hidden_btn": 'Сховані ({n})',
        "not_found": 'Нічого не знайдено',
        "list_empty": 'Список порожній',
        "restore": 'Повернути',
        "restore_all": 'Повернути все',
        "hidden_title": 'Сховані з трекінгу ({n})',
        "search_hint": 'Пошук за назвою або .exe',
        "rename_title": 'Перейменувати програму',
        "merge_with": "Об'єднати «{name}» з:",
        "rename": 'Перейменувати…',
        "merge_menu": "Об'єднати з…",
        "split": "Роз'єднати ({n})",
        "reset_name": 'Скинути назву',
        "set_limit": 'Встановити ліміт…',
        "hide": 'Сховати з трекінгу',
        "no_day": 'Немає даних за цей день',
        "no_week": 'Немає даних за цей тиждень',
        "cat_empty": 'У цій категорії тут порожньо',
    },
    "en": {
        "_name": 'English',
        "app_title": 'Screen Time',
        "theme_dark": 'Dark',
        "theme_light": 'Light',
        "theme_glass": 'Glass',
        "theme_glass_full": 'Transparent (Glass)',
        "theme_btn": 'Theme: {name}',
        "weekdays": 'Mo Tu We Th Fr Sa Su',
        "months": 'January February March April May June July August September October November December',
        "notepad": 'Notepad',
        "cat_work": 'Work / Code',
        "cat_browser": 'Browser',
        "cat_games": 'Games',
        "cat_chat": 'Communication',
        "no_cat": 'Uncategorized',
        "all_cats": 'All categories',
        "day": 'Day',
        "week": 'Week',
        "today": 'Today',
        "yesterday": 'Yesterday',
        "last7": 'Last 7 days ({start} – {end})',
        "min0": '0 min',
        "min": '{m} min',
        "hmin": '{h} h {m:02d} min',
        "lim_hm": '{h}h {m}m',
        "lim_h": '{h}h',
        "lim_m": '{m}m',
        "lim_sample": '23h 59m / 24h',
        "sort_time": '↓ By time',
        "sort_name": 'A–Z',
        "avg": 'avg {time}',
        "week_sub": 'Daily avg  •  Week total: {time}{trend}',
        "week_cat": 'Week total in selected category',
        "err_cols": 'Missing columns date;app;seconds',
        "err_list": 'Expected a list of records',
        "err_ext": 'Only .csv and .json are supported',
        "err_row": 'Error in record #{number}',
        "err_empty": 'The file has no records',
        "err_day": 'Corrupted data for {day} in time_log.json',
        "err_log": 'time_log.json has an invalid format',
        "break_msg": 'You have been at the PC for {m} min without a break. Time to rest.',
        "of_cat": 'for category “{name}”',
        "lim_done": 'Daily limit {name} reached ({limit})',
        "lim_left": '{left} left until the limit {name}',
        "daily_limit": 'Daily limit',
        "h_unit": 'h',
        "m_unit": 'min',
        "lim_off": '0 h 0 min turns the limit off',
        "lim_bad": 'Enter a time up to 24 hours',
        "save": 'Save',
        "cancel": 'Cancel',
        "lim_del": 'Remove limit',
        "cat_limits": 'Category limits',
        "cat_limits_more": 'Category limits…',
        "no_cats": 'No categories yet.\nAdd one to manage limits',
        "cat": 'Category',
        "cat_menu": 'Category…',
        "cat_delete": 'Delete category',
        "cat_add": '＋ Add your own category…',
        "cat_hint": 'Right-click a category to delete',
        "cat_new": 'New category',
        "cat_color": 'Category color',
        "create": 'Create',
        "cat_len": 'Name: 1 to 24 characters',
        "cat_exists": 'This category already exists',
        "cat_max": 'You can add up to {n} categories',
        "pick": 'Select',
        "ok": 'OK',
        "settings": 'Settings',
        "enabled": 'On',
        "disabled": 'Off',
        "break_label": 'Break reminder',
        "m30": '30 min',
        "h1": '1 h',
        "h15": '1.5 h',
        "h2": '2 h',
        "custom_min": 'Custom, min:',
        "apply": 'Apply',
        "export": 'Export',
        "import": 'Import',
        "language": 'Language',
        "no_period": 'No data for this period.',
        "save_fail": 'Could not save the file:\n{error}',
        "import_title": 'Import statistics',
        "read_fail": 'Could not read the file.\n{error}',
        "import_ask": 'Records: {n}  •  days: {days}\n\nMerge: keep the larger time.\nReplace: use the time from the file.\nOther days and apps stay unchanged.',
        "replace": 'Replace',
        "merge": 'Merge',
        "import_fail": 'Import failed.\n{error}',
        "imported": 'Records imported: {n}, days: {days}.\nTime values updated: {changed}.',
        "open_stats": 'Open statistics',
        "theme_menu": 'Theme',
        "hidden_apps": 'Hidden apps',
        "settings_export": 'Settings and export',
        "exit": 'Exit',
        "hidden_btn": 'Hidden ({n})',
        "not_found": 'Nothing found',
        "list_empty": 'The list is empty',
        "restore": 'Restore',
        "restore_all": 'Restore all',
        "hidden_title": 'Hidden from tracking ({n})',
        "search_hint": 'Search by name or .exe',
        "rename_title": 'Rename app',
        "merge_with": 'Merge “{name}” with:',
        "rename": 'Rename…',
        "merge_menu": 'Merge with…',
        "split": 'Split ({n})',
        "reset_name": 'Reset name',
        "set_limit": 'Set limit…',
        "hide": 'Hide from tracking',
        "no_day": 'No data for this day',
        "no_week": 'No data for this week',
        "cat_empty": 'Nothing in this category here',
    },
    "pl": {
        "_name": 'Polski',
        "app_title": 'Czas ekranowy',
        "theme_dark": 'Ciemny',
        "theme_light": 'Jasny',
        "theme_glass": 'Szklany',
        "theme_glass_full": 'Przezroczysty (Glass)',
        "theme_btn": 'Motyw: {name}',
        "weekdays": 'Pn Wt Śr Cz Pt So Nd',
        "months": 'Styczeń Luty Marzec Kwiecień Maj Czerwiec Lipiec Sierpień Wrzesień Październik Listopad Grudzień',
        "notepad": 'Notatnik',
        "cat_work": 'Praca / Kod',
        "cat_browser": 'Przeglądarka',
        "cat_games": 'Gry',
        "cat_chat": 'Komunikacja',
        "no_cat": 'Bez kategorii',
        "all_cats": 'Wszystkie kategorie',
        "day": 'Dzień',
        "week": 'Tydzień',
        "today": 'Dzisiaj',
        "yesterday": 'Wczoraj',
        "last7": 'Ostatnie 7 dni ({start} – {end})',
        "min0": '0 min',
        "min": '{m} min',
        "hmin": '{h} godz. {m:02d} min',
        "lim_hm": '{h}h {m}m',
        "lim_h": '{h}h',
        "lim_m": '{m}m',
        "lim_sample": '23h 59m / 24h',
        "sort_time": '↓ Wg czasu',
        "sort_name": 'A–Z',
        "avg": 'śr. {time}',
        "week_sub": 'Średnio dziennie  •  Razem w tygodniu: {time}{trend}',
        "week_cat": 'Razem w tygodniu w wybranej kategorii',
        "err_cols": 'Brak kolumn date;app;seconds',
        "err_list": 'Oczekiwano listy wpisów',
        "err_ext": 'Obsługiwane są tylko .csv i .json',
        "err_row": 'Błąd we wpisie nr {number}',
        "err_empty": 'Plik nie zawiera wpisów',
        "err_day": 'Uszkodzone dane z dnia {day} w time_log.json',
        "err_log": 'Nieprawidłowy format pliku time_log.json',
        "break_msg": 'Pracujesz przy komputerze już {m} min bez przerwy. Czas odpocząć.',
        "of_cat": 'kategorii „{name}”',
        "lim_done": 'Dzienny limit {name} wyczerpany ({limit})',
        "lim_left": 'Do limitu {name} pozostało {left}',
        "daily_limit": 'Limit dzienny',
        "h_unit": 'godz.',
        "m_unit": 'min',
        "lim_off": '0 godz. 0 min wyłącza limit',
        "lim_bad": 'Podaj czas do 24 godzin',
        "save": 'Zapisz',
        "cancel": 'Anuluj',
        "lim_del": 'Usuń limit',
        "cat_limits": 'Limity kategorii',
        "cat_limits_more": 'Limity kategorii…',
        "no_cats": 'Brak kategorii.\nDodaj kategorię, aby ustawiać limity',
        "cat": 'Kategoria',
        "cat_menu": 'Kategoria…',
        "cat_delete": 'Usuń kategorię',
        "cat_add": '＋ Dodaj własną kategorię…',
        "cat_hint": 'PPM na kategorii: usuń',
        "cat_new": 'Nowa kategoria',
        "cat_color": 'Kolor kategorii',
        "create": 'Utwórz',
        "cat_len": 'Nazwa: od 1 do 24 znaków',
        "cat_exists": 'Taka kategoria już istnieje',
        "cat_max": 'Maksymalna liczba własnych kategorii: {n}',
        "pick": 'Wybierz',
        "ok": 'OK',
        "settings": 'Ustawienia',
        "enabled": 'Włączone',
        "disabled": 'Wyłączone',
        "break_label": 'Przypomnienie o przerwie',
        "m30": '30 min',
        "h1": '1 godz.',
        "h15": '1,5 godz.',
        "h2": '2 godz.',
        "custom_min": 'Własne, min:',
        "apply": 'Zastosuj',
        "export": 'Eksport',
        "import": 'Import',
        "language": 'Język',
        "no_period": 'Brak danych z tego okresu.',
        "save_fail": 'Nie udało się zapisać pliku:\n{error}',
        "import_title": 'Import statystyk',
        "read_fail": 'Nie udało się odczytać pliku.\n{error}',
        "import_ask": 'Wpisy: {n}  •  dni: {days}\n\nPołącz: zachowaj dłuższy czas.\nZastąp: weź czas z pliku.\nInne dni i programy bez zmian.',
        "replace": 'Zastąp',
        "merge": 'Połącz',
        "import_fail": 'Import się nie powiódł.\n{error}',
        "imported": 'Zaimportowane wpisy: {n}, dni: {days}.\nZaktualizowane wartości czasu: {changed}.',
        "open_stats": 'Otwórz statystyki',
        "theme_menu": 'Motyw',
        "hidden_apps": 'Ukryte programy',
        "settings_export": 'Ustawienia i eksport',
        "exit": 'Zakończ',
        "hidden_btn": 'Ukryte ({n})',
        "not_found": 'Nic nie znaleziono',
        "list_empty": 'Lista jest pusta',
        "restore": 'Przywróć',
        "restore_all": 'Przywróć wszystkie',
        "hidden_title": 'Ukryte programy ({n})',
        "search_hint": 'Szukaj po nazwie lub .exe',
        "rename_title": 'Zmień nazwę programu',
        "merge_with": 'Połącz „{name}” z:',
        "rename": 'Zmień nazwę…',
        "merge_menu": 'Połącz z…',
        "split": 'Rozdziel ({n})',
        "reset_name": 'Przywróć nazwę',
        "set_limit": 'Ustaw limit…',
        "hide": 'Ukryj i nie śledź',
        "no_day": 'Brak danych z tego dnia',
        "no_week": 'Brak danych z tego tygodnia',
        "cat_empty": 'Brak pozycji w tej kategorii',
    },
    "de": {
        "_name": 'Deutsch',
        "app_title": 'Bildschirmzeit',
        "theme_dark": 'Dunkel',
        "theme_light": 'Hell',
        "theme_glass": 'Glas',
        "theme_glass_full": 'Transparent (Glas)',
        "theme_btn": 'Design: {name}',
        "weekdays": 'Mo Di Mi Do Fr Sa So',
        "months": 'Januar Februar März April Mai Juni Juli August September Oktober November Dezember',
        "notepad": 'Editor',
        "cat_work": 'Arbeit / Code',
        "cat_browser": 'Browser',
        "cat_games": 'Spiele',
        "cat_chat": 'Kommunikation',
        "no_cat": 'Ohne Kategorie',
        "all_cats": 'Alle Kategorien',
        "day": 'Tag',
        "week": 'Woche',
        "today": 'Heute',
        "yesterday": 'Gestern',
        "last7": 'Letzte 7 Tage ({start} – {end})',
        "min0": '0 Min.',
        "min": '{m} Min.',
        "hmin": '{h} Std. {m:02d} Min.',
        "lim_hm": '{h}h {m}m',
        "lim_h": '{h}h',
        "lim_m": '{m}m',
        "lim_sample": '23h 59m / 24h',
        "sort_time": '↓ Nach Zeit',
        "sort_name": 'A–Z',
        "avg": 'Ø {time}',
        "week_sub": 'Ø pro Tag  •  Woche gesamt: {time}{trend}',
        "week_cat": 'Woche gesamt in dieser Kategorie',
        "err_cols": 'Spalten date;app;seconds fehlen',
        "err_list": 'Liste von Einträgen erwartet',
        "err_ext": 'Nur .csv und .json werden unterstützt',
        "err_row": 'Fehler in Eintrag Nr. {number}',
        "err_empty": 'Die Datei enthält keine Einträge',
        "err_day": 'Beschädigte Daten für {day} in time_log.json',
        "err_log": 'time_log.json hat ein ungültiges Format',
        "break_msg": 'Seit {m} Min. ohne Pause am PC. Zeit für eine Erholung.',
        "of_cat": 'für Kategorie „{name}“',
        "lim_done": 'Tageslimit {name} erreicht ({limit})',
        "lim_left": 'Noch {left} bis zum Limit {name}',
        "daily_limit": 'Tageslimit',
        "h_unit": 'Std.',
        "m_unit": 'Min.',
        "lim_off": '0 Std. 0 Min. schaltet das Limit aus',
        "lim_bad": 'Zeit bis 24 Stunden eingeben',
        "save": 'Speichern',
        "cancel": 'Abbrechen',
        "lim_del": 'Limit löschen',
        "cat_limits": 'Kategorielimits',
        "cat_limits_more": 'Kategorielimits…',
        "no_cats": 'Noch keine Kategorien.\nFür Limits eine Kategorie anlegen',
        "cat": 'Kategorie',
        "cat_menu": 'Kategorie…',
        "cat_delete": 'Kategorie löschen',
        "cat_add": '＋ Eigene Kategorie…',
        "cat_hint": 'Rechtsklick auf Kategorie: löschen',
        "cat_new": 'Neue Kategorie',
        "cat_color": 'Kategoriefarbe',
        "create": 'Erstellen',
        "cat_len": 'Name: 1 bis 24 Zeichen',
        "cat_exists": 'Diese Kategorie gibt es schon',
        "cat_max": 'Höchstens {n} eigene Kategorien',
        "pick": 'Wählen',
        "ok": 'OK',
        "settings": 'Einstellungen',
        "enabled": 'Ein',
        "disabled": 'Aus',
        "break_label": 'Pausenerinnerung',
        "m30": '30 Min.',
        "h1": '1 Std.',
        "h15": '1,5 Std.',
        "h2": '2 Std.',
        "custom_min": 'Eigene, Min.:',
        "apply": 'Anwenden',
        "export": 'Export',
        "import": 'Import',
        "language": 'Sprache',
        "no_period": 'Keine Daten für diesen Zeitraum.',
        "save_fail": 'Datei nicht gespeichert:\n{error}',
        "import_title": 'Statistik importieren',
        "read_fail": 'Datei nicht lesbar.\n{error}',
        "import_ask": 'Einträge: {n}  •  Tage: {days}\n\nVereinen: längere Zeit behalten.\nErsetzen: Zeit aus der Datei.\nAndere Tage und Apps bleiben gleich.',
        "replace": 'Ersetzen',
        "merge": 'Vereinen',
        "import_fail": 'Import fehlgeschlagen.\n{error}',
        "imported": 'Importierte Einträge: {n}, Tage: {days}.\nGeänderte Zeitwerte: {changed}.',
        "open_stats": 'Statistik öffnen',
        "theme_menu": 'Design',
        "hidden_apps": 'Versteckte Apps',
        "settings_export": 'Einstellungen und Export',
        "exit": 'Beenden',
        "hidden_btn": 'Versteckt ({n})',
        "not_found": 'Nichts gefunden',
        "list_empty": 'Die Liste ist leer',
        "restore": 'Einblenden',
        "restore_all": 'Alle einblenden',
        "hidden_title": 'Versteckte Apps ({n})',
        "search_hint": 'Nach Name oder .exe suchen',
        "rename_title": 'App umbenennen',
        "merge_with": '„{name}“ vereinen mit:',
        "rename": 'Umbenennen…',
        "merge_menu": 'Vereinen mit…',
        "split": 'Trennen ({n})',
        "reset_name": 'Name zurücksetzen',
        "set_limit": 'Limit festlegen…',
        "hide": 'Nicht mehr erfassen',
        "no_day": 'Keine Daten für diesen Tag',
        "no_week": 'Keine Daten für diese Woche',
        "cat_empty": 'In dieser Kategorie ist nichts',
    },
    "it": {
        "_name": 'Italiano',
        "app_title": 'Tempo di utilizzo',
        "theme_dark": 'Scuro',
        "theme_light": 'Chiaro',
        "theme_glass": 'Vetro',
        "theme_glass_full": 'Trasparente (Glass)',
        "theme_btn": 'Tema: {name}',
        "weekdays": 'Lu Ma Me Gi Ve Sa Do',
        "months": 'Gennaio Febbraio Marzo Aprile Maggio Giugno Luglio Agosto Settembre Ottobre Novembre Dicembre',
        "notepad": 'Blocco note',
        "cat_work": 'Lavoro / Codice',
        "cat_browser": 'Browser',
        "cat_games": 'Giochi',
        "cat_chat": 'Comunicazione',
        "no_cat": 'Senza categoria',
        "all_cats": 'Tutte le categorie',
        "day": 'Giorno',
        "week": 'Settimana',
        "today": 'Oggi',
        "yesterday": 'Ieri',
        "last7": 'Ultimi 7 giorni ({start} – {end})',
        "min0": '0 min',
        "min": '{m} min',
        "hmin": '{h} h {m:02d} min',
        "lim_hm": '{h}h {m}m',
        "lim_h": '{h}h',
        "lim_m": '{m}m',
        "lim_sample": '23h 59m / 24h',
        "sort_time": '↓ Per tempo',
        "sort_name": 'A–Z',
        "avg": 'media {time}',
        "week_sub": 'Media al giorno  •  Totale settimana: {time}{trend}',
        "week_cat": 'Totale settimana nella categoria scelta',
        "err_cols": 'Mancano le colonne date;app;seconds',
        "err_list": 'È previsto un elenco di voci',
        "err_ext": 'Sono supportati solo .csv e .json',
        "err_row": 'Errore nella voce n. {number}',
        "err_empty": 'Il file non contiene voci',
        "err_day": 'Dati danneggiati per {day} in time_log.json',
        "err_log": 'Formato di time_log.json non valido',
        "break_msg": 'Sei al PC da {m} min senza pause. È ora di riposare.',
        "of_cat": 'della categoria “{name}”',
        "lim_done": 'Limite giornaliero {name} raggiunto ({limit})',
        "lim_left": 'Restano {left} al limite {name}',
        "daily_limit": 'Limite giornaliero',
        "h_unit": 'h',
        "m_unit": 'min',
        "lim_off": '0 h 0 min disattiva il limite',
        "lim_bad": 'Inserisci un tempo fino a 24 ore',
        "save": 'Salva',
        "cancel": 'Annulla',
        "lim_del": 'Rimuovi limite',
        "cat_limits": 'Limiti categorie',
        "cat_limits_more": 'Limiti categorie…',
        "no_cats": 'Nessuna categoria.\nAggiungine una per gestire i limiti',
        "cat": 'Categoria',
        "cat_menu": 'Categoria…',
        "cat_delete": 'Elimina categoria',
        "cat_add": '＋ Aggiungi categoria…',
        "cat_hint": 'Clic destro su una categoria: elimina',
        "cat_new": 'Nuova categoria',
        "cat_color": 'Colore categoria',
        "create": 'Crea',
        "cat_len": 'Nome: da 1 a 24 caratteri',
        "cat_exists": 'Questa categoria esiste già',
        "cat_max": 'Puoi aggiungere al massimo {n} categorie',
        "pick": 'Scegli',
        "ok": 'OK',
        "settings": 'Impostazioni',
        "enabled": 'Attivo',
        "disabled": 'Spento',
        "break_label": 'Promemoria pausa',
        "m30": '30 min',
        "h1": '1 h',
        "h15": '1,5 h',
        "h2": '2 h',
        "custom_min": 'Altro, min:',
        "apply": 'Applica',
        "export": 'Esporta',
        "import": 'Importa',
        "language": 'Lingua',
        "no_period": 'Nessun dato per questo periodo.',
        "save_fail": 'Impossibile salvare il file:\n{error}',
        "import_title": 'Importa statistiche',
        "read_fail": 'Impossibile leggere il file.\n{error}',
        "import_ask": 'Voci: {n}  •  giorni: {days}\n\nUnisci: tieni il tempo maggiore.\nSostituisci: usa il tempo del file.\nAltri giorni e app restano invariati.',
        "replace": 'Sostituisci',
        "merge": 'Unisci',
        "import_fail": 'Importazione non riuscita.\n{error}',
        "imported": 'Voci importate: {n}, giorni: {days}.\nValori di tempo aggiornati: {changed}.',
        "open_stats": 'Apri statistiche',
        "theme_menu": 'Tema',
        "hidden_apps": 'App nascoste',
        "settings_export": 'Impostazioni ed esportazione',
        "exit": 'Esci',
        "hidden_btn": 'Nascoste ({n})',
        "not_found": 'Nessun risultato',
        "list_empty": 'L’elenco è vuoto',
        "restore": 'Mostra',
        "restore_all": 'Mostra tutte',
        "hidden_title": 'App nascoste ({n})',
        "search_hint": 'Cerca per nome o .exe',
        "rename_title": 'Rinomina app',
        "merge_with": 'Unisci “{name}” con:',
        "rename": 'Rinomina…',
        "merge_menu": 'Unisci con…',
        "split": 'Separa ({n})',
        "reset_name": 'Ripristina nome',
        "set_limit": 'Imposta limite…',
        "hide": 'Non monitorare',
        "no_day": 'Nessun dato per questo giorno',
        "no_week": 'Nessun dato per questa settimana',
        "cat_empty": 'Niente in questa categoria',
    },
    "fr": {
        "_name": 'Français',
        "app_title": 'Temps d’écran',
        "theme_dark": 'Sombre',
        "theme_light": 'Clair',
        "theme_glass": 'Verre',
        "theme_glass_full": 'Transparent (Glass)',
        "theme_btn": 'Thème : {name}',
        "weekdays": 'Lu Ma Me Je Ve Sa Di',
        "months": 'Janvier Février Mars Avril Mai Juin Juillet Août Septembre Octobre Novembre Décembre',
        "notepad": 'Bloc-notes',
        "cat_work": 'Travail / Code',
        "cat_browser": 'Navigateur',
        "cat_games": 'Jeux',
        "cat_chat": 'Communication',
        "no_cat": 'Sans catégorie',
        "all_cats": 'Toutes les catégories',
        "day": 'Jour',
        "week": 'Semaine',
        "today": 'Aujourd’hui',
        "yesterday": 'Hier',
        "last7": '7 derniers jours ({start} – {end})',
        "min0": '0 min',
        "min": '{m} min',
        "hmin": '{h} h {m:02d} min',
        "lim_hm": '{h}h {m}m',
        "lim_h": '{h}h',
        "lim_m": '{m}m',
        "lim_sample": '23h 59m / 24h',
        "sort_time": '↓ Par durée',
        "sort_name": 'A–Z',
        "avg": 'moy. {time}',
        "week_sub": 'Moyenne par jour  •  Total semaine : {time}{trend}',
        "week_cat": 'Total semaine dans la catégorie choisie',
        "err_cols": 'Colonnes date;app;seconds manquantes',
        "err_list": 'Une liste d’entrées est attendue',
        "err_ext": 'Seuls .csv et .json sont acceptés',
        "err_row": 'Erreur dans l’entrée n° {number}',
        "err_empty": 'Le fichier ne contient aucune entrée',
        "err_day": 'Données corrompues pour le {day} dans time_log.json',
        "err_log": 'Format de time_log.json non valide',
        "break_msg": 'Sur le PC depuis {m} min sans pause. Il est temps de souffler.',
        "of_cat": 'de la catégorie « {name} »',
        "lim_done": 'Limite quotidienne {name} atteinte ({limit})',
        "lim_left": 'Encore {left} avant la limite {name}',
        "daily_limit": 'Limite quotidienne',
        "h_unit": 'h',
        "m_unit": 'min',
        "lim_off": '0 h 0 min désactive la limite',
        "lim_bad": 'Saisissez une durée jusqu’à 24 heures',
        "save": 'Enregistrer',
        "cancel": 'Annuler',
        "lim_del": 'Supprimer',
        "cat_limits": 'Limites par catégorie',
        "cat_limits_more": 'Limites par catégorie…',
        "no_cats": 'Aucune catégorie.\nAjoutez-en une pour gérer les limites',
        "cat": 'Catégorie',
        "cat_menu": 'Catégorie…',
        "cat_delete": 'Supprimer la catégorie',
        "cat_add": '＋ Ajouter une catégorie…',
        "cat_hint": 'Clic droit sur une catégorie : supprimer',
        "cat_new": 'Nouvelle catégorie',
        "cat_color": 'Couleur de catégorie',
        "create": 'Créer',
        "cat_len": 'Nom : de 1 à 24 caractères',
        "cat_exists": 'Cette catégorie existe déjà',
        "cat_max": 'Vous pouvez ajouter {n} catégories au maximum',
        "pick": 'Choisir',
        "ok": 'OK',
        "settings": 'Paramètres',
        "enabled": 'Activé',
        "disabled": 'Désactivé',
        "break_label": 'Rappel de pause',
        "m30": '30 min',
        "h1": '1 h',
        "h15": '1,5 h',
        "h2": '2 h',
        "custom_min": 'Autre, min :',
        "apply": 'Appliquer',
        "export": 'Exporter',
        "import": 'Importer',
        "language": 'Langue',
        "no_period": 'Aucune donnée pour cette période.',
        "save_fail": 'Impossible d’enregistrer le fichier :\n{error}',
        "import_title": 'Importer des statistiques',
        "read_fail": 'Impossible de lire le fichier.\n{error}',
        "import_ask": 'Entrées : {n}  •  jours : {days}\n\nFusionner : garder la durée la plus longue.\nRemplacer : prendre celle du fichier.\nLe reste ne change pas.',
        "replace": 'Remplacer',
        "merge": 'Fusionner',
        "import_fail": 'Échec de l’importation.\n{error}',
        "imported": 'Entrées importées : {n}, jours : {days}.\nDurées mises à jour : {changed}.',
        "open_stats": 'Ouvrir les statistiques',
        "theme_menu": 'Thème',
        "hidden_apps": 'Applis masquées',
        "settings_export": 'Paramètres et export',
        "exit": 'Quitter',
        "hidden_btn": 'Masquées ({n})',
        "not_found": 'Aucun résultat',
        "list_empty": 'La liste est vide',
        "restore": 'Afficher',
        "restore_all": 'Tout afficher',
        "hidden_title": 'Applis masquées ({n})',
        "search_hint": 'Rechercher par nom ou .exe',
        "rename_title": 'Renommer l’appli',
        "merge_with": 'Fusionner « {name} » avec :',
        "rename": 'Renommer…',
        "merge_menu": 'Fusionner avec…',
        "split": 'Séparer ({n})',
        "reset_name": 'Rétablir le nom',
        "set_limit": 'Définir une limite…',
        "hide": 'Ne plus suivre',
        "no_day": 'Aucune donnée pour ce jour',
        "no_week": 'Aucune donnée pour cette semaine',
        "cat_empty": 'Rien dans cette catégorie',
    },
    "es": {
        "_name": 'Español',
        "app_title": 'Tiempo de pantalla',
        "theme_dark": 'Oscuro',
        "theme_light": 'Claro',
        "theme_glass": 'Cristal',
        "theme_glass_full": 'Transparente (Glass)',
        "theme_btn": 'Tema: {name}',
        "weekdays": 'Lu Ma Mi Ju Vi Sá Do',
        "months": 'Enero Febrero Marzo Abril Mayo Junio Julio Agosto Septiembre Octubre Noviembre Diciembre',
        "notepad": 'Bloc de notas',
        "cat_work": 'Trabajo / Código',
        "cat_browser": 'Navegador',
        "cat_games": 'Juegos',
        "cat_chat": 'Comunicación',
        "no_cat": 'Sin categoría',
        "all_cats": 'Todas las categorías',
        "day": 'Día',
        "week": 'Semana',
        "today": 'Hoy',
        "yesterday": 'Ayer',
        "last7": 'Últimos 7 días ({start} – {end})',
        "min0": '0 min',
        "min": '{m} min',
        "hmin": '{h} h {m:02d} min',
        "lim_hm": '{h}h {m}m',
        "lim_h": '{h}h',
        "lim_m": '{m}m',
        "lim_sample": '23h 59m / 24h',
        "sort_time": '↓ Por tiempo',
        "sort_name": 'A–Z',
        "avg": 'media {time}',
        "week_sub": 'Media diaria  •  Total semanal: {time}{trend}',
        "week_cat": 'Total semanal en la categoría elegida',
        "err_cols": 'Faltan las columnas date;app;seconds',
        "err_list": 'Se esperaba una lista de registros',
        "err_ext": 'Solo se admiten .csv y .json',
        "err_row": 'Error en el registro n.º {number}',
        "err_empty": 'El archivo no contiene registros',
        "err_day": 'Datos dañados del {day} en time_log.json',
        "err_log": 'Formato no válido de time_log.json',
        "break_msg": 'Llevas {m} min en el PC sin pausa. Es hora de descansar.',
        "of_cat": 'de la categoría «{name}»',
        "lim_done": 'Límite diario {name} alcanzado ({limit})',
        "lim_left": 'Quedan {left} para el límite {name}',
        "daily_limit": 'Límite diario',
        "h_unit": 'h',
        "m_unit": 'min',
        "lim_off": '0 h 0 min desactiva el límite',
        "lim_bad": 'Introduce un tiempo de hasta 24 horas',
        "save": 'Guardar',
        "cancel": 'Cancelar',
        "lim_del": 'Quitar límite',
        "cat_limits": 'Límites por categoría',
        "cat_limits_more": 'Límites por categoría…',
        "no_cats": 'Aún no hay categorías.\nAñade una para gestionar límites',
        "cat": 'Categoría',
        "cat_menu": 'Categoría…',
        "cat_delete": 'Eliminar categoría',
        "cat_add": '＋ Añadir categoría…',
        "cat_hint": 'Clic derecho en una categoría: eliminar',
        "cat_new": 'Nueva categoría',
        "cat_color": 'Color de categoría',
        "create": 'Crear',
        "cat_len": 'Nombre: de 1 a 24 caracteres',
        "cat_exists": 'Esa categoría ya existe',
        "cat_max": 'Puedes añadir {n} categorías como máximo',
        "pick": 'Elegir',
        "ok": 'Aceptar',
        "settings": 'Ajustes',
        "enabled": 'Activado',
        "disabled": 'Desactivado',
        "break_label": 'Aviso de pausa',
        "m30": '30 min',
        "h1": '1 h',
        "h15": '1,5 h',
        "h2": '2 h',
        "custom_min": 'Otro, min:',
        "apply": 'Aplicar',
        "export": 'Exportar',
        "import": 'Importar',
        "language": 'Idioma',
        "no_period": 'No hay datos de este periodo.',
        "save_fail": 'No se pudo guardar el archivo:\n{error}',
        "import_title": 'Importar estadísticas',
        "read_fail": 'No se pudo leer el archivo.\n{error}',
        "import_ask": 'Registros: {n}  •  días: {days}\n\nCombinar: conservar el tiempo mayor.\nReemplazar: usar el del archivo.\nLo demás no cambia.',
        "replace": 'Reemplazar',
        "merge": 'Combinar',
        "import_fail": 'Error al importar.\n{error}',
        "imported": 'Registros importados: {n}, días: {days}.\nTiempos actualizados: {changed}.',
        "open_stats": 'Abrir estadísticas',
        "theme_menu": 'Tema',
        "hidden_apps": 'Apps ocultas',
        "settings_export": 'Ajustes y exportación',
        "exit": 'Salir',
        "hidden_btn": 'Ocultas ({n})',
        "not_found": 'Sin resultados',
        "list_empty": 'La lista está vacía',
        "restore": 'Mostrar',
        "restore_all": 'Mostrar todo',
        "hidden_title": 'Apps ocultas ({n})',
        "search_hint": 'Buscar por nombre o .exe',
        "rename_title": 'Cambiar nombre de la app',
        "merge_with": 'Combinar «{name}» con:',
        "rename": 'Cambiar nombre…',
        "merge_menu": 'Combinar con…',
        "split": 'Separar ({n})',
        "reset_name": 'Restablecer nombre',
        "set_limit": 'Poner límite…',
        "hide": 'Dejar de registrar',
        "no_day": 'No hay datos de este día',
        "no_week": 'No hay datos de esta semana',
        "cat_empty": 'Nada en esta categoría',
    },
    "pt": {
        "_name": 'Português',
        "app_title": 'Tempo de tela',
        "theme_dark": 'Escuro',
        "theme_light": 'Claro',
        "theme_glass": 'Vidro',
        "theme_glass_full": 'Transparente (Glass)',
        "theme_btn": 'Tema: {name}',
        "weekdays": 'Seg Ter Qua Qui Sex Sáb Dom',
        "months": 'Janeiro Fevereiro Março Abril Maio Junho Julho Agosto Setembro Outubro Novembro Dezembro',
        "notepad": 'Bloco de Notas',
        "cat_work": 'Trabalho / Código',
        "cat_browser": 'Navegador',
        "cat_games": 'Jogos',
        "cat_chat": 'Comunicação',
        "no_cat": 'Sem categoria',
        "all_cats": 'Todas as categorias',
        "day": 'Dia',
        "week": 'Semana',
        "today": 'Hoje',
        "yesterday": 'Ontem',
        "last7": 'Últimos 7 dias ({start} – {end})',
        "min0": '0 min',
        "min": '{m} min',
        "hmin": '{h} h {m:02d} min',
        "lim_hm": '{h}h {m}m',
        "lim_h": '{h}h',
        "lim_m": '{m}m',
        "lim_sample": '23h 59m / 24h',
        "sort_time": '↓ Por tempo',
        "sort_name": 'A–Z',
        "avg": 'média {time}',
        "week_sub": 'Média diária  •  Total da semana: {time}{trend}',
        "week_cat": 'Total da semana na categoria escolhida',
        "err_cols": 'Faltam as colunas date;app;seconds',
        "err_list": 'Era esperada uma lista de registros',
        "err_ext": 'Apenas .csv e .json são aceitos',
        "err_row": 'Erro no registro nº {number}',
        "err_empty": 'O arquivo não contém registros',
        "err_day": 'Dados corrompidos de {day} em time_log.json',
        "err_log": 'Formato inválido de time_log.json',
        "break_msg": 'Você está no PC há {m} min sem pausa. Hora de descansar.',
        "of_cat": 'da categoria “{name}”',
        "lim_done": 'Limite diário {name} atingido ({limit})',
        "lim_left": 'Faltam {left} para o limite {name}',
        "daily_limit": 'Limite diário',
        "h_unit": 'h',
        "m_unit": 'min',
        "lim_off": '0 h 0 min desativa o limite',
        "lim_bad": 'Informe um tempo de até 24 horas',
        "save": 'Salvar',
        "cancel": 'Cancelar',
        "lim_del": 'Remover limite',
        "cat_limits": 'Limites por categoria',
        "cat_limits_more": 'Limites por categoria…',
        "no_cats": 'Ainda não há categorias.\nAdicione uma para gerenciar limites',
        "cat": 'Categoria',
        "cat_menu": 'Categoria…',
        "cat_delete": 'Excluir categoria',
        "cat_add": '＋ Adicionar categoria…',
        "cat_hint": 'Clique direito na categoria: excluir',
        "cat_new": 'Nova categoria',
        "cat_color": 'Cor da categoria',
        "create": 'Criar',
        "cat_len": 'Nome: de 1 a 24 caracteres',
        "cat_exists": 'Essa categoria já existe',
        "cat_max": 'Você pode adicionar até {n} categorias',
        "pick": 'Escolher',
        "ok": 'OK',
        "settings": 'Configurações',
        "enabled": 'Ativado',
        "disabled": 'Desativado',
        "break_label": 'Lembrete de pausa',
        "m30": '30 min',
        "h1": '1 h',
        "h15": '1,5 h',
        "h2": '2 h',
        "custom_min": 'Outro, min:',
        "apply": 'Aplicar',
        "export": 'Exportar',
        "import": 'Importar',
        "language": 'Idioma',
        "no_period": 'Não há dados neste período.',
        "save_fail": 'Não foi possível salvar o arquivo:\n{error}',
        "import_title": 'Importar estatísticas',
        "read_fail": 'Não foi possível ler o arquivo.\n{error}',
        "import_ask": 'Registros: {n}  •  dias: {days}\n\nUnir: manter o maior tempo.\nSubstituir: usar o do arquivo.\nO restante não muda.',
        "replace": 'Substituir',
        "merge": 'Unir',
        "import_fail": 'Falha na importação.\n{error}',
        "imported": 'Registros importados: {n}, dias: {days}.\nTempos atualizados: {changed}.',
        "open_stats": 'Abrir estatísticas',
        "theme_menu": 'Tema',
        "hidden_apps": 'Apps ocultos',
        "settings_export": 'Configurações e exportação',
        "exit": 'Sair',
        "hidden_btn": 'Ocultos ({n})',
        "not_found": 'Nada encontrado',
        "list_empty": 'A lista está vazia',
        "restore": 'Mostrar',
        "restore_all": 'Mostrar tudo',
        "hidden_title": 'Apps ocultos ({n})',
        "search_hint": 'Buscar por nome ou .exe',
        "rename_title": 'Renomear app',
        "merge_with": 'Unir “{name}” com:',
        "rename": 'Renomear…',
        "merge_menu": 'Unir com…',
        "split": 'Separar ({n})',
        "reset_name": 'Restaurar nome',
        "set_limit": 'Definir limite…',
        "hide": 'Parar de monitorar',
        "no_day": 'Não há dados neste dia',
        "no_week": 'Não há dados nesta semana',
        "cat_empty": 'Nada nesta categoria',
    },
}

_ICON_KEYS = ("icon_change", "icon_reset", "icon_title", "icon_files", "icon_fail")
for _lang, _texts in {
    "uk": ("Змінити значок…", "Скинути значок", "Виберіть значок", "Зображення",
           "Не вдалося змінити значок.\n{error}"),
    "en": ("Change icon…", "Reset icon", "Choose an icon", "Images",
           "Could not change the icon.\n{error}"),
    "pl": ("Zmień ikonę…", "Przywróć ikonę", "Wybierz ikonę", "Obrazy",
           "Nie udało się zmienić ikony.\n{error}"),
    "de": ("Symbol ändern…", "Symbol zurücksetzen", "Symbol auswählen", "Bilder",
           "Symbol konnte nicht geändert werden.\n{error}"),
    "it": ("Cambia icona…", "Ripristina icona", "Scegli un’icona", "Immagini",
           "Impossibile cambiare l’icona.\n{error}"),
    "fr": ("Changer l’icône…", "Rétablir l’icône", "Choisir une icône", "Images",
           "Impossible de changer l’icône.\n{error}"),
    "es": ("Cambiar icono…", "Restablecer icono", "Elegir un icono", "Imágenes",
           "No se pudo cambiar el icono.\n{error}"),
    "pt": ("Alterar ícone…", "Restaurar ícone", "Escolher um ícone", "Imagens",
           "Não foi possível alterar o ícone.\n{error}"),
}.items():
    TRANSLATIONS[_lang].update(zip(_ICON_KEYS, _texts))

CAT_KEYS = {"Робота / Код": "cat_work", "Браузер": "cat_browser",
            "Ігри": "cat_games", "Спілкування": "cat_chat"}


# [patch:installer-lang-2]
def apply_install_language() -> str | None:
    """The marker exists only right after an install, so it always wins."""
    marker = BASE_DIR / "install_lang.txt"
    try:
        code = marker.read_text(encoding="utf-8-sig").strip().lower()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError):
        applog.log.warning("Cannot read %s", marker, exc_info=True)
        return None
    if code not in TRANSLATIONS:
        applog.log.warning("Unknown installer language %r", code)
        return None
    data = read_json_dict(SETTINGS_PATH)
    data["language"] = data["installer_lang"] = code
    write_json(SETTINGS_PATH, data)
    if read_json_dict(SETTINGS_PATH) == data:
        try:
            marker.unlink()
        except OSError:
            applog.log.warning("Cannot delete %s", marker, exc_info=True)
    else:
        applog.log.warning("Language not saved, will retry on the next launch")
    applog.log.info("Installer language applied: %s", code)
    return code


def detect_language() -> str:
    saved = read_json_dict(SETTINGS_PATH).get("language")
    if saved in TRANSLATIONS:
        return saved
    try:
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        name = locale.windows_locale.get(lang_id, "")
        return next((c for c in ("uk", "pl", "de", "it", "fr", "es", "pt") if name.startswith(c)), "en")
    except Exception:
        return "en"


LANG = detect_language()  # installer choice: see __main__


def tr(key: str, **kwargs) -> str:
    text = TRANSLATIONS.get(LANG, {}).get(key) or TRANSLATIONS["en"].get(key, key)
    return text.format(**kwargs) if kwargs else text


def all_tr(key: str) -> list[str]:
    return [lang[key] for lang in TRANSLATIONS.values() if key in lang]


def cat_label(name: str) -> str:
    """Вбудовані категорії зберігаються під старими ключами, перекладається лише показ."""
    return tr(CAT_KEYS[name]) if name in CAT_KEYS else name


def cat_key(label: str) -> str:
    return next((k for k, v in CAT_KEYS.items() if label in all_tr(v)), label)


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float:
    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000


def load_theme() -> str:
    try:
        with SETTINGS_PATH.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            t = str(raw.get("theme", "dark")).lower()
            if t in THEMES:
                return t
    except Exception:
        pass
    return "dark"


def save_theme(theme_key: str) -> None:
    try:
        data: dict = {}
        if SETTINGS_PATH.is_file():
            with SETTINGS_PATH.open("r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    data = loaded
        data["theme"] = theme_key
        tmp = SETTINGS_PATH.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_PATH)
    except Exception:
        pass


def load_user_excluded() -> set[str]:
    try:
        with EXCLUDED_PATH.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, list):
            return {str(x).lower() for x in raw if x}
    except Exception:
        pass
    return set()


def save_user_excluded(items: set[str]) -> None:
    tmp = EXCLUDED_PATH.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(sorted(items), f, ensure_ascii=False, indent=2)
    os.replace(tmp, EXCLUDED_PATH)


def load_aliases() -> dict[str, str]:
    try:
        with ALIASES_PATH.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            return {
                str(k).lower(): str(v).strip()
                for k, v in raw.items()
                if k and str(v).strip()
            }
    except Exception:
        pass
    return {}


def save_aliases(aliases: dict[str, str]) -> None:
    tmp = ALIASES_PATH.with_suffix(".tmp")
    clean = {k.lower(): v.strip() for k, v in sorted(aliases.items()) if k and v.strip()}
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(clean, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ALIASES_PATH)


def is_visible(exe: str, user_excluded: set[str]) -> bool:
    lname = exe.lower()
    if lname in user_excluded:
        return False
    if lname in BROWSERS:
        return True
    return lname not in BASE_EXCLUDED


# ---------- Win32 / DWM API: теми, Acrylic/Mica, іконки та FileDescription ----------
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
version_dll = ctypes.WinDLL("version", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", ctypes.c_long),
        ("bmWidth", ctypes.c_long),
        ("bmHeight", ctypes.c_long),
        ("bmWidthBytes", ctypes.c_long),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


shell32.ExtractIconExW.argtypes = [
    wintypes.LPCWSTR, ctypes.c_int,
    ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.HICON), wintypes.UINT
]
shell32.ExtractIconExW.restype = wintypes.UINT
shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.HRESULT

user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL
user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
user32.CreateIconIndirect.restype = wintypes.HICON
user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(ICONINFO)]
user32.GetIconInfo.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL

dwmapi.DwmSetWindowAttribute.argtypes = [
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
]
dwmapi.DwmSetWindowAttribute.restype = ctypes.HRESULT

gdi32.GetObjectW.argtypes = [wintypes.HGDIOBJ, ctypes.c_int, ctypes.c_void_p]
gdi32.GetObjectW.restype = ctypes.c_int
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
gdi32.CreateBitmap.restype = wintypes.HBITMAP
gdi32.GetDIBits.argtypes = [
    wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
    ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT
]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL

version_dll.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
version_dll.GetFileVersionInfoSizeW.restype = wintypes.DWORD
version_dll.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
version_dll.GetFileVersionInfoW.restype = wintypes.BOOL
version_dll.VerQueryValueW.argtypes = [
    ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)
]
version_dll.VerQueryValueW.restype = wintypes.BOOL


# Трохи яскравіші за card_border, щоб межу вікна було видно на шпалерах
WINDOW_BORDERS = {"dark": "#4a4a5c", "light": "#c3c7d6", "glass": "#57576e"}


def apply_dwm_theme(hwnd: int, theme_key: str) -> None:
    """Фарбує системний заголовок і рамку вікна в кольори теми."""
    p = THEMES[theme_key]

    def colorref(color) -> int:  # "#RRGGBB" -> 0x00BBGGRR
        rgb = str(color).lstrip("#")
        return int(rgb[4:6] + rgb[2:4] + rgb[0:2], 16)

    attributes = (
        (20, int(theme_key != "light")),            # IMMERSIVE_DARK_MODE
        (38, 1),                                    # SYSTEMBACKDROP_TYPE: без Acrylic
        (35, colorref(p["bg"])),                    # CAPTION_COLOR
        (36, colorref(p["fg"])),                    # TEXT_COLOR
        (34, colorref(WINDOW_BORDERS[theme_key])),  # BORDER_COLOR
    )
    for attribute, value in attributes:
        data = wintypes.DWORD(value)
        try:
            dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(data), ctypes.sizeof(data))
        except OSError:
            pass  # ця версія Windows не підтримує атрибут

def set_app_user_model_id() -> None:
    try:
        shell32.SetCurrentProcessExplicitAppUserModelID("AppTracker.LocalScreenTime.UI")
    except Exception:
        pass


def pil_to_hicon(pil_img: Image.Image, size: int) -> wintypes.HICON | None:
    img = pil_img.convert("RGBA").resize((size, size), Image.LANCZOS)
    bgra = img.tobytes("raw", "BGRA")

    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = size
    bmi.biHeight = -size
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0

    bits = ctypes.c_void_p()
    hdc = user32.GetDC(None)
    hbm_color = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    user32.ReleaseDC(None, hdc)
    if not hbm_color or not bits.value:
        return None

    ctypes.memmove(bits.value, bgra, len(bgra))
    hbm_mask = gdi32.CreateBitmap(size, size, 1, 1, None)

    ii = ICONINFO()
    ii.fIcon = True
    ii.hbmMask = hbm_mask
    ii.hbmColor = hbm_color

    hicon = user32.CreateIconIndirect(ctypes.byref(ii))
    gdi32.DeleteObject(hbm_color)
    if hbm_mask:
        gdi32.DeleteObject(hbm_mask)
    return hicon or None


def read_exe_description(exe_path: str) -> str | None:
    if not exe_path or not os.path.isfile(exe_path):
        return None
    handle = wintypes.DWORD(0)
    size = version_dll.GetFileVersionInfoSizeW(exe_path, ctypes.byref(handle))
    if not size:
        return None
    buf = ctypes.create_string_buffer(size)
    if not version_dll.GetFileVersionInfoW(exe_path, 0, size, buf):
        return None

    trans_ptr = ctypes.c_void_p()
    trans_len = wintypes.UINT(0)
    if not version_dll.VerQueryValueW(
        buf, r"\VarFileInfo\Translation", ctypes.byref(trans_ptr), ctypes.byref(trans_len)
    ) or trans_len.value < 4:
        return None

    lang, codepage = ctypes.cast(trans_ptr, ctypes.POINTER(wintypes.WORD * 2)).contents
    sub_block = f"\\StringFileInfo\\{lang:04x}{codepage:04x}\\FileDescription"

    desc_ptr = ctypes.c_void_p()
    desc_len = wintypes.UINT(0)
    if version_dll.VerQueryValueW(buf, sub_block, ctypes.byref(desc_ptr), ctypes.byref(desc_len)) and desc_len.value > 0:
        desc = ctypes.wstring_at(desc_ptr).strip()
        if desc and not desc.lower().endswith(".exe"):
            return desc
    return None


def extract_exe_icon(exe_path: str, size: int) -> Image.Image | None:
    if not exe_path or not os.path.isfile(exe_path):
        return None

    large = wintypes.HICON()
    small = wintypes.HICON()
    count = shell32.ExtractIconExW(exe_path, 0, ctypes.byref(large), ctypes.byref(small), 1)
    if count == 0:
        return None

    hicon = large.value or small.value
    if not hicon:
        return None

    info = ICONINFO()
    if not user32.GetIconInfo(hicon, ctypes.byref(info)):
        if large.value:
            user32.DestroyIcon(large.value)
        if small.value:
            user32.DestroyIcon(small.value)
        return None

    img = None
    try:
        hbmp = info.hbmColor or info.hbmMask
        bm = BITMAP()
        if gdi32.GetObjectW(hbmp, ctypes.sizeof(bm), ctypes.byref(bm)) != 0:
            w, h = bm.bmWidth, bm.bmHeight
            if not info.hbmColor:
                h //= 2
            if w > 0 and h > 0:
                bmi = BITMAPINFOHEADER()
                bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                bmi.biWidth = w
                bmi.biHeight = -h
                bmi.biPlanes = 1
                bmi.biBitCount = 32
                bmi.biCompression = 0

                buf = ctypes.create_string_buffer(w * h * 4)
                hdc = user32.GetDC(None)
                try:
                    if info.hbmColor:
                        gdi32.GetDIBits(hdc, info.hbmColor, 0, h, buf, ctypes.byref(bmi), 0)
                        img = Image.frombuffer("RGBA", (w, h), buf.raw, "raw", "BGRA", 0, 1).copy()
                        if img.getextrema()[3] == (0, 0) and info.hbmMask:
                            mbuf = ctypes.create_string_buffer(w * h * 4)
                            gdi32.GetDIBits(hdc, info.hbmMask, 0, h, mbuf, ctypes.byref(bmi), 0)
                            mask = Image.frombuffer("RGBA", (w, h), mbuf.raw, "raw", "BGRA", 0, 1)
                            alpha = mask.getchannel("R").point(lambda p: 0 if p > 128 else 255)
                            img.putalpha(alpha)
                finally:
                    user32.ReleaseDC(None, hdc)
    finally:
        if info.hbmColor:
            gdi32.DeleteObject(info.hbmColor)
        if info.hbmMask:
            gdi32.DeleteObject(info.hbmMask)
        if large.value:
            user32.DestroyIcon(large.value)
        if small.value:
            user32.DestroyIcon(small.value)

    if img is None:
        return None
    return img.resize((size, size), Image.LANCZOS)


def make_fallback_icon(size: int) -> Image.Image:
    big = size * 4
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = big // 4
    d.rounded_rectangle((0, 0, big - 1, big - 1), radius=r, fill=(80, 80, 100, 255))
    d.ellipse((big * 0.28, big * 0.28, big * 0.72, big * 0.72), fill=(165, 148, 249, 255))
    return img.resize((size, size), Image.LANCZOS)


TRACKER_MUTEX = "Local\\LocalScreenTimeTracker"
TRACKER_EXE = "AppTracker.exe"  # change if your compiled tracker has another name
SHOW_EVENT = "Local\\LocalScreenTimeUI.show"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_show_event = None

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_k32.CreateEventW.restype = wintypes.HANDLE
_k32.SetEvent.argtypes = [wintypes.HANDLE]
_k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_k32.WaitForSingleObject.restype = wintypes.DWORD
_k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_k32.OpenMutexW.restype = wintypes.HANDLE
_k32.CloseHandle.argtypes = [wintypes.HANDLE]


def _self_command() -> list[str]:
    me = os.path.abspath(sys.argv[0])
    if "__compiled__" in globals():  # Nuitka
        return [me]
    pyw = Path(sys.executable).with_name("pythonw.exe")
    return [str(pyw if pyw.is_file() else sys.executable), me]


def set_autostart(enabled: bool) -> None:
    import subprocess
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if enabled:
            winreg.SetValueEx(key, "AppTracker", 0, winreg.REG_SZ,
                              subprocess.list2cmdline(_self_command() + ["--tray"]))
        else:
            try:
                winreg.DeleteValue(key, "AppTracker")
            except FileNotFoundError:
                pass
    logging.getLogger("apptracker").info("Autostart set to %s", enabled)


def ensure_tracker() -> None:
    """Starts the tracker if its single-instance mutex does not exist."""
    import subprocess
    handle = _k32.OpenMutexW(0x00100000, False, TRACKER_MUTEX)  # SYNCHRONIZE
    if handle:
        _k32.CloseHandle(handle)
        return
    if ctypes.get_last_error() == 5:  # access denied: it exists
        return
    here = Path(os.path.abspath(sys.argv[0])).parent
    if "__compiled__" in globals():
        found = next((p for p in (here / TRACKER_EXE, here.parent / "tracker.dist" / TRACKER_EXE)
                      if p.is_file()), None)
        command = [str(found)] if found else None
    else:
        found = here / "tracker.pyw"
        command = _self_command()[:1] + [str(found)] if found.is_file() else None
    if not command:
        logging.getLogger("apptracker").warning("Tracker not found next to %s", here)
        return
    subprocess.Popen(command, cwd=str(found.parent), close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL,
                     creationflags=0x00000008 | 0x00000200)  # detached, new group
    logging.getLogger("apptracker").info("Tracker started: %s", command)


# [patch:exit-stops-tracker]
TRACKER_STOP_EVENT = "Local\\LocalScreenTimeTracker.stop"


def _tracker_processes() -> list:
    script = os.path.normcase(str(Path(os.path.abspath(sys.argv[0])).parent / "tracker.pyw"))
    found = []
    for proc in psutil.process_iter(["name"]):
        try:
            name = (proc.info["name"] or "").lower()
            if name == TRACKER_EXE.lower() or (
                    name.startswith("python")
                    and any(os.path.normcase(a) == script for a in proc.cmdline())):
                found.append(proc)
        except (psutil.Error, OSError):
            continue
    return found


def stop_tracker() -> None:
    """Asks the tracker to save and exit; kills it if it does not."""
    procs = _tracker_processes()
    _k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.OpenEventW.restype = wintypes.HANDLE
    handle = _k32.OpenEventW(0x0002, False, TRACKER_STOP_EVENT)  # EVENT_MODIFY_STATE
    if handle:
        _k32.SetEvent(handle)
        _k32.CloseHandle(handle)
    _gone, alive = psutil.wait_procs(procs, timeout=1.5)
    for proc in alive:
        applog.log.warning("Tracker %s did not exit, terminating it", proc.pid)
        try:
            proc.kill()
        except (psutil.Error, OSError):
            applog.log.exception("Could not terminate the tracker")
    psutil.wait_procs(alive, timeout=1.0)


_mutex_handle = None


def already_running() -> bool:
    global _mutex_handle, _show_event
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    _mutex_handle = kernel32.CreateMutexW(None, False, "Local\\LocalScreenTimeUI")
    exists = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    _show_event = _k32.CreateEventW(None, False, False, SHOW_EVENT)
    if exists and "--tray" not in sys.argv:
        _k32.SetEvent(_show_event)  # the first instance shows itself through Tk
    return exists


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _build_icon(kind: str, size: int, color: str, stroke: float = 1.9) -> Image.Image:
    """Лінійна іконка на сітці 24x24, суперсемплінг 4x."""
    big = size * 4
    k = big / 24
    w = max(1, round(stroke * k))

    def blank() -> Image.Image:
        return Image.new("L", (big, big), 0)

    mask = blank()
    d = ImageDraw.Draw(mask)

    def disc(draw, x, y, r, fill=255):
        draw.ellipse(((x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k), fill=fill)

    def ring(x, y, r):
        h = stroke / 2
        d.ellipse(((x - r - h) * k, (y - r - h) * k, (x + r + h) * k, (y + r + h) * k),
                  outline=255, width=w)

    def line(*pts, fill=255, width=w):
        xy = [(x * k, y * k) for x, y in pts]
        d.line(xy, fill=fill, width=width, joint="curve")
        for x, y in (xy[0], xy[-1]):
            r = width / 2
            d.ellipse((x - r, y - r, x + r, y + r), fill=fill)

    if kind == "dark":
        def crescent(r, cut):
            m = blank()
            md = ImageDraw.Draw(m)
            disc(md, 11.5, 12.5, r)
            disc(md, 16.5, 7.5, cut, 0)
            return m
        mask = ImageChops.subtract(crescent(9.5, 7), crescent(9.5 - stroke, 7 + stroke))
    elif kind == "light":
        ring(12, 12, 4.2)
        for dx, dy in ((0, 1), (1, 0), (0, -1), (-1, 0),
                       (.707, .707), (-.707, .707), (.707, -.707), (-.707, -.707)):
            line((12 + dx * 7.8, 12 + dy * 7.8), (12 + dx * 10, 12 + dy * 10))
    elif kind == "glass":
        line((12, 3.5), (21, 8.5), (12, 13.5), (3, 8.5), (12, 3.5))
        line((3, 12.5), (12, 17.5), (21, 12.5))
        line((3, 16.5), (12, 21.5), (21, 16.5))
    elif kind == "eye_off":
        for bend in (-1, 1):
            line(*[(2.5 + 19 * t / 24, 12 + bend * 30 * (t / 24) * (1 - t / 24))
                   for t in range(25)])
        ring(12, 12, 2.8)
        line((4.5, 3.5), (19.5, 20.5), fill=0, width=w * 3)
        line((4.5, 3.5), (19.5, 20.5))
    elif kind == "calendar":
        d.rounded_rectangle((3 * k, 4.5 * k, 21 * k, 21 * k), radius=3.5 * k,
                            outline=255, width=w)
        line((3.8, 10), (20.2, 10))
        line((8, 2.8), (8, 6))
        line((16, 2.8), (16, 6))
        disc(d, 8, 14.5, 1.3)
    elif kind == "clock":
        ring(12, 12, 9.2)
        line((12, 6.8), (12, 12), (15.8, 14))
    elif kind == "pin":
        line((8, 3.5), (16, 3.5))
        line((9.5, 3.5), (9, 11), (6, 14.5), (18, 14.5), (15, 11), (14.5, 3.5))
        line((12, 14.5), (12, 21))
    elif kind == "gear":
        ring(12, 12, 6)
        ring(12, 12, 2)
        for dx, dy in ((0, 1), (1, 0), (0, -1), (-1, 0),
                       (.707, .707), (-.707, .707), (.707, -.707), (-.707, -.707)):
            line((12 + dx * 7, 12 + dy * 7), (12 + dx * 9.5, 12 + dy * 9.5))
    elif kind == "dot":
        disc(d, 12, 12, 6)
    elif kind == "check":
        line((5, 12.5), (10, 17.5), (19, 7))

    img = Image.new("RGBA", (big, big), color)
    img.putalpha(mask)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def _build_tray_image(size: int = 64, color: str = "#a594f9") -> Image.Image:
    for p in (ICON_PATH, ALT_ICON_PATH):
        if p.is_file():
            try:
                return Image.open(p).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
            except Exception:
                pass
    return render_icon("clock", size, color, stroke=2.4)


_image_cache: dict[tuple, Image.Image] = {}


def render_icon(kind: str, size: int, color: str, stroke: float = 1.9) -> Image.Image:
    key = (kind, size, color, stroke)
    if key not in _image_cache:
        _image_cache[key] = _build_icon(kind, size, color, stroke)
    return _image_cache[key]


def make_tray_image(size: int = 64, color: str = "#a594f9") -> Image.Image:
    key = ("tray", size, color)
    if key not in _image_cache:
        _image_cache[key] = _build_tray_image(size, color)
    return _image_cache[key]


def fmt_time(seconds: int) -> str:
    h, rem = divmod(max(0, int(seconds)), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def fmt_short_hm(seconds: int) -> str:
    mins = round(max(0, int(seconds)) / 60)
    if mins == 0:
        return tr("min0")
    h, m = divmod(mins, 60)
    if h == 0:
        return tr("min", m=m)
    return tr("hmin", h=h, m=m)


def fmt_percent(part: int, total: int) -> str:
    if total <= 0 or part <= 0:
        return "0%"
    pct = part * 100 / total
    return "<1%" if pct < 1 else f"{round(pct)}%"


def fallback_name(exe: str) -> str:
    name = exe[:-4] if exe.lower().endswith(".exe") else exe
    return name[:1].upper() + name[1:] if name.islower() else name


def file_signature(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def read_log(user_excluded: set[str]) -> dict | None:
    try:
        with LOG_PATH.open("r", encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return {}
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return None
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, dict[str, int]] = {}
    for day, apps in raw.items():
        if not isinstance(apps, dict):
            continue
        clean[day] = {str(k): int(v) for k, v in apps.items()
                      if isinstance(v, (int, float)) and v > 0 and is_visible(str(k), user_excluded)}
    return clean


def read_paths() -> dict[str, str]:
    try:
        with PATHS_PATH.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items()}
    except Exception:
        pass
    return {}


def draw_rounded_poly(cv: tk.Canvas, x0: float, y0: float, x1: float, y1: float,
                      r: float, **kwargs) -> int:
    pts = [
        x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r,
        x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
        x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
    ]
    return cv.create_polygon(pts, smooth=True, **kwargs)


def read_import(path: str) -> dict[tuple[str, str], tuple[int, str]]:
    """Читає експорт AppTracker. Будь-який некоректний рядок відхиляє весь файл."""
    ext = Path(path).suffix.lower()
    if ext == ".csv":
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f, delimiter=";", strict=True)
            if not {"date", "app", "seconds"} <= set(reader.fieldnames or ()):
                raise ValueError(tr("err_cols"))
            rows = list(reader)
    elif ext == ".json":
        with open(path, "r", encoding="utf-8-sig") as f:
            rows = json.load(f)
        if not isinstance(rows, list):
            raise ValueError(tr("err_list"))
    else:
        raise ValueError(tr("err_ext"))

    result: dict[tuple[str, str], tuple[int, str]] = {}
    for number, row in enumerate(rows, 1):
        try:
            day = date.fromisoformat(row["date"]).isoformat()
            name = row["app"].strip()
            raw = row["seconds"]
            if type(raw) not in (int, str):
                raise ValueError
            secs = int(raw)
            category = str(row.get("category") or "").strip()
            if not name or not 0 <= secs <= 86400:
                raise ValueError
        except (KeyError, TypeError, ValueError, AttributeError):
            raise ValueError(tr("err_row", number=number)) from None
        old = result.get((day, name))
        if old is None or secs > old[0]:
            result[(day, name)] = (secs, category)
    if not result:
        raise ValueError(tr("err_empty"))
    return result


def merge_records(log: dict, records: dict, known: dict[str, list[str]],
                  hidden: set[str], replace: bool):
    """Зливає записи в log. Повертає (змінено, {exe: категорія}, нові аліаси)."""
    by_lower = {e.lower(): e for group in known.values() for e in group}
    changed, categories, aliases = 0, {}, {}
    for (day, name), (secs, category) in records.items():
        cands = known.get(name.casefold())
        if not cands:  # програми ще немає на цьому ПК
            key = name if name.lower().endswith(".exe") else name + ".exe"
            if key.lower() in by_lower:
                key = by_lower[key.lower()]
            else:
                by_lower[key.lower()] = key
                aliases[key.lower()] = name
            cands = known[name.casefold()] = [key]
        apps = log.get(day, {})
        if not isinstance(apps, dict):
            raise ValueError(tr("err_day", day=day))
        visible = [e for e in cands if e.lower() not in hidden] or cands
        present = [e for e in visible if isinstance(apps.get(e), (int, float))]
        current = int(sum(apps[e] for e in present))
        new = secs if replace else max(current, secs)
        if new != current:
            target = present[0] if present else visible[0]
            if new > current:
                apps[target] = int(apps[target] if present else 0) + new - current
            else:
                for exe in present:
                    del apps[exe]
                if new:
                    apps[target] = new
            log[day] = apps
            changed += 1
        if category and category not in all_tr("no_cat"):
            for exe in cands:
                categories[exe] = cat_key(category)
    return changed, categories, aliases


def digit_ratio() -> float:
    """Яку частку кегля займає висота цифр Segoe UI Light."""
    try:
        path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "segoeuil.ttf"
        box = ImageFont.truetype(str(path), 1000).getbbox("0123456789")
        return (box[3] - box[1]) / 1000
    except OSError:
        return 0.70


def icon_filename(exe: str) -> str:
    """chrome.exe -> chrome.exe.png; unsafe characters are escaped without collisions."""
    name = exe.strip().lower()
    safe = "".join(f"%{ord(ch):02x}" if ch in '<>:"/\\|?*%' or ord(ch) < 32 else ch
                   for ch in name)
    return safe + ".png"


def make_square_icon(source: str) -> Image.Image:
    with Image.open(source) as src:
        img = ImageOps.exif_transpose(src).convert("RGBA")
    size = CUSTOM_ICON_SIZE
    img = ImageOps.contain(img, (size, size), Image.Resampling.LANCZOS)

    # rounded corners: draw at 4x, then downscale for smooth edges
    k = 4
    w, h = img.size
    radius = min(13, w // 2, h // 2)  # px on the 64x64 canvas
    mask = Image.new("L", (w * k, h * k), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, w * k - 1, h * k - 1), radius=radius * k, fill=255)
    mask = mask.resize((w, h), Image.Resampling.LANCZOS)
    # multiply keeps the source's own transparency
    img.putalpha(ImageChops.multiply(img.getchannel("A"), mask))

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(img, ((size - w) // 2, (size - h) // 2))
    return canvas

def load_custom_icon(exe: str, size: int) -> Image.Image | None:
    try:
        with Image.open(CUSTOM_ICON_DIR / icon_filename(exe)) as img:
            return img.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    except Exception:
        applog.log.warning("Custom icon for %s is unreadable", exe, exc_info=True)
        return None

class App:
    def __init__(self) -> None:
        set_app_user_model_id()
        enable_dpi_awareness()

        self.theme_key = load_theme()
        self.pal = THEMES[self.theme_key]

        self.root = tk.Tk()
        self.root.report_callback_exception = self._tk_error
        self.root.withdraw()
        self._quitting = False
        self._tray_ok = False
        self._tray_started = 0.0
        self._watch_after_id: str | None = None
        self._theme_pending: str | None = None
        self.root.title(tr("app_title"))
        self.root.configure(bg=str(self.pal["bg"]))
        self.s = self.root.winfo_fpixels("1i") / 96.0

        self._load_window_icons()

        self.root.geometry(f"{int(380 * self.s)}x{int(620 * self.s)}")
        self.root.minsize(int(330 * self.s), int(400 * self.s))

        self.digit_h = int(13 * self.s) * 2  # як висота кнопок (r * 2)
        self.timer_h = 2 * round((self.digit_h * 0.68 + -1 * self.s) / 2)  # висота цифр таймера
        self.f_total = tkfont.Font(
            family="Segoe UI Light",
            size=-(round(self.timer_h / digit_ratio()) + round(2 * self.s)))  # мінус означає пікселі
        self.timer_ink = -int(self.f_total.cget("size")) * digit_ratio()
        self.f_sub = tkfont.Font(family="Segoe UI", size=9)
        self.f_name = tkfont.Font(family="Segoe UI Semibold", size=10)
        self.f_time = tkfont.Font(family="Segoe UI", size=9)
        self.f_pct = tkfont.Font(family="Segoe UI", size=8)
        self.f_nav = tkfont.Font(family="Segoe UI Semibold", size=10)
        self.f_arrow = tkfont.Font(family="Segoe UI", size=14)
        self.f_chart = tkfont.Font(family="Segoe UI", size=8)

        s = self.s
        need = (self.f_total.measure("00:00:00") + self.f_pct.measure(tr("sort_time"))
                + int(14 * s) + int(120 * s) + int(8 * s) + int(6 * s) * 2
                + int(59 * s) + (int(14 * s) + int(2 * s)) * 2)
        width = max(int(380 * s), need)
        self.root.geometry(f"{width}x{int(620 * s)}")
        self.root.minsize(width, int(400 * s))

        self.data: dict[str, dict[str, int]] = {}
        self.app_paths: dict[str, str] = read_paths()
        self.user_excluded: set[str] = load_user_excluded()
        self.aliases: dict[str, str] = load_aliases()
        self.icon_cache: dict[str, ImageTk.PhotoImage] = {}
        self.custom_icons = {p.name.lower() for p in CUSTOM_ICON_DIR.glob("*.png")}
        self.name_cache: dict[str, str] = {}

        self.data_version = 0
        self.file_sig = None
        self.paths_sig = None
        self.excl_sig = None
        self.aliases_sig = None
        self.options_stamp = None

        self.mode = "day"
        self.selected = "today"
        self.week_offset = 0
        self.hovered_bar: int | None = None
        self.bar_hitboxes: list[tuple[float, float, date, int]] = []

        self.options: list[tuple[str, str]] = [(tr("today"), "today")]
        self.items: list[tuple[str, int, str, set[str]]] = []
        self.week_days: list[tuple[date, int]] = []
        self.total = 0
        self.daily_avg = 0
        self.all_items: list = []
        self.cat_filter: str | None = None
        self.sort_mode = "name" if read_json_dict(SETTINGS_PATH).get("sort") == "name" else "time"
        self.filter_popup: tk.Toplevel | None = None
        self.filter_closed_at = 0.0
        self.filter_hover: str | None = None
        self.filter_boxes: dict = {}
        self.last_filter_sig = None
        self.tick_count = 0

        self._poll_after_id: str | None = None
        self._tick_after_id: str | None = None
        self._win_anim_id: str | None = None
        self._last_poll_wall = time.time()
        self._last_tick_wall = time.time()

        self.struct_sig = None
        self.rows: list[dict] = []
        self.bar_anim: dict[str, list[float]] = {}
        self._bar_after_id: str | None = None
        self._bar_t0 = 0.0
        self.card_hitboxes: list[tuple[float, float, str, set[str]]] = []

        self.scroll_current = 0.0
        self.scroll_target = 0.0
        self.scroll_max = 0.0
        self.scroll_anim_id: str | None = None

        self.ctx_menu: tk.Toplevel | None = None
        self.action_popup: tk.Toplevel | None = None
        self.cal_popup: tk.Toplevel | None = None
        self.cal_popup: tk.Toplevel | None = None
        self.calendar_closed_at = 0.0
        self.excl_popup: tk.Toplevel | None = None
        self.theme_popup: tk.Toplevel | None = None
        self.theme_closed_at = 0.0
        self._tweens: dict[str, str] = {}
        self._fading: dict[str, tk.Toplevel] = {}
        self.hov = {"excl": 0.0, "theme": 0.0, "older": 0.0, "newer": 0.0,
                    "fcat": 0.0, "fsort": 0.0, "fclear": 0.0}
        self.tab_pos = 0.0
        self._bar_period: tuple | None = None
        self._bar_width = 0
        self.button_images: dict[tuple, ImageTk.PhotoImage] = {}
        self.view_stamp: tuple | None = None
        self.arrow_hover: str | None = None
        self.mode_hover: str | None = None
        self.ui_icons: dict[tuple, ImageTk.PhotoImage] = {}

        self.cal_btn_box: tuple[float, float, float, float] | None = None
        self.cal_hovered = False

        self.bottom_hover: str | None = None
        self.excl_box: tuple[float, float, float, float] | None = None
        self.theme_box: tuple[float, float, float, float] | None = None

        self.last_mode_sig = None
        self.last_switch_sig = None
        self.last_chart_sig = None
        self.last_bottom_bar_sig = None

        self.commands: queue.Queue[str] = queue.Queue()
        self.tray: pystray.Icon | None = None
        settings = read_json_dict(SETTINGS_PATH)
        self.pinned = bool(settings.get("pinned", False))
        self.break_on = bool(settings.get("break_on", False))
        try:
            self.break_min = max(1, min(600, int(settings.get("break_min", 60))))
        except (TypeError, ValueError):
            self.break_min = 60
        self.categories = read_json_dict(CATEGORIES_PATH)
        self.panel: tk.Toplevel | None = None
        self.color_popup: tk.Toplevel | None = None
        self.export_mode = "day"
        self._exporting = False
        self.pin_mix = float(self.pinned)
        for name in read_json_dict(REMOVED_CATS_PATH).get("names", []):
            CATEGORIES.pop(name, None)
        for name, color in read_json_dict(CUSTOM_CATS_PATH).items():
            if (isinstance(color, str) and len(color) == 7 and color[0] == "#"
                    and all(ch in "0123456789abcdefABCDEF" for ch in color[1:])):
                CATEGORIES.setdefault(name, color)
        self._worked = 0.0
        self._break_last = time.monotonic()
        self._break_after_id: str | None = None

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Unmap>", self._on_root_unmap)

        self._start_tray()
        self._schedule_poll(POLL_MS)
        self._schedule_tick(REFRESH_MS)
        self.root.attributes("-topmost", self.pinned)
        self._break_tick()
        # автоматичний GC міг би звільняти Tk-об’єкти в потоці трею
        gc.disable()
        self._watch_after_id = self.root.after(3000, self._watchdog)

    def _target_alpha(self) -> float:
        return float(self.pal.get("alpha", 1.0))

    def _apply_window_alpha(self) -> None:
        try:
            self.root.attributes("-alpha", self._target_alpha())
        except tk.TclError:
            pass

    def _set_theme(self, new_key: str) -> None:
        if new_key not in THEMES:
            return
        busy = self._xfade_active()
        if busy:
            self._xfade_cancel()  # попередній перехід миттєво завершується
            save_theme(new_key)
        if new_key == self.theme_key:
            return
        self._close_popups()
        running = bool(getattr(self, "_wave_tracks", None))
        self._stop_tween("theme")
        self._cancel_win_anim()
        save_theme(new_key)
        if self.root.state() in ("withdrawn", "iconic"):
            if running:
                self._wave_finish()
            self._theme_pending = new_key
            self._swap_theme()
            self._wave_finish()
            return
        if "light" not in (self.theme_key, new_key):
            self._wave_start(new_key)  # Темна <-> Прозора: хвиля, як і була
            return
        if running:
            self._wave_finish()
        if busy or running:  # дати вікну перемалюватися перед знімком
            self._xfade_target = new_key
            self._xfade_job = self.root.after(40, lambda: self._xfade_start(new_key))
        else:
            self._xfade_start(new_key)

    def _finish_theme_fade(self) -> None:
        """Перед показом/хованням вікна: миттєво завершити перехід."""
        self._stop_tween("theme")
        if self._xfade_active():
            self._xfade_cancel()
        elif getattr(self, "_wave_tracks", None):
            self._wave_finish()

    def _swap_theme(self) -> None:
        new_key, self._theme_pending = self._theme_pending, None
        self.theme_key = new_key
        self.pal = THEMES[new_key]
        bg = str(self.pal["bg"])
        self.root.configure(bg=bg)
        for widget in self._wave_widgets():
            widget.configure(bg=bg)
        self.total_canvas.itemconfigure(self._total_text_id, fill=str(self.pal["fg"]))
        self.sub_canvas.itemconfigure(self._sub_text_id, fill=str(self.pal["muted"]))
        self._load_window_icons()
        self.last_mode_sig = self.last_switch_sig = None
        self.last_chart_sig = self.last_bottom_bar_sig = None
        self.last_filter_sig = self.struct_sig = None
        self._draw_header()
        self._draw_mode_bar()
        self._draw_switcher(force=True)
        if self.mode == "week":
            self._draw_chart(force=True)
        self._draw_bottom_bar(force=True)
        self._render()

    # [patch:caret-crossfade]
    # ---------- плавне перехресне згасання для світлої теми ----------
    def _xfade_active(self) -> bool:
        return (getattr(self, "_xfade_job", None) is not None
                or getattr(self, "_xfade_win", None) is not None)

    def _xfade_drop(self) -> None:
        job, self._xfade_job = getattr(self, "_xfade_job", None), None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass
        win, self._xfade_win = getattr(self, "_xfade_win", None), None
        if win is not None:
            try:
                win.destroy()
            except tk.TclError:
                pass

    def _xfade_cancel(self) -> None:
        target, self._xfade_target = getattr(self, "_xfade_target", None), None
        self._xfade_drop()
        if target and target != self.theme_key:
            self._theme_pending = target
            self._swap_theme()
        self._wave_finish()  # остаточні alpha, заголовок і рамка

    def _grab_client(self) -> Image.Image | None:
        """Знімок вмісту власного вікна (без чужих вікон поверх нього)."""
        try:
            u32 = ctypes.WinDLL("user32")
            g32 = ctypes.WinDLL("gdi32")
            u32.GetDC.argtypes = [wintypes.HWND]
            u32.GetDC.restype = wintypes.HDC
            u32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
            u32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
            g32.CreateCompatibleDC.argtypes = [wintypes.HDC]
            g32.CreateCompatibleDC.restype = wintypes.HDC
            g32.CreateDIBSection.argtypes = [
                wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
            g32.CreateDIBSection.restype = wintypes.HBITMAP
            g32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
            g32.SelectObject.restype = wintypes.HGDIOBJ
            g32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
            g32.DeleteDC.argtypes = [wintypes.HDC]

            w, h = self.root.winfo_width(), self.root.winfo_height()
            hwnd = user32.GetParent(self.root.winfo_id())
            if not hwnd or w <= 1 or h <= 1:
                return None
            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth, bmi.biHeight = w, -h
            bmi.biPlanes, bmi.biBitCount = 1, 32
            screen = u32.GetDC(None)
            dc = g32.CreateCompatibleDC(screen)
            bits = ctypes.c_void_p()
            bmp = g32.CreateDIBSection(screen, ctypes.byref(bmi), 0,
                                       ctypes.byref(bits), None, 0)
            u32.ReleaseDC(None, screen)
            try:
                if not bmp or not bits.value:
                    return None
                old = g32.SelectObject(dc, bmp)
                # PW_CLIENTONLY | PW_RENDERFULLCONTENT
                ok = u32.PrintWindow(hwnd, dc, 3)
                raw = ctypes.string_at(bits.value, w * h * 4)
                g32.SelectObject(dc, old)
            finally:
                if bmp:
                    g32.DeleteObject(bmp)
                g32.DeleteDC(dc)
            img = Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", 0, 1).copy()
            if not ok or img.getbbox() is None:  # чорний кадр: знімок не вдався
                return None
            return img
        except Exception:
            applog.log.warning("Window snapshot failed", exc_info=True)
            return None

    def _xfade_style(self, win: tk.Toplevel) -> None:
        """Знімок прозорий для миші, без фокуса та системних анімацій."""
        try:
            u32 = ctypes.WinDLL("user32")
            u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            u32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
            hwnd = user32.GetParent(win.winfo_id())
            if not hwnd:
                return
            ex = u32.GetWindowLongW(hwnd, -20)
            # LAYERED | TRANSPARENT | TOOLWINDOW | NOACTIVATE
            u32.SetWindowLongW(hwnd, -20, ex | 0x80000 | 0x20 | 0x80 | 0x08000000)
            off = wintypes.BOOL(True)
            dwmapi.DwmSetWindowAttribute(hwnd, 3, ctypes.byref(off), ctypes.sizeof(off))
        except Exception:
            pass

    def _xfade_start(self, new_key: str) -> None:
        self._xfade_job = None
        self._xfade_target = new_key
        shot = self._grab_client()
        if shot is None:  # запасний варіант: попередня анімація
            self._xfade_target = None
            self._wave_start(new_key)
            return
        old_key, old_pal = self.theme_key, self.pal
        caption_old = (str(old_pal["bg"]), str(old_pal["fg"]), WINDOW_BORDERS[old_key])
        alpha_old = float(old_pal["alpha"])
        x, y = self.root.winfo_rootx(), self.root.winfo_rooty()

        win = tk.Toplevel(self.root)
        win.overrideredirect(True)
        win.attributes("-alpha", alpha_old)
        win.attributes("-topmost", True)
        win.geometry(f"{shot.width}x{shot.height}+{x}+{y}")
        win.photo = ImageTk.PhotoImage(shot)
        tk.Label(win, image=win.photo, bd=0, highlightthickness=0).pack()
        self._xfade_win = win

        def swap() -> None:
            self._xfade_style(win)
            self._theme_pending, self._xfade_target = new_key, None
            self._swap_theme()  # перемальовується під знімком
            self._wave_caption(caption_old, old_key != "light")
            self._xfade_job = self.root.after(50, begin)

        def begin() -> None:
            caption_new = (str(self.pal["bg"]), str(self.pal["fg"]),
                           WINDOW_BORDERS[new_key])
            alpha_new = float(self.pal["alpha"])
            t0 = time.perf_counter()

            def frame() -> None:
                t = min(1.0, (time.perf_counter() - t0) / 0.28)
                e = t * t * (3 - 2 * t)  # м'який старт і фініш
                moved = (self.root.winfo_rootx(), self.root.winfo_rooty()) != (x, y)
                if t >= 1.0 or moved:
                    self._xfade_job = None
                    self._xfade_cancel()
                    return
                win.attributes("-alpha", alpha_old * (1 - e))
                self.root.attributes("-alpha", alpha_old + (alpha_new - alpha_old) * e)
                self._wave_caption(
                    tuple(self._lerp(a, b, e) for a, b in zip(caption_old, caption_new)),
                    (old_key if e < 0.5 else new_key) != "light")
                self._xfade_job = self.root.after(10, frame)

            frame()

        self._xfade_job = self.root.after(40, swap)

    # ---------- курсор вводу заввишки з велику літеру ----------
    def _cap_box(self) -> tuple[int, int]:
        """(верх, висота) літери "F" від верху рядка, як її малює Windows."""
        # [patch:caret-align-3]
        size = int(self.f_time.actual("size"))
        em = -size if size < 0 else int(size * self.root.winfo_fpixels("1p") + 0.5)
        family = self.f_time.actual("family")
        cache = self.__dict__.setdefault("_cap_boxes", {})
        if (family, em) in cache:
            return cache[family, em]
        box = None
        try:
            g32 = ctypes.WinDLL("gdi32")
            g32.CreateCompatibleDC.argtypes = [wintypes.HDC]
            g32.CreateCompatibleDC.restype = wintypes.HDC
            g32.CreateDIBSection.argtypes = [
                wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
            g32.CreateDIBSection.restype = wintypes.HBITMAP
            g32.CreateFontW.argtypes = ([ctypes.c_int] * 5 + [wintypes.DWORD] * 8
                                        + [wintypes.LPCWSTR])
            g32.CreateFontW.restype = wintypes.HFONT
            g32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
            g32.SelectObject.restype = wintypes.HGDIOBJ
            g32.SetTextColor.argtypes = [wintypes.HDC, wintypes.DWORD]
            g32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
            g32.TextOutW.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int,
                                     wintypes.LPCWSTR, ctypes.c_int]
            g32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
            g32.DeleteDC.argtypes = [wintypes.HDC]

            w, h = em * 3, em * 3
            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth, bmi.biHeight = w, -h
            bmi.biPlanes, bmi.biBitCount = 1, 32
            bits = ctypes.c_void_p()
            dc = g32.CreateCompatibleDC(None)
            bmp = g32.CreateDIBSection(dc, ctypes.byref(bmi), 0,
                                       ctypes.byref(bits), None, 0)
            font = g32.CreateFontW(-em, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 0, 0, family)
            try:
                if bmp and bits.value and font:
                    old_bmp = g32.SelectObject(dc, bmp)
                    old_font = g32.SelectObject(dc, font)
                    g32.SetTextColor(dc, 0xFFFFFF)
                    g32.SetBkMode(dc, 1)
                    g32.TextOutW(dc, em, 0, "F", 1)
                    raw = ctypes.string_at(bits.value, w * h * 4)
                    # рядки з чіткими пікселями; бліде згладжування не рахується
                    rows = [y for y in range(h)
                            if max(raw[y * w * 4:(y + 1) * w * 4]) >= 110]
                    if rows:
                        box = (rows[0], rows[-1] - rows[0] + 1)
                    g32.SelectObject(dc, old_bmp)
                    g32.SelectObject(dc, old_font)
            finally:
                g32.DeleteObject(font)
                g32.DeleteObject(bmp)
                g32.DeleteDC(dc)
        except Exception:
            applog.log.warning("Cap height measurement failed", exc_info=True)
        if box is None:
            ascent = self.f_time.metrics("ascent")
            height = int(em * 0.70 + 0.5)
            box = (ascent - height, height)
        cache[family, em] = box
        return box

    def _short_caret(self, entry: tk.Entry) -> None:
        """Системний курсор зливається з фоном, поверх малюється власний."""
        # [patch:caret-size-4]
        width = 1
        caret = tk.Frame(entry, bg=str(entry.cget("insertbackground")),
                         bd=0, highlightthickness=0, cursor="xterm")
        entry.configure(insertbackground=entry.cget("bg"))
        cap_top, cap = self._cap_box()
        cap_top, cap = cap_top - 2, cap + 4  # по 2 px зверху та знизу
        state = {"job": None, "key": None, "since": 0.0, "shown": None}

        def hide() -> None:
            if state["shown"] is not None:
                caret.place_forget()
                state["shown"] = None

        def draw() -> None:
            # фокус перевіряється напряму: подія <FocusIn> може не надійти
            focused = str(entry.tk.call("focus", "-displayof", str(entry)))
            if focused != str(entry) or not entry.winfo_ismapped():
                state["key"] = None
                hide()
                return
            length, index = len(entry.get()), entry.index("insert")
            box = [int(v) for v in entry.tk.splitlist(entry.tk.call(
                str(entry), "bbox", max(0, min(index, length - 1))))]
            left = box[0] + (box[2] if length and index >= length else 0)
            edge = int(str(entry.cget("bd")))
            left = max(0, min(left, entry.winfo_width() - edge - width))
            pos = (left, box[1] + cap_top)
            now = time.monotonic()
            if (pos, length) != state["key"]:  # під час набору курсор не блимає
                state["key"], state["since"] = (pos, length), now
            if (now - state["since"]) % 1.06 >= 0.53:
                hide()
            elif state["shown"] != pos:
                caret.place(x=pos[0], y=pos[1], width=width, height=cap,
                            bordermode="outside")
                caret.tkraise()  # завжди над підказкою
                state["shown"] = pos

        def tick() -> None:
            try:
                draw()
                state["job"] = entry.after(30, tick)
            except tk.TclError:
                state["job"] = None

        def stop(_e=None) -> None:
            job, state["job"] = state["job"], None
            if job is not None:
                try:
                    entry.after_cancel(job)
                except tk.TclError:
                    pass

        def grab_focus(_e=None) -> None:
            entry.focus_force()
            state["key"] = None  # курсор видно одразу після кліку

        entry.bind("<Button-1>", grab_focus, add="+")
        caret.bind("<Button-1>", grab_focus)
        entry.bind("<Destroy>", stop, add="+")
        state["job"] = entry.after(1, tick)

    # ---------- хвиля кольорів ----------
    def _wave_widgets(self) -> tuple:
        return (self.mode_bar, self.switcher, self.total_canvas, self.sub_canvas,
                self.chart_wrap, self.chart_canvas, self.bottom_bar, self.body,
                self.canvas)

    def _wave_snapshot(self) -> dict:
        """Кольори та картинки всіх видимих елементів із позицією на діагоналі."""
        photos = {str(i): i for cache in (self.button_images, self.ui_icons)
                  for i in cache.values()}
        photos.update(getattr(self, "_wave_photos", {}))
        rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
        rw = max(1, self.root.winfo_width())
        rh = max(1, self.root.winfo_height())

        def place(x: float, y: float) -> float:
            return max(0.0, min(1.0, (x / rw + y / rh) / 2))

        snap = {("root",): [(self.root, None, "bg", self.root.cget("bg"), 0.5, None)]}
        for w in self._wave_widgets():
            if not w.winfo_ismapped():
                continue
            ox, oy = w.winfo_rootx() - rx, w.winfo_rooty() - ry
            width, height = w.winfo_width(), w.winfo_height()
            snap[(str(w),)] = [(w, None, "bg", w.cget("bg"),
                                place(ox + width / 2, oy + height / 2), None)]
            if not isinstance(w, tk.Canvas):
                continue
            left, top = w.canvasx(0), w.canvasy(0)
            for item in w.find_all():
                kind, box = w.type(item), w.bbox(item)
                if not box or box[3] < top or box[1] > top + height:
                    continue
                pos = place(ox + (box[0] + box[2]) / 2 - left,
                            oy + (box[1] + box[3]) / 2 - top)
                x, y = w.coords(item)[:2]
                options = (("image",) if kind == "image" else
                           ("fill", "outline") if kind in ("rectangle", "polygon")
                           else ("fill",) if kind in ("text", "line") else ())
                for opt in options:
                    value = str(w.itemcget(item, opt))
                    pil = None
                    if opt == "image":
                        if value not in photos:
                            continue
                        pil = ImageTk.getimage(photos[value])
                    key = (str(w), kind, round(x), round(y), opt)
                    snap.setdefault(key, []).append((w, item, opt, value, pos, pil))
        return snap

    def _wave_caption(self, colors: tuple, dark: bool) -> None:
        """Заголовок і рамка вікна (DWM) у проміжних кольорах."""
        self._caption_now = colors
        try:
            hwnd = user32.GetParent(self.root.winfo_id())
            values = [(20, int(dark))] + [
                (attr, int(c[5:7] + c[3:5] + c[1:3], 16))
                for attr, c in zip((35, 36, 34), colors)]
            for attr, value in values:
                data = wintypes.DWORD(value)
                dwmapi.DwmSetWindowAttribute(
                    hwnd, attr, ctypes.byref(data), ctypes.sizeof(data))
        except (OSError, tk.TclError):
            pass

    def _wave_start(self, new_key: str) -> None:
        old_key, old_pal = self.theme_key, self.pal
        caption_old = (getattr(self, "_caption_now", None) if getattr(self, "_wave_tracks", None)
                       else None) or (str(old_pal["bg"]), str(old_pal["fg"]),
                                      WINDOW_BORDERS[old_key])
        try:
            alpha_old = float(self.root.attributes("-alpha"))
        except tk.TclError:
            alpha_old = float(old_pal["alpha"])
        old = self._wave_snapshot()

        # усе нижче виконується в одному виклику, тому нова тема не "блимає"
        self._theme_pending = new_key
        self._swap_theme()
        new = self._wave_snapshot()

        tracks, temps = [], {}
        for key, entries in new.items():
            for (w, item, opt, end, pos, end_pil), before in zip(entries, old.get(key, [])):
                start, start_pil = before[3], before[5]
                if start == end:
                    continue
                if opt == "image":
                    if start_pil.size != end_pil.size:
                        continue
                    photo = ImageTk.PhotoImage(start_pil)
                    temps[str(photo)] = photo
                    shown = str(photo)
                elif len(start) == len(end) == 7 and start[0] == end[0] == "#":
                    photo, shown = None, start
                else:
                    continue
                track = [w, item, opt, start, end, pos, start_pil, end_pil,
                         photo, shown, 0.0]
                self._wave_set(track, shown)
                tracks.append(track)
        self._wave_tracks, self._wave_photos = tracks, temps

        caption_new = (str(self.pal["bg"]), str(self.pal["fg"]), WINDOW_BORDERS[new_key])
        alpha_new = float(self.pal["alpha"])
        self._wave_caption(caption_old, old_key != "light")

        def step(eased: float) -> None:
            t = 1 - max(0.0, 1 - eased) ** (1 / 3)  # назад до лінійного часу
            self._wave_frame(t)
            self.root.attributes("-alpha", alpha_old + (alpha_new - alpha_old) * t)
            self._wave_caption(
                tuple(self._lerp(a, b, t) for a, b in zip(caption_old, caption_new)),
                (old_key if t < 0.5 else new_key) != "light")

        self._tween("theme", 260, step, self._wave_finish)

    @staticmethod
    def _wave_set(track: list, value: str) -> None:
        w, item, opt = track[:3]
        if item is None:
            w.configure(bg=value)
        else:
            w.itemconfigure(item, **{opt: value})
        track[9] = value

    @staticmethod
    def _wave_owned(track: list) -> bool:
        """False, якщо елемент видалено або його вже перемалював інший код."""
        w, item, opt = track[:3]
        now = w.cget("bg") if item is None else w.itemcget(item, opt)
        return str(now) == track[9]

    def _wave_frame(self, t: float) -> None:
        for track in self._wave_tracks:
            _w, _item, opt, start, end, pos, start_pil, end_pil, photo, _shown, last = track
            # 260 мс: фронт іде 130 мс, кожен елемент перетікає ще 130 мс
            u = max(0.0, min(1.0, t * 2 - pos))
            u = round(u * u * (3 - 2 * u) * 24) / 24
            if u == last or not self._wave_owned(track):
                continue
            track[10] = u
            if opt == "image":
                photo.paste(Image.blend(start_pil, end_pil, u))
            else:
                self._wave_set(track, self._lerp(start, end, u))

    def _wave_finish(self) -> None:
        for track in getattr(self, "_wave_tracks", []):
            if self._wave_owned(track):
                self._wave_set(track, track[4])
        self._wave_tracks, self._wave_photos = [], {}
        self._caption_now = None
        self._apply_window_alpha()
        self._apply_win32_style(flush=False)

    # ---------- анімації: таймер живе лише під час переходу ----------
    def _stop_tween(self, key: str) -> None:
        aid = self._tweens.pop(key, None)
        if aid is not None:
            self.root.after_cancel(aid)

    def _tween(self, key: str, ms: int, step, done=None) -> None:
        self._stop_tween(key)
        t0 = time.perf_counter()

        def frame() -> None:
            t = min(1.0, (time.perf_counter() - t0) * 1000 / ms)
            try:
                step(1.0 - (1.0 - t) ** 3)
            except tk.TclError:
                self._tweens.pop(key, None)
                return
            if t < 1.0:
                self._tweens[key] = self.root.after(15, frame)
            else:
                self._tweens.pop(key, None)
                if done:
                    done()

        self._tweens[key] = self.root.after(1, frame)

    @staticmethod
    def _lerp(a, b, t: float) -> str:
        a, b = str(a), str(b)
        mixed = (round(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t)
                 for i in (1, 3, 5))
        return "#" + "".join(f"{v:02x}" for v in mixed)

    def _fade_hover(self, group: str, targets: dict, redraw) -> None:
        start = {k: self.hov[k] for k in targets}

        def step(e: float) -> None:
            for k, on in targets.items():
                self.hov[k] = start[k] + (float(on) - start[k]) * e
            redraw()

        self._tween(group, 130, step)

    def _hover_bottom(self) -> None:
        self._fade_hover(
            "bottom", {k: self.bottom_hover == k for k in ("excl", "theme")},
            lambda: self._draw_bottom_bar(force=True))

    def _hover_arrows(self) -> None:
        self._fade_hover(
            "arrows", {k: self.arrow_hover == k for k in ("older", "newer")},
            lambda: self._draw_switcher(force=True))

    def _slide_tab(self) -> None:
        start, end = self.tab_pos, float(self.mode == "week")

        def step(e: float) -> None:
            self.tab_pos = start + (end - start) * e
            self._draw_mode_bar()

        self._draw_mode_bar()
        self._tween("tab", 160, step)

    def _dismiss(self, popup: tk.Toplevel, animate: bool) -> None:
        key = f"popup{popup}"
        self._stop_tween(key)
        try:
            # вікно, що згасає, не повинно реагувати на фокус чи кліки
            popup.unbind("<FocusOut>")
            for child in popup.winfo_children():
                child.unbind("<Button-1>")
                child.unbind("<Motion>")
            if not animate:
                popup.destroy()
                return
            alpha = float(popup.attributes("-alpha"))
        except tk.TclError:
            return
        self._fading[key] = popup

        def done() -> None:
            self._fading.pop(key, None)
            popup.destroy()

        if getattr(popup, "slide_close", False):
            x, y = popup.winfo_x(), popup.winfo_y()

            def back(e: float) -> None:
                t = 1 - max(0.0, 1 - e) ** (1 / 3)  # лінійний час із ease-out
                r = t ** 3  # відкриття, програне у зворотному порядку
                popup.geometry(f"+{x}+{round(y + 8 * r)}")
                popup.attributes("-alpha", alpha * (1 - r))

            self._tween(key, 150, back, done)
            return
        self._tween(key, 120, lambda e: popup.attributes("-alpha", alpha * (1 - e)), done)

    # ---------- шапка: булавка й шестерня ----------
    def _draw_header(self) -> None:
        c, s, p = self.total_canvas, self.s, self.pal
        mid, r = int(22 * s), int(13 * s)  # та сама геометрія, що у фільтра й сортування
        # середина цифр на одній осі з кнопками
        c.coords(self._total_text_id, 0,
                 mid + self.f_total.metrics("linespace") // 2
                 - self.f_total.metrics("ascent") + round(self.timer_ink / 2))
        light = self.theme_key == "light"
        edge_rest = p["accent"] if light else p["card_border"]
        edge_over = p["accent"] if light else p["accent_soft"]
        x = c.winfo_width() - int(14 * s)
        for tag, cmd in (("gear", self._toggle_settings), ("pin", self._toggle_pin)):
            if not c.find_withtag(tag):  # створюємо раз: hover не перебудовує елементи
                c.create_image(0, 0, anchor="nw", tags=("hdr", tag, tag + "_bg"))
                c.create_image(0, 0, tags=("hdr", tag, tag + "_icon"))
                c.tag_bind(tag, "<Button-1>", lambda _e, f=cmd: f())
                c.tag_bind(tag, "<Enter>", lambda _e, k=tag: self._hover_header(k, True))
                c.tag_bind(tag, "<Leave>", lambda _e, k=tag: self._hover_header(k, False))
            t = round(self.hov.setdefault(tag, 0.0) * 6) / 6  # обмежує кеш картинок
            mix = round(self.pin_mix * 6) / 6 if tag == "pin" else 0.0
            on = self._lerp(p["accent"], p["accent_soft"], t)
            fill = self._lerp(self._lerp(p["card"], p["card_hover"], t), on, mix)
            edge = self._lerp(self._lerp(edge_rest, edge_over, t), on, mix)
            c.coords(tag + "_bg", x - r, mid - r)
            c.itemconfigure(tag + "_bg", image=self._button_image(r * 2, r * 2, fill, edge))
            color = str(p["on_accent"] if mix > 0.5 else p["fg"] if t > 0.5 else p["muted"])
            c.coords(tag + "_icon", x, mid)
            c.itemconfigure(tag + "_icon", image=self._ui_icon(tag, color))
            x -= r * 2 + int(6 * s)

    def _hover_header(self, tag: str, on: bool) -> None:
        c = self.total_canvas
        # після інших обробників руху, щоб вони не скинули курсор
        c.after_idle(lambda: c.configure(cursor="hand2" if on else ""))
        self._fade_hover("hdr_" + tag, {tag: on}, self._draw_header)

    def _toggle_pin(self) -> None:
        self.pinned = not self.pinned
        self.root.attributes("-topmost", self.pinned)
        self._save_setting("pinned", self.pinned)
        if self.panel is not None:
            self.panel.attributes("-topmost", self.pinned)
        start, end = self.pin_mix, float(self.pinned)

        def step(e: float) -> None:
            self.pin_mix = start + (end - start) * e
            self._draw_header()

        self._tween("pin", 160, step)

    def _save_setting(self, key: str, value) -> None:
        data = read_json_dict(SETTINGS_PATH)
        data[key] = value
        write_json(SETTINGS_PATH, data)

    # ---------- нагадування про перерву ----------
    def _break_tick(self) -> None:
        try:
            self._break_step()
        except Exception:
            applog.log.exception("Break reminder failed")
        finally:
            self._break_after_id = self.root.after(5000, self._break_tick)

    def _break_step(self) -> None:
        now = time.monotonic()
        gap, self._break_last = now - self._break_last, now
        idle = idle_seconds()
        # великий проміжок означає сон комп’ютера
        if not self.break_on or idle >= IDLE_RESET or gap >= IDLE_RESET:
            self._worked = 0.0
        else:
            self._worked += gap
            if self._worked >= self.break_min * 60:
                self._worked = 0.0
                try:
                    self.tray.notify(tr("break_msg", m=self.break_min), tr("app_title"))
                except Exception:
                    self.root.bell()
        try:
            self._check_limits()
        except Exception:
            applog.log.exception("Limit check failed")

    # ---------- перетягування та власник попапів ----------
    def _make_draggable(self, popup: tk.Toplevel, handles: tuple, limit) -> None:
        grab: list[int] = []

        def press(ev) -> None:
            grab.clear()
            if ev.widget not in handles or ev.y_root - popup.winfo_rooty() > limit():
                return
            self._stop_tween(f"popup{popup}")  # анімація відкриття не тягне назад
            popup.attributes("-alpha", getattr(popup, "rest_alpha", 1.0))
            grab.extend((ev.x_root - popup.winfo_x(), ev.y_root - popup.winfo_y()))

        def move(ev) -> None:
            if grab:
                popup.geometry(f"+{ev.x_root - grab[0]}+{ev.y_root - grab[1]}")

        popup.bind("<ButtonPress-1>", press)
        popup.bind("<B1-Motion>", move)
        popup.bind("<ButtonRelease-1>", lambda _e: grab.clear())

    def _set_owner(self, win: tk.Toplevel) -> None:
        """Windows згортає та ховає «власні» вікна разом із головним."""
        try:
            win.update_idletasks()
            set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
            set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            set_long.restype = ctypes.c_ssize_t
            set_long(user32.GetParent(win.winfo_id()), -8,
                     user32.GetParent(self.root.winfo_id()))
        except Exception:
            pass

    # ---------- панель налаштувань і категорій ----------
    def _close_panel(self, animate: bool = True) -> None:
        self._close_color_picker()  # спершу дочірній діалог
        popup, self.panel = self.panel, None
        if popup is not None:
            self._dismiss(popup, animate)

    def _on_root_unmap(self, event) -> None:
        if event.widget is self.root:
            self._close_popups()
            self._stop_bars()

    def _own_window(self, win: tk.Toplevel) -> None:
        """Робить вікно «власним» для головного (transient не діє з overrideredirect)."""
        try:
            set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
            set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            set_long.restype = ctypes.c_ssize_t
            child = user32.GetParent(win.winfo_id())
            owner = user32.GetParent(self.root.winfo_id())
            if child and owner:
                set_long(child, -8, owner)  # GWLP_HWNDPARENT
                corner = ctypes.c_int(2)
                dwmapi.DwmSetWindowAttribute(child, 33, ctypes.byref(corner), 4)
                c = str(self.pal["accent_soft"])
                border = wintypes.DWORD(int(c[5:7] + c[3:5] + c[1:3], 16))
                dwmapi.DwmSetWindowAttribute(child, 34, ctypes.byref(border), 4)
        except Exception:
            pass

    def _paint(self, chip: tk.Canvas, active: bool) -> None:
        key = f"chip{chip}"
        self._stop_tween(key)
        start, goal = chip.look["mix"], float(active)
        chip.look["active"] = active
        if start != goal:
            self._tween(key, 140,
                        lambda e: chip.restyle(mix=start + (goal - start) * e))

    def _panel(self, title: str) -> tk.Frame:
        self._close_popups()
        p, s = self.pal, self.s
        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        try:
            popup.attributes("-alpha", 0.0)  # без спалаху до початку анімації
        except tk.TclError:
            pass
        popup.attributes("-topmost", self.pinned)
        popup.configure(bg=str(p["accent_soft"]))
        inner = tk.Frame(popup, bg=str(p["card"]), padx=int(14 * s), pady=int(10 * s))
        inner.pack(padx=1, pady=1)
        head = tk.Frame(inner, bg=str(p["card"]))
        head.pack(fill="x", pady=(0, int(6 * s)))
        caption = tk.Label(head, text=title, font=self.f_nav, bg=str(p["card"]),
                           fg=str(p["fg"]), cursor="fleur")
        caption.pack(side="left")
        side, m = int(24 * s), int(6 * s)
        spacer = tk.Frame(head, width=side + int(8 * s), height=side,
                          bg=str(p["card"]), cursor="fleur")
        spacer.pack(side="right")  # місце під хрестик
        head.configure(cursor="fleur")
        self._make_draggable(
            popup, (popup, inner, head, caption, spacer),
            lambda: head.winfo_rooty() + head.winfo_height() - popup.winfo_rooty())
        self._close_btn(popup, side, self._close_panel).place(
            relx=1.0, x=-m - 1, y=m + 1, anchor="ne")
        popup.bind("<Escape>", lambda _e: self._close_panel())
        popup.slide_close = True
        self.panel = popup
        return inner

    def _chip(self, parent, text: str, active: bool, command,
              width: int | None = None) -> tk.Canvas:
        s = self.s
        width = width or self.f_pct.measure(text) + int(18 * s)
        return self._pill(parent, text, width, command, active, height=int(26 * s))

    def _field(self, parent, var: tk.StringVar, width: int,
               justify: str = "left",
               soft: bool = False) -> tuple[tk.Canvas, tk.Entry]:
        """Заокруглене поле вводу з внутрішніми відступами."""
        p, s = self.pal, self.s
        h = int(30 * s)
        track = self._lerp(p["card"], p["track"], 0.65) if soft else str(p["track"])
        field = tk.Canvas(parent, width=width, height=h, bg=str(p["card"]),
                          highlightthickness=0, bd=0, cursor="xterm")
        border = field.create_image(
            0, 0, anchor="nw",
            image=self._button_image(width, h, track, str(p["card_border"])))
        entry = tk.Entry(field, textvariable=var, font=self.f_time, justify=justify,
                         relief="flat", bd=0, highlightthickness=0, bg=track,
                         fg=str(p["fg"]), insertbackground=str(p["fg"]))
        # поле всередині Entry, щоб курсор не обрізався краєм; текст лишається на місці
        caret = max(2, round(2 * s))
        entry.configure(bd=caret, insertwidth=1, insertborderwidth=0)
        field.create_window(width // 2, h // 2, window=entry,
                            width=width - int(20 * s) + caret * 2)
        for event, key in (("<FocusIn>", "accent"), ("<FocusOut>", "card_border")):
            entry.bind(event, lambda _e, k=key: field.itemconfigure(
                border, image=self._button_image(width, h, track, str(p[k]))))
        field.bind("<Button-1>", lambda _e: entry.focus_set())
        self._short_caret(entry)
        return field, entry

    def _close_image(self, size: int, t: float) -> ImageTk.PhotoImage:
        t = round(t * 6) / 6
        bg = self._lerp(self.pal["track"], "#c9545f", t)  # приглушений червоний
        idle = self.pal["fg"] if self.theme_key == "light" else "#ffffff"
        fg = self._lerp(idle, "#ffffff", t)
        key = ("close", size, bg, fg)
        if key not in self.button_images:
            k = 4
            big = size * k
            img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((0, 0, big - 1, big - 1),
                                radius=int(7 * self.s) * k, fill=bg)
            a = round(big * 0.34)
            b = big - 1 - a  # симетрично відносно центру
            w = max(k, round(1.6 * self.s * k))
            for x0, y0, x1, y1 in ((a, a, b, b), (a, b, b, a)):
                d.line((x0, y0, x1, y1), fill=fg, width=w)
                for x, y in ((x0, y0), (x1, y1)):
                    d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=fg)
            self.button_images[key] = ImageTk.PhotoImage(
                img.resize((size, size), Image.Resampling.LANCZOS))
        return self.button_images[key]

    def _close_btn(self, parent, size: int, command) -> tk.Canvas:
        cv = tk.Canvas(parent, width=size, height=size, bg=str(self.pal["card"]),
                       highlightthickness=0, bd=0, cursor="hand2")
        item = cv.create_image(0, 0, anchor="nw", image=self._close_image(size, 0.0))
        look = {"t": 0.0}

        def hover(goal: float) -> None:
            start = look["t"]

            def step(e: float) -> None:
                look["t"] = start + (goal - start) * e
                cv.itemconfigure(item, image=self._close_image(size, look["t"]))

            self._tween(f"close{cv}", 130, step)

        cv.bind("<Enter>", lambda _e: hover(1.0))
        cv.bind("<Leave>", lambda _e: hover(0.0))
        cv.bind("<Button-1>", lambda _e: command())
        return cv

    def _row(self, parent) -> tk.Frame:
        row = tk.Frame(parent, bg=str(self.pal["card"]))
        row.pack(fill="x", pady=int(4 * self.s))
        return row

    def _place_panel(self) -> None:
        popup, s = self.panel, self.s
        popup.update_idletasks()
        w, h = popup.winfo_reqwidth(), popup.winfo_reqheight()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - w) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - h) // 2
        x = max(int(8 * s), min(x, self.root.winfo_screenwidth() - w - int(8 * s)))
        y = max(int(8 * s), min(y, self.root.winfo_screenheight() - h - int(8 * s)))
        popup.geometry(f"+{x}+{y}")
        self._own_window(popup)
        popup.lift()
        popup.focus_force()
        self._animate_popup_open(popup, x, y)

    def _open_settings(self) -> None:
        self.export_mode = self.mode
        self._build_settings(self._panel(tr("settings")))
        self.panel.is_settings = True
        self._place_panel()

    def _toggle_settings(self) -> None:
        if getattr(self.panel, "is_settings", False):
            self._close_panel()  # плавне згасання
        else:
            self._open_settings()

    def _build_settings(self, box: tk.Frame) -> None:
        p, s = self.pal, self.s
        presets: dict[int, tk.Canvas] = {}
        modes: dict[str, tk.Canvas] = {}
        height = int(30 * s)  # одна висота з полем вводу

        def chip_button(parent, text: str, active: bool, command,
                        width: int) -> tk.Canvas:
            chip = self._pill(parent, text, width, command, active,
                              height=height, soft=True)
            chip.restyle(ring=True)  # рамка лише для кнопок «Налаштувань»
            return chip

        def sync() -> None:
            toggle.restyle(text=tr("enabled") if self.break_on else tr("disabled"))
            self._paint(toggle, self.break_on)
            for m, chip in presets.items():
                self._paint(chip, self.break_min == m)
            for m, chip in modes.items():
                self._paint(chip, self.export_mode == m)

        def set_break(on: bool, minutes: int) -> None:
            self.break_on, self.break_min, self._worked = on, minutes, 0.0
            self._save_setting("break_on", on)
            self._save_setting("break_min", minutes)
            var.set(str(minutes))
            sync()

        def set_mode(mode: str) -> None:
            self.export_mode = mode
            sync()

        def flash(chip: tk.Canvas) -> None:
            self._paint(chip, True)
            self.root.after(260, lambda: chip.winfo_exists() and self._paint(chip, False))

        def label(parent, text: str) -> None:
            tk.Label(parent, text=text, font=self.f_time, bg=str(p["card"]),
                     fg=str(p["fg"])).pack(side="left", padx=(0, int(8 * s)))

        gap = int(4 * s)
        col = self.f_pct.measure(tr("week")) + int(18 * s)
        longest = max(self.f_pct.measure(v["_name"]) for v in TRANSLATIONS.values()) + int(8 * s)
        col = max(col, longest)  # одна колонка експорту
        lead = max(self.f_time.measure(x) for x in (tr("custom_min"), tr("export"), tr("language"))) + int(14 * s)
        lead = (lead + 3) // 4 * 4
        total = lead + col * 4 + gap * 3  # спільна ширина всіх рядів
        quarter = (total - gap * 3) // 4
        half = col * 2 + gap

        def cell(widget, column: int, span: int = 1) -> None:
            widget.grid(row=0, column=column, columnspan=span,
                        padx=(gap if column > first else 0, 0))

        def lead_label(parent, text: str) -> None:
            parent.columnconfigure(0, minsize=lead)
            tk.Label(parent, text=text, font=self.f_time, bg=str(p["card"]),
                     fg=str(p["fg"])).grid(row=0, column=0, sticky="w")

        row = self._row(box)
        label(row, tr("break_label"))
        toggle = chip_button(row, tr("enabled") if self.break_on else tr("disabled"), self.break_on,
                            lambda: set_break(not self.break_on, self.break_min),
                            width=total - row.winfo_children()[0].winfo_reqwidth() - int(8 * s))
        toggle.pack(side="left")

        row = self._row(box)
        first = 0
        for i, (text, m) in enumerate(((tr("m30"), 30), (tr("h1"), 60),
                                       (tr("h15"), 90), (tr("h2"), 120))):
            presets[m] = chip_button(row, text, self.break_min == m,
                                    lambda m=m: set_break(self.break_on, m), width=quarter)
            cell(presets[m], i)

        row = self._row(box)
        first = 1
        lead_label(row, tr("custom_min"))
        var = tk.StringVar(master=box, value=str(self.break_min))
        field, entry = self._field(row, var, half, justify="center", soft=True)
        cell(field, 1, 2)

        def apply_custom(_e=None) -> None:
            value = var.get().strip()
            if value.isdecimal() and 1 <= int(value) <= 600:
                set_break(self.break_on, int(value))
                flash(apply_chip)
            else:
                var.set(str(self.break_min))

        entry.bind("<Return>", apply_custom)
        apply_chip = chip_button(row, tr("apply"), False, apply_custom, width=half)
        cell(apply_chip, 3, 2)

        tk.Frame(box, height=max(1, int(s)), bg=str(p["card_border"])).pack(
            fill="x", pady=int(9 * s))  # тонкий роздільник блоків
        row = self._row(box)
        lead_label(row, tr("export"))
        for i, (text, mode) in enumerate(((tr("day"), "day"), (tr("week"), "week")), 1):
            modes[mode] = chip_button(row, text, self.export_mode == mode,
                                     lambda m=mode: set_mode(m), width=col)
            cell(modes[mode], i)
        for i, fmt in enumerate(("csv", "json"), 3):
            chip = chip_button(row, fmt.upper(), False, lambda: None, width=col)
            chip.bind("<Button-1>", lambda _e, f=fmt, c=chip: (flash(c), self._export(f)))
            cell(chip, i)

        row = self._row(box)
        lead_label(row, tr("import"))

        def do_import() -> None:
            flash(import_chip)
            self._import()

        import_chip = chip_button(row, "CSV / JSON", False, do_import,
                                  width=col * 4 + gap * 3)
        cell(import_chip, 1, 4)

        codes = list(TRANSLATIONS)
        for i, code in enumerate(codes):
            if i % 4 == 0:
                row = self._row(box)
                lead_label(row, tr("language") if i == 0 else "")
            chip = chip_button(row, TRANSLATIONS[code]["_name"], code == LANG,
                               lambda c=code: self.root.after_idle(self._set_language, c),
                               width=col)
            cell(chip, i % 4 + 1)

    def _set_language(self, code: str) -> None:
        global LANG
        if code == LANG:
            return
        self._close_popups()
        LANG = code
        self._save_setting("language", code)
        self.root.title(tr("app_title"))
        if self.tray is not None:
            self.tray.title = tr("app_title")
            self.tray.update_menu()
        self.options_stamp = self.view_stamp = self.struct_sig = None
        self.last_mode_sig = self.last_switch_sig = self.last_chart_sig = None
        self.last_bottom_bar_sig = self.last_filter_sig = None
        self._sync_options()
        self._draw_mode_bar()
        self._update_data_view()
        self._draw_chart(force=True)
        self._draw_bottom_bar(force=True)
        self._open_settings()

    # ---------- денні ліміти ----------
    def _limits(self, key: str) -> dict[str, int]:
        sig = file_signature(SETTINGS_PATH)  # step2: читати лише після змін
        cache = getattr(self, "_settings_cache", None)
        if cache is None or cache[0] != sig or not cache[1]:
            cache = self._settings_cache = (sig, read_json_dict(SETTINGS_PATH))
        raw = cache[1].get(key)
        if not isinstance(raw, dict):
            return {}
        return {k: v for k, v in raw.items() if type(v) is int and v > 0}

    @staticmethod
    def _fmt_limit(seconds: int) -> str:
        h, m = divmod((max(0, seconds) + 59) // 60, 60)
        return tr("lim_hm" if m else "lim_h", h=h, m=m) if h else tr("lim_m", m=m)

    def _limit_status(self, items: list) -> list[list[tuple]]:
        """Для кожної групи: [(вид, ключ, назва, використано с, ліміт с)]."""
        apps, cats = self._limits("app_limits"), self._limits("category_limits")
        totals: dict[str, int] = {}
        for _name, secs, _exe, exes in items:
            cat = self._category_of(exes)
            totals[cat] = totals.get(cat, 0) + secs
        result = []
        for name, secs, _exe, exes in items:
            found = []
            key = next((e.lower() for e in sorted(exes) if e.lower() in apps), None)
            if key:
                found.append(("app", key, name, secs, apps[key] * 60))
            cat = self._category_of(exes)
            if cat in cats:
                found.append(("cat", cat, tr("of_cat", name=cat_label(cat)), totals[cat], cats[cat] * 60))
            result.append(found)
        return result

    def _check_limits(self) -> None:
        if not (self._limits("app_limits") or self._limits("category_limits")):
            return
        today = date.today().isoformat()
        stamp = (today, file_signature(LOG_PATH), frozenset(self.user_excluded))
        cache = getattr(self, "_limit_log", None)
        if cache is None or cache[0] != stamp:
            data = read_log(self.user_excluded)
            if data is None:
                return
            cache = self._limit_log = (stamp, data.get(today, {}))
        sent = self.__dict__.setdefault("_limit_sent", set())
        messages = []
        for found in self._limit_status(self._group_apps(cache[1])):
            for kind, key, name, used, limit in found:
                left = limit - used
                if left > 600:
                    continue
                mark = (today, kind, key, limit, left <= 0)
                if mark in sent:
                    continue
                sent.add(mark)
                messages.append(
                    tr("lim_done", name=name, limit=self._fmt_limit(limit)) if left <= 0
                    else tr("lim_left", name=name, left=self._fmt_limit(left)))
        if messages:
            try:
                self.tray.notify("\n".join(messages)[:250], tr("app_title"))
            except Exception:
                self.root.bell()

    def _limit_room(self, exes: set[str]) -> int:
        if self.mode != "day":
            return 0
        limited = (self._category_of(exes) in self._limits("category_limits")
                   or any(e.lower() in self._limits("app_limits") for e in exes))
        return self.f_pct.measure(tr("lim_sample")) + int(8 * self.s) if limited else 0

    def _paint_limits(self) -> None:
        c, s, p = self.canvas, self.s, self.pal
        if self.mode != "day":
            c.delete("lim")
            self._lim_sig = None
            return
        right = c.winfo_width() - int(12 * s) - self.f_time.measure("00:00:00") - int(10 * s)
        plan = []
        for row, box, found in zip(self.rows, self.card_hitboxes,
                                   self._limit_status(self.items)):
            color = str(p["accent"])
            text = text_color = None
            full = False
            if found:
                def rank(f: tuple) -> tuple:
                    left = f[4] - f[3]
                    level = 2 if left <= 0 else int(left <= 600 or f[3] >= 0.8 * f[4])
                    return level, -left

                best = max(found, key=rank)
                level = rank(best)[0]
                color = (color, "#F59E0B", "#EF4444")[level]
                text = f"{self._fmt_limit(best[4] - best[3])} / {self._fmt_limit(best[4])}"
                text_color = str(p["muted"]) if not level else color
                full = level == 2
            plan.append((row["fill_id"], color, text, text_color, full, box[0],
                         row["x0"], row["top"], row["bottom"], row["span"]))
        signature = (right, tuple(plan))
        if signature == getattr(self, "_lim_sig", None):
            return
        self._lim_sig = signature
        c.delete("lim")
        for fill_id, color, text, text_color, full, y, x0, top, bottom, span in plan:
            if text:
                c.create_text(right, y + int(16 * s), anchor="e", font=self.f_pct,
                              tags="lim", fill=text_color, text=text)
            if full:
                c.create_rectangle(x0, top, x0 + span, bottom, fill=color,
                                   width=0, tags="lim")
            c.itemconfigure(fill_id, fill=color)

    def _open_limit_dialog(self, kind: str, title: str, exes) -> None:
        setting = "app_limits" if kind == "app" else "category_limits"
        limits = self._limits(setting)
        keys = sorted(e.lower() for e in exes) if kind == "app" else [title]
        current = next((limits[k] for k in keys if k in limits), 0)
        box = self._panel(tr("daily_limit"))
        p, s = self.pal, self.s
        card = str(p["card"])

        def text(parent, value: str, color: str = "fg") -> tk.Label:
            return tk.Label(parent, text=value, font=self.f_time, bg=card, fg=str(p[color]))

        text(box, self._fit(cat_label(title) if kind == "cat" else title, int(230 * s))).pack(anchor="w")
        row = self._row(box)
        fields = []
        for value, unit in zip(divmod(current or 120, 60), (tr("h_unit"), tr("m_unit"))):
            var = tk.StringVar(master=box, value=str(value))
            field, entry = self._field(row, var, int(70 * s), justify="center", soft=True)
            field.pack(side="left")
            text(row, unit).pack(side="left", padx=(int(6 * s), int(12 * s)))
            fields.append((var, entry))
        error = text(box, tr("lim_off"), "muted")
        error.pack(anchor="w")

        def store(minutes: int) -> None:
            data = self._limits(setting)
            for k in keys:
                data.pop(k, None)
            if minutes:
                data[keys[0]] = minutes
            self._save_setting(setting, data)
            self._close_panel()
            self.struct_sig = None
            self._render()
            self._check_limits()

        def save(_e=None) -> None:
            values = [var.get().strip() or "0" for var, _entry in fields]
            if all(v.isdecimal() for v in values):
                minutes = int(values[0]) * 60 + int(values[1])
                if minutes <= 1440:
                    store(minutes)
                    return
            error.configure(text=tr("lim_bad"), fg="#ef5f7a")

        for _var, entry in fields:
            entry.bind("<Return>", save)
        row = self._row(box)
        self._pill(row, tr("save"), int(110 * s), save, True).pack(side="right")
        if current:
            self._pill(row, tr("lim_del"), int(120 * s),
                       lambda: store(0)).pack(side="left")
        self._place_panel()
        fields[0][1].focus_set()

    def _open_category_limits(self) -> None:
        box = self._panel(tr("cat_limits"))
        limits = self._limits("category_limits")
        if not CATEGORIES:
            tk.Label(box, text=tr("no_cats"),
                     font=self.f_time, bg=str(self.pal["card"]), fg=str(self.pal["muted"]),
                     justify="center").pack(padx=int(12 * self.s), pady=int(18 * self.s))
        for name, color in CATEGORIES.items():
            label = cat_label(name)
            if name in limits:
                label = self._fit(f"{cat_label(name)} · {self._fmt_limit(limits[name] * 60)}",
                                  int(180 * self.s))
            self._pill(self._row(box), label, int(230 * self.s),
                       lambda n=name: self._open_limit_dialog("cat", n, ()),
                       dot=color).pack()
        self._place_panel()

    # ---------- категорії ----------
    def _category_of(self, exes: set[str]) -> str | None:
        for exe in sorted(exes):
            name = self.categories.get(exe.lower())
            if name in CATEGORIES:
                return name
        return None

    def _pill(self, parent, text: str, width: int, command,
              active: bool = False, dot: str | None = None,
              height: int | None = None, soft: bool = False) -> tk.Canvas:
        p, s = self.pal, self.s
        h = height or int(28 * s)
        cv = tk.Canvas(parent, width=width, height=h, bg=str(p["card"]),
                       highlightthickness=0, bd=0, cursor="hand2")
        back = cv.create_image(0, 0, anchor="nw")
        if dot:
            cv.create_image(int(14 * s), h // 2, image=self._ui_icon("dot", dot))
        label = cv.create_text(width // 2, h // 2, font=self.f_pct)
        look = {"t": 0.0, "text": text, "active": active, "armed": False,
                "mix": float(active)}

        def draw(t: float) -> None:
            look["t"] = t
            t = round(t * 6) / 6  # обмежує кеш картинок
            mix = round(look["mix"] * 6) / 6
            rest = self._lerp(p["card"], p["track"], 0.65) if soft else p["track"]
            base = self._lerp(rest, p["accent"], mix)
            over = self._lerp(self._lerp(rest, p["accent"], 0.3),
                              p["accent_soft"], mix)
            fill = "#d9485f" if look["armed"] else self._lerp(base, over, t)
            fg = "#ffffff" if look["armed"] else self._lerp(p["fg"], p["on_accent"], mix)
            cv.itemconfigure(back, image=(
                self._ringed_image(width, h, fill, mix)
                if look.get("ring") and self.theme_key == "light"
                else self._button_image(width, h, fill, fill)))
            cv.itemconfigure(label, text=look["text"], fill=fg)

        def hover(on: float) -> None:
            a = look["t"]
            self._tween(f"pill{cv}", 130, lambda e: draw(a + (on - a) * e))

        def restyle(**changes) -> None:
            if "active" in changes:
                changes.setdefault("mix", float(changes["active"]))
            look.update(changes)
            draw(look["t"])

        def leave(_e) -> None:
            if look["armed"]:  # відвели курсор: скасування
                restyle(armed=False, text=text)
            hover(0.0)

        draw(0.0)
        cv.look, cv.restyle = look, restyle
        cv.bind("<Enter>", lambda _e: hover(1.0))
        cv.bind("<Leave>", leave)
        cv.bind("<Button-1>", lambda _e: command())
        return cv

    def _ringed_image(self, w: int, h: int, fill: str,
                      mix: float) -> ImageTk.PhotoImage:
        """Фіолетова рамка; в активної кнопки ще біла всередині."""
        accent, s = str(self.pal["accent"]), self.s
        key = ("ringed", w, h, fill, mix, accent)
        if key not in self.button_images:
            k = 4
            line = max(1, round(s)) * k
            radius = int(7 * s) * k
            img = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=radius,
                                fill=fill, outline=accent, width=line)
            if mix:
                d.rounded_rectangle(
                    (line, line, w * k - 1 - line, h * k - 1 - line),
                    radius=radius - line, width=line,
                    outline=self._lerp(fill, "#ffffff", mix))
            self.button_images[key] = ImageTk.PhotoImage(
                img.resize((w, h), Image.Resampling.LANCZOS))
        return self.button_images[key]

    def _delete_category(self, name: str) -> None:
        CATEGORIES.pop(name, None)
        custom = read_json_dict(CUSTOM_CATS_PATH)
        if custom.pop(name, None) is None:  # вбудована: запам'ятати видалення
            removed = set(read_json_dict(REMOVED_CATS_PATH).get("names", []))
            write_json(REMOVED_CATS_PATH, {"names": sorted(removed | {name})})
        else:
            write_json(CUSTOM_CATS_PATH, custom)
        self.categories = {k: v for k, v in self.categories.items() if v != name}
        write_json(CATEGORIES_PATH, self.categories)
        self.struct_sig = None
        self._render()

    def _open_category_menu(self, exes: set[str]) -> None:
        box = self._panel(tr("cat"))
        width = int(230 * self.s)
        current = self._category_of(exes)
        pills: dict[str | None, tk.Canvas] = {}

        def click(name: str | None) -> None:
            if pills[name].look["armed"]:
                pills.pop(name).master.destroy()  # без перебудови вікна
                self._delete_category(name)
                if self._category_of(exes) is None:
                    pills[None].restyle(active=True)
                return
            for exe in exes:
                if name:
                    self.categories[exe.lower()] = name
                else:
                    self.categories.pop(exe.lower(), None)
            write_json(CATEGORIES_PATH, self.categories)
            self._close_panel()
            self.struct_sig = None
            self._render()

        def arm(name: str) -> None:
            pills[name].restyle(armed=True, text=tr("cat_delete"))

        for name in (*CATEGORIES, None):
            pill = self._pill(self._row(box), cat_label(name) if name else tr("no_cat"), width,
                              lambda n=name: click(n), name == current,
                              CATEGORIES.get(name))
            pill.pack()
            pills[name] = pill
            if name:
                pill.bind("<Button-3>", lambda _e, n=name: arm(n))
        self._pill(self._row(box), tr("cat_add"), width,
                   lambda: self._open_new_category(exes)).pack()
        self._pill(self._row(box), tr("cat_limits_more"), width,
                   self._open_category_limits).pack()
        tk.Label(box, text=tr("cat_hint"), font=self.f_pct,
                 bg=str(self.pal["card"]), fg=str(self.pal["muted"])).pack()
        self._place_panel()

    def _swatch_image(self, color: str, alpha: int) -> ImageTk.PhotoImage:
        size = int(28 * self.s)
        ring = str(self.pal["fg"]) if self.theme_key == "light" else "#ffffff"
        key = ("swatch", size, color, ring, alpha)
        if key not in self.button_images:
            big = size * 4
            img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            rgb = tuple(int(ring[i:i + 2], 16) for i in (1, 3, 5))
            r, mid = int(big * 0.27), big // 2
            if alpha:
                line = max(4, round(5.5 * self.s))
                outer = r + round(4 * self.s) + line  # зазор близько 1 px
                d.ellipse((mid - outer, mid - outer, mid + outer, mid + outer),
                          outline=(*rgb, alpha), width=line)
            d.ellipse((mid - r, mid - r, mid + r, mid + r), fill=color)
            self.button_images[key] = ImageTk.PhotoImage(
                img.resize((size, size), Image.Resampling.LANCZOS))
        return self.button_images[key]

    def _open_new_category(self, exes: set[str]) -> None:
        box = self._panel(tr("cat_new"))
        popup = self.panel
        p, s = self.pal, self.s
        width, h = int(230 * s), int(34 * s)
        card, track = str(p["card"]), str(p["track"])

        field = tk.Canvas(box, width=width, height=h, bg=card, highlightthickness=0, bd=0)
        field.pack()
        border = field.create_image(
            0, 0, anchor="nw",
            image=self._button_image(width, h, track, str(p["card_border"])))
        var = tk.StringVar(master=box)
        entry = tk.Entry(field, textvariable=var, font=self.f_time, relief="flat", bd=0,
                         highlightthickness=0, bg=track, fg=str(p["fg"]),
                         insertbackground=str(p["fg"]), insertwidth=1)
        field.create_window(int(10 * s), h // 2, anchor="w", window=entry,
                            width=width - int(20 * s))
        for event, key in (("<FocusIn>", "accent"), ("<FocusOut>", "card_border")):
            entry.bind(event, lambda _e, k=key: field.itemconfigure(
                border, image=self._button_image(width, h, track, str(p[k]))))

        self._short_caret(entry)
        chosen = [DOT_PRESETS[0]]
        swatches: list[dict] = []
        row = self._row(box)
        size = int(28 * s)

        def fade(item: dict, over: float) -> None:
            start = item["t"]
            goal = 1.0 if item["color"] == chosen[0] else over * 0.4  # напівпрозора

            def step(e: float) -> None:
                item["t"] = start + (goal - start) * e
                alpha = round(item["t"] * 10) * 255 // 10
                item["cv"].itemconfigure(item["img"],
                                         image=self._swatch_image(item["color"], alpha))

            self._tween(f"sw{item['cv']}", 150, step)

        def pick(color: str) -> None:
            chosen[0] = color
            for item in swatches:
                fade(item, 0.0)

        def add_swatch(color: str) -> dict:
            cv = tk.Canvas(row, width=size, height=size, bg=card,
                           highlightthickness=0, bd=0, cursor="hand2")
            item = {"cv": cv, "color": color, "t": 0.0}
            item["img"] = cv.create_image(0, 0, anchor="nw",
                                          image=self._swatch_image(color, 0))
            cv.bind("<Enter>", lambda _e: fade(item, 1.0))
            cv.bind("<Leave>", lambda _e: fade(item, 0.0))
            cv.bind("<Button-1>", lambda _e: pick(item["color"]))
            cv.pack(side="left")
            swatches.append(item)
            return item

        for color in DOT_PRESETS:
            add_swatch(color)
        custom_item: list[dict] = []

        def apply_color(value: str) -> None:
            if popup is not self.panel:
                return
            if not custom_item:
                plus.pack_forget()
                custom_item.append(add_swatch(value))
                plus.pack(side="left")
            custom_item[0]["color"] = value
            pick(value)

        def ask_color() -> None:
            self._open_color_picker(chosen[0], apply_color, entry)

        plus = self._plus_button(row, size, ask_color)
        plus.pack(side="left")
        pick(chosen[0])
        error = tk.Label(box, text="", font=self.f_pct, bg=card, fg="#ef5f7a")
        error.pack(anchor="w")

        def save(_e=None) -> None:
            name = " ".join(var.get().split())
            taken = {n.casefold() for n in (*CATEGORIES, *all_tr("no_cat"), *(x for n in CATEGORIES if n in CAT_KEYS for x in all_tr(CAT_KEYS[n])))}
            custom = read_json_dict(CUSTOM_CATS_PATH)
            if not 1 <= len(name) <= 24:
                error.configure(text=tr("cat_len"))
            elif name.casefold() in taken:
                error.configure(text=tr("cat_exists"))
            elif len(custom) >= CUSTOM_LIMIT:
                error.configure(text=tr("cat_max", n=CUSTOM_LIMIT))
            else:
                CATEGORIES[name] = custom[name] = chosen[0]
                write_json(CUSTOM_CATS_PATH, custom)
                for exe in exes:
                    self.categories[exe.lower()] = name
                write_json(CATEGORIES_PATH, self.categories)
                self._close_panel()
                self.struct_sig = None
                self._render()

        entry.bind("<Return>", save)
        self._pill(box, tr("create"), width, save, True).pack()
        self._place_panel()
        entry.focus_set()

    def _plus_button(self, parent, size: int, command) -> tk.Canvas:
        p = self.pal
        cv = tk.Canvas(parent, width=size, height=size, bg=str(p["card"]),
                       highlightthickness=0, bd=0, cursor="hand2")
        item = cv.create_image(0, 0, anchor="nw")
        look = {"t": 0.0}

        def draw(t: float) -> None:
            look["t"] = t
            step = round(t * 6) / 6  # обмежує кеш картинок
            fill = self._lerp(p["track"], p["accent"], 0.3 * step)
            key = ("plus", size, fill, str(p["fg"]))
            if key not in self.button_images:
                big = size * 4
                img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
                d = ImageDraw.Draw(img)
                base, mid = int(big * 0.27), big // 2
                r = base + round(4 * self.s)  # +1 px: оптична компенсація
                d.ellipse((mid - r, mid - r, mid + r, mid + r), fill=fill)
                half, thick = round(base * 0.5), max(2, round(3 * self.s))
                for dx, dy in ((half, thick), (thick, half)):
                    d.rounded_rectangle((mid - dx, mid - dy, mid + dx, mid + dy),
                                        radius=thick, fill=str(p["fg"]))
                self.button_images[key] = ImageTk.PhotoImage(
                    img.resize((size, size), Image.Resampling.LANCZOS))
            cv.itemconfigure(item, image=self.button_images[key])

        def hover(goal: float) -> None:
            start = look["t"]
            self._tween(f"plus{cv}", 130, lambda e: draw(start + (goal - start) * e))

        draw(0.0)
        cv.bind("<Enter>", lambda _e: hover(1.0))
        cv.bind("<Leave>", lambda _e: hover(0.0))
        cv.bind("<Button-1>", lambda _e: command())
        return cv

    # ---------- власний вибір кольору ----------
    def _close_color_picker(self, animate: bool = False) -> None:
        popup, self.color_popup = self.color_popup, None
        if popup is not None:
            self._dismiss(popup, animate)

    def _rounded_photo(self, img: Image.Image) -> ImageTk.PhotoImage:
        w, h = img.size
        mask = Image.new("L", (w * 4, h * 4), 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            (0, 0, w * 4 - 1, h * 4 - 1), radius=int(7 * self.s) * 4, fill=255)
        mask = mask.resize((w, h), Image.Resampling.LANCZOS)
        back = Image.new("RGB", (w, h), str(self.pal["card"]))
        return ImageTk.PhotoImage(Image.composite(img, back, mask))

    def _open_color_picker(self, initial: str, on_pick, back: tk.Widget) -> None:
        if self.color_popup is not None:
            self.color_popup.lift()
            self.color_popup.focus_force()
            return
        panel = self.panel
        s, p = self.s, self.pal
        pw, ph, pad = int(260 * s), int(344 * s), int(14 * s)
        inner = pw - pad * 2
        sv_y, sv_h = int(42 * s), int(120 * s)
        hue_y, hue_h = int(172 * s), int(14 * s)
        chroma = "#fefdfc" if self.theme_key == "light" else "#020304"

        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-alpha", 0.0)
        popup.attributes("-topmost", self.pinned)
        popup.configure(bg=chroma)
        self._clear_light_border(popup)
        try:
            popup.attributes("-transparentcolor", chroma)
        except tk.TclError:
            pass
        cv = tk.Canvas(popup, width=pw, height=ph, bg=chroma,
                       highlightthickness=0, bd=0)
        cv.pack()
        draw_rounded_poly(cv, 0, 0, pw - 1, ph - 1, int(10 * s),
                          fill=str(p["card"]), outline=str(p["card_border"]), width=1)
        cv.create_text(pad, int(22 * s), anchor="w", text=tr("cat_color"),
                       font=self.f_nav, fill=str(p["fg"]))

        ramp = Image.linear_gradient("L")  # 0 угорі, 255 унизу
        across = ramp.transpose(Image.Transpose.ROTATE_90)  # 0 ліворуч
        full = Image.new("L", (256, 256), 255)
        hue_img = self._rounded_photo(Image.merge("HSV", (across, full, full))
                                      .convert("RGB").resize((inner, hue_h)))
        sat = across.resize((inner, sv_h))
        # мінімум 8, щоб чорний не збігся з кольором прозорості вікна
        val = (ramp.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
               .point(lambda v: max(v, 8)).resize((inner, sv_h)))

        def marker(color: str) -> ImageTk.PhotoImage:
            d, k = int(18 * s), 4
            big = d * k
            img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.ellipse((0, 0, big - 1, big - 1), fill=(0, 0, 0, 90))
            edge = round(s * k)
            draw.ellipse((edge, edge, big - 1 - edge, big - 1 - edge), fill="#ffffff")
            edge += round(2.5 * s * k)
            draw.ellipse((edge, edge, big - 1 - edge, big - 1 - edge), fill=color)
            return ImageTk.PhotoImage(img.resize((d, d), Image.Resampling.LANCZOS))

        hw, hh = int(8 * s), int(22 * s)
        handle = Image.new("RGBA", (hw * 4, hh * 4), (0, 0, 0, 0))
        ImageDraw.Draw(handle).rounded_rectangle(
            (0, 0, hw * 4 - 1, hh * 4 - 1), radius=hw * 2,
            fill="#ffffff", outline="#55555f", width=max(4, round(4 * s)))
        # посилання на popup, інакше Tkinter втрачає зображення
        popup.hue_img = hue_img
        popup.handle_img = ImageTk.PhotoImage(
            handle.resize((hw, hh), Image.Resampling.LANCZOS))

        sv_item = cv.create_image(pad, sv_y, anchor="nw")
        cv.create_image(pad, hue_y, anchor="nw", image=popup.hue_img)
        sv_mark = cv.create_image(0, 0)
        hue_mark = cv.create_image(0, 0, image=popup.handle_img)

        presets = ("#a594f9", "#7b66ee", "#4f9cf9", "#22b8cf",
                   "#20c997", "#3fbf7f", "#8fbf3f", "#e8c33a",
                   "#f59e42", "#f76b45", "#ef5f7a", "#e64980",
                   "#e879c6", "#be4bdb", "#9aa4b2", "#64748b")
        cell = inner / 8
        swatches = []
        for i, color in enumerate(presets):
            x = round(pad + cell * (i % 8 + 0.5))
            y = int((210 + 28 * (i // 8)) * s)
            swatches.append((x, y, color, cv.create_image(x, y)))

        var = tk.StringVar(master=popup)
        d_prev, field_y = int(30 * s), int(262 * s)
        preview = cv.create_image(pad, field_y, anchor="nw")
        field, entry = self._field(cv, var, inner - d_prev - int(8 * s))
        cv.create_window(pw - pad, field_y, anchor="ne", window=field)

        state = {"h": 0.0, "s": 0.0, "v": 0.0, "color": "", "drag": None,
                 "hover": None, "sync": False, "hue_drawn": None}

        def parse(text: str) -> str | None:
            t = text.strip().lstrip("#").lower()
            if len(t) == 6 and all(c in "0123456789abcdef" for c in t):
                return "#" + t
            return None

        def paint_swatches() -> None:
            for _x, _y, color, item in swatches:
                alpha = (255 if color == state["color"]
                         else 102 if color == state["hover"] else 0)
                cv.itemconfigure(item, image=self._swatch_image(color, alpha))

        def refresh(write: bool = True) -> None:
            h, sa, v = state["h"], state["s"], state["v"]
            if state["hue_drawn"] != h:
                state["hue_drawn"] = h
                hue = Image.new("L", (inner, sv_h), round(h * 255))
                popup.sv_img = self._rounded_photo(
                    Image.merge("HSV", (hue, sat, val)).convert("RGB"))
                cv.itemconfigure(sv_item, image=popup.sv_img)
            popup.prev_img = self._rounded_photo(
                Image.new("RGB", (d_prev, d_prev), state["color"]))
            cv.itemconfigure(preview, image=popup.prev_img)
            popup.mark_img = marker(state["color"])
            cv.itemconfigure(sv_mark, image=popup.mark_img)
            cv.coords(sv_mark, pad + sa * (inner - 1), sv_y + (1 - v) * (sv_h - 1))
            cv.coords(hue_mark, pad + h * (inner - 1), hue_y + hue_h / 2)
            paint_swatches()
            if write:
                state["sync"] = True
                var.set(state["color"])
                state["sync"] = False

        def set_hex(color: str, write: bool = True) -> None:
            rgb = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
            h, sa, v = colorsys.rgb_to_hsv(*rgb)
            state.update(h=h if sa else state["h"], s=sa, v=v, color=color)
            refresh(write)

        def drag(ev) -> None:
            if state["drag"] == "move":
                gx, gy = state["grab"]
                popup.geometry(f"+{ev.x_root - gx}+{ev.y_root - gy}")
                return
            if state["drag"] is None:
                return
            x = min(1.0, max(0.0, (ev.x - pad) / (inner - 1)))
            if state["drag"] == "hue":
                state["h"] = min(x, 0.999)
            else:
                state["s"] = x
                state["v"] = 1 - min(1.0, max(0.0, (ev.y - sv_y) / (sv_h - 1)))
            rgb = colorsys.hsv_to_rgb(state["h"], state["s"], state["v"])
            state["color"] = "#" + "".join(f"{round(c * 255):02x}" for c in rgb)
            refresh()

        def swatch_at(ev) -> str | None:
            r = 13 * s
            return next((c for x, y, c, _i in swatches
                         if abs(ev.x - x) <= r and abs(ev.y - y) <= r), None)

        def zone(ev) -> str | None:
            if pad <= ev.x <= pad + inner:
                if sv_y <= ev.y <= sv_y + sv_h:
                    return "sv"
                if hue_y - 4 * s <= ev.y <= hue_y + hue_h + 4 * s:
                    return "hue"
            return None

        def press(ev) -> None:
            if ev.y < sv_y:  # шапка
                self._stop_tween(f"popup{popup}")
                popup.attributes("-alpha", getattr(popup, "rest_alpha", 1.0))
                state["drag"] = "move"
                state["grab"] = (ev.x_root - popup.winfo_x(), ev.y_root - popup.winfo_y())
                return
            state["drag"] = zone(ev)
            color = swatch_at(ev)
            if color:
                set_hex(color)
            else:
                drag(ev)

        def motion(ev) -> None:
            color = swatch_at(ev)
            cv.configure(cursor="fleur" if ev.y < sv_y
                         else "hand2" if color or zone(ev) else "")
            if color != state["hover"]:
                state["hover"] = color
                paint_swatches()

        def typed(*_args) -> None:
            color = parse(var.get())
            if color and not state["sync"]:
                set_hex(color, write=False)

        def close() -> None:
            self._close_color_picker(animate=True)
            if back.winfo_exists():
                back.focus_force()

        def accept(_ev=None) -> None:
            if parse(var.get()) is None:
                var.set(state["color"])  # некоректний HEX: повернути останній
                return
            on_pick(state["color"])
            close()

        side, m = int(24 * s), int(6 * s)
        cv.create_window(pw - m, m, anchor="ne",
                         window=self._close_btn(cv, side, close))
        ok_w = self.f_pct.measure(tr("pick")) + int(28 * s)
        no_w = self.f_pct.measure(tr("cancel")) + int(24 * s)
        cv.create_window(pw - pad, int(304 * s), anchor="ne",
                         window=self._chip(cv, tr("pick"), True, accept, ok_w))
        cv.create_window(pw - pad - ok_w - int(6 * s), int(304 * s), anchor="ne",
                         window=self._chip(cv, tr("cancel"), False, close, no_w))

        set_hex(parse(initial) or presets[0])
        var.trace_add("write", typed)
        cv.bind("<Button-1>", press)
        cv.bind("<B1-Motion>", drag)
        cv.bind("<Motion>", motion)
        cv.bind("<Leave>", motion)
        entry.bind("<Return>", accept)
        popup.bind("<Escape>", lambda _e: close())

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - pw) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - ph) // 2
        x = max(int(8 * s), min(x, sw - pw - int(8 * s)))
        y = max(int(8 * s), min(y, sh - ph - int(8 * s)))
        popup.geometry(f"{pw}x{ph}+{x}+{y}")
        popup.update_idletasks()
        try:  # власник: вікно категорії, тому діалог завжди над ним
            set_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
            set_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            set_long.restype = ctypes.c_ssize_t
            set_long(user32.GetParent(popup.winfo_id()), -8,
                     user32.GetParent(panel.winfo_id()))
        except Exception:
            pass
        self.color_popup = popup
        popup.lift()
        popup.focus_force()
        entry.focus_set()
        self._animate_popup_open(popup, x, y)

    # ---------- експорт ----------
    def _export(self, fmt: str) -> None:
        if self._exporting:
            return
        self._exporting = True
        panel = self.panel
        try:
            if panel is not None:
                panel.attributes("-topmost", False)  # не перекривати діалог
            self._run_export(fmt)
        finally:
            self._exporting = False
            if panel is not None and panel is self.panel:
                panel.attributes("-topmost", self.pinned)

    def _run_export(self, fmt: str) -> None:
        if self.export_mode == "day":
            key = self._key_for(self.selected) if self.mode == "day" else date.today().isoformat()
            days = [date.fromisoformat(key)]
        else:
            offset = self.week_offset if self.mode == "week" else 0
            end = date.today() - timedelta(days=offset * 7)
            days = [end - timedelta(days=i) for i in range(6, -1, -1)]
        records = [
            {"date": d.isoformat(), "app": name,
             "category": cat_label(self._category_of(exes)) if self._category_of(exes) else tr("no_cat"),
             "seconds": secs, "time": fmt_time(secs)}
            for d in days
            for name, secs, _exe, exes in self._group_apps(self.data.get(d.isoformat(), {}))
        ]
        if not records:
            messagebox.showinfo(tr("export"), tr("no_period"), parent=self.root)
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, defaultextension=f".{fmt}",
            filetypes=[(fmt.upper(), f"*.{fmt}")],
            initialfile=f"screen_time_{days[0]}_{days[-1]}.{fmt}")
        if not path:
            return
        try:
            with open(path, "w", newline="",
                      encoding="utf-8-sig" if fmt == "csv" else "utf-8") as f:
                if fmt == "csv":
                    writer = csv.DictWriter(f, fieldnames=list(records[0]), delimiter=";")
                    writer.writeheader()
                    writer.writerows(records)
                else:
                    json.dump(records, f, ensure_ascii=False, indent=2)
        except OSError as exc:
            messagebox.showerror(tr("export"), tr("save_fail", error=exc), parent=self.root)

    # ---------- імпорт ----------
    def _import(self) -> None:
        if self._exporting:
            return
        self._exporting = True
        panel = self.panel
        try:
            if panel is not None:
                panel.attributes("-topmost", False)  # не перекривати діалог
            path = filedialog.askopenfilename(
                parent=self.root, title=tr("import_title"),
                filetypes=[("CSV / JSON", "*.csv *.json"),
                           ("CSV", "*.csv"), ("JSON", "*.json")])
        finally:
            self._exporting = False
            if panel is not None and panel is self.panel:
                panel.attributes("-topmost", self.pinned)
        if not path:
            return
        try:
            records = read_import(path)
        except (OSError, ValueError, csv.Error, RecursionError) as exc:
            self._import_dialog(tr("read_fail", error=exc))
            return
        days = len({day for day, _name in records})
        self._import_dialog(
            tr("import_ask", n=len(records), days=days),
            ((tr("replace"), False, lambda: self._apply_import(records, True)),
             (tr("merge"), True, lambda: self._apply_import(records, False))))

    def _import_dialog(self, message: str, buttons=()) -> None:
        box = self._panel(tr("import"))
        p, s = self.pal, self.s
        tk.Label(box, text=message, font=self.f_time, bg=str(p["card"]),
                 fg=str(p["fg"]), justify="left",
                 wraplength=int(260 * s)).pack(anchor="w")
        row = self._row(box)
        buttons = buttons or ((tr("ok"), True, self._close_panel),)
        for text, active, command in reversed(buttons):
            self._pill(row, text, int(100 * s), command, active,
                       height=int(30 * s), soft=True).pack(
                side="right", padx=(int(4 * s), 0))
        self._place_panel()

    def _apply_import(self, records: dict, replace: bool) -> None:
        try:
            changed = self._write_import(records, replace)
        except (OSError, ValueError, TypeError) as exc:
            self._import_dialog(tr("import_fail", error=exc))
            return
        self.file_sig = self.options_stamp = None
        self.view_stamp = self.struct_sig = None
        self._refresh_data()
        days = len({day for day, _name in records})
        self._import_dialog(tr("imported", n=len(records), days=days, changed=changed))

    def _write_import(self, records: dict, replace: bool) -> int:
        try:
            with LOG_PATH.open("r", encoding="utf-8") as f:
                log = json.load(f)  # сирі дані, разом зі схованими програмами
        except FileNotFoundError:
            log = {}
        if not isinstance(log, dict):
            raise ValueError(tr("err_log"))

        # експорт зберігає назви, тому зіставляємо їх назад з .exe
        exes: dict[str, str] = {}
        for source in (*(a for a in log.values() if isinstance(a, dict)),
                       self.app_paths, self.categories, self.aliases, CUSTOM_NAMES):
            for exe in source:
                exes.setdefault(exe.lower(), exe)
        known: dict[str, list[str]] = {}
        for exe in exes.values():
            known.setdefault(self._get_display_name(exe).casefold(), []).append(exe)

        for name in all_tr("notepad"):
            known.setdefault(name.casefold(), known.get(tr("notepad").casefold(), ["notepad.exe"]))

        changed, assigned, new_aliases = merge_records(
            log, records, known, self.user_excluded, replace)

        if changed:
            if LOG_PATH.is_file():
                shutil.copy2(LOG_PATH, LOG_PATH.with_name("time_log.before_import.json"))
            tmp = LOG_PATH.with_name("time_log.import.tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(log, f, ensure_ascii=False, indent=2)
            os.replace(tmp, LOG_PATH)
        if new_aliases:
            self.aliases.update(new_aliases)
            save_aliases(self.aliases)
            self.aliases_sig = file_signature(ALIASES_PATH)
        self._import_categories(assigned, replace)
        return changed

    def _import_categories(self, assigned: dict[str, str], replace: bool) -> None:
        if not assigned:
            return
        custom = read_json_dict(CUSTOM_CATS_PATH)
        removed = set(read_json_dict(REMOVED_CATS_PATH).get("names", []))
        had = {e for e in assigned if self.categories.get(e.lower()) in CATEGORIES}
        for exe, name in assigned.items():
            if exe in had and not replace:
                continue
            if name not in CATEGORIES:
                if name in BUILTIN_CATS:
                    CATEGORIES[name] = BUILTIN_CATS[name]
                    removed.discard(name)
                elif len(name) <= 24 and len(custom) < CUSTOM_LIMIT:
                    color = DOT_PRESETS[len(custom) % len(DOT_PRESETS)]
                    CATEGORIES[name] = custom[name] = color
                else:
                    continue
            self.categories[exe.lower()] = name
        write_json(CUSTOM_CATS_PATH, custom)
        write_json(REMOVED_CATS_PATH, {"names": sorted(removed)})
        write_json(CATEGORIES_PATH, self.categories)

    # ---------- іконки ----------
    def _ui_icon(self, kind: str, color: str) -> ImageTk.PhotoImage:
        size = max(16, round(16 * self.s))
        key = (kind, size, color)
        if key not in self.ui_icons:
            self.ui_icons[key] = ImageTk.PhotoImage(render_icon(kind, size, color))
        return self.ui_icons[key]

    def _load_window_icons(self) -> None:
        color = str(self.pal["accent"])
        small = user32.GetSystemMetrics(49) or 16
        big = user32.GetSystemMetrics(11) or 32
        self._win_icons = [ImageTk.PhotoImage(make_tray_image(n, color)) for n in (big, small)]
        self.root.iconphoto(True, *self._win_icons)
        for old in (getattr(self, "_hicon_small", None), getattr(self, "_hicon_big", None)):
            if old:
                self.root.after(200, user32.DestroyIcon, old)
        self._hicon_small = pil_to_hicon(make_tray_image(small, color), small)
        self._hicon_big = pil_to_hicon(make_tray_image(big, color), big)

    # ---------- меню вибору теми ----------
    def _close_theme_menu(self, animate: bool = True) -> None:
        popup, self.theme_popup = self.theme_popup, None
        if popup is not None:
            self._dismiss(popup, animate)

    def _on_theme_focus_out(self, _event) -> None:
        if self.theme_popup is not None:
            self.theme_closed_at = time.monotonic()
            self._close_theme_menu()

    def _on_global_click(self, event) -> None:
        if (self.filter_popup is not None and event.widget is not self.filter_bar
                and not str(event.widget).startswith(str(self.filter_popup))):
            self._close_filter_menu()
        if self.theme_popup is None or event.widget is self.bottom_bar:
            return
        if not str(event.widget).startswith(str(self.theme_popup)):
            self._close_theme_menu()

    def _toggle_theme_menu(self) -> None:
        if self.theme_popup is not None:
            self._close_theme_menu()
            return
        # клік по кнопці спершу забирає фокус у меню: не відкриваємо його повторно
        if time.monotonic() - self.theme_closed_at < 0.25 or not self.theme_box:
            return

        self._close_popups()
        s, p = self.s, self.pal
        keys = ("glass", "dark", "light")
        row_h = int(32 * s)
        gap = max(2, int(3 * s))
        edge = int(5 * s)
        pw = max(int(150 * s), int(self.theme_box[2] - self.theme_box[0]))
        ph = row_h * len(keys) + gap * (len(keys) - 1) + edge * 2
        card = str(p["card"])

        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-alpha", 0.0)
        popup.attributes("-topmost", True)
        popup.configure(bg=card)
        cv = tk.Canvas(
            popup, width=pw, height=ph, bg=card,
            highlightthickness=0, bd=0, cursor="hand2"
        )
        cv.pack()

        def button(fill: str, outline: str) -> ImageTk.PhotoImage:
            return self._button_image(pw - edge * 2, row_h, fill, outline)

        # елементи створюються один раз, hover лише змінює їх
        rows = []
        for i, key in enumerate(keys):
            y0 = edge + i * (row_h + gap)
            mid = y0 + row_h // 2
            rows.append((
                cv.create_image(edge, y0, anchor="nw"),
                cv.create_image(int(21 * s), mid),
                cv.create_text(
                    int(37 * s), mid, anchor="w",
                    text=tr("theme_" + key), font=self.f_time
                ),
                cv.create_image(pw - int(19 * s), mid),
            ))
        state = {"hov": -1}

        def paint(i: int) -> None:
            key = keys[i]
            back, icon, label, check = rows[i]
            hov, active = state["hov"] == i, key == self.theme_key
            if hov:
                image = button(str(p["accent"]), str(p["accent"]))
            elif active:
                image = button(str(p["card_hover"]), str(p["accent_soft"]))
            else:
                image = button(card, card)
            mark = str(p["on_accent"] if hov else p["accent"] if active else p["muted"])
            cv.itemconfigure(back, image=image)
            cv.itemconfigure(icon, image=self._ui_icon(key, mark))
            cv.itemconfigure(label, fill=str(p["on_accent"] if hov else p["fg"]))
            if active:
                cv.itemconfigure(check, image=self._ui_icon("check", mark))

        def row_at(ev) -> int:
            i, offset = divmod(ev.y - edge, row_h + gap)
            return i if 0 <= i < len(keys) and offset < row_h else -1

        def hover(new: int) -> None:
            old = state["hov"]
            if new == old:
                return
            state["hov"] = new
            for i in (old, new):
                if i >= 0:
                    paint(i)
            cv.configure(cursor="hand2" if new >= 0 else "")

        def on_click(ev) -> None:
            i = row_at(ev)
            if i >= 0:
                self._close_theme_menu()
                self._set_theme(keys[i])

        for i in range(len(keys)):
            paint(i)
        cv.bind("<Motion>", lambda ev: hover(row_at(ev)))
        cv.bind("<Leave>", lambda _e: hover(-1))
        cv.bind("<Button-1>", on_click)
        popup.bind("<FocusOut>", self._on_theme_focus_out)
        popup.bind("<Escape>", lambda _e: self._close_theme_menu())

        x = self.bottom_bar.winfo_rootx() + int(self.theme_box[2]) - pw
        y = self.bottom_bar.winfo_rooty() - ph - int(6 * s)
        popup.geometry(f"{pw}x{ph}+{x}+{y}")
        # системне заокруглення вікна та обводка, як у меню фільтра
        self._round_popup(popup, str(p["accent" if self.theme_key == "light"
                                       else "card_border"]))
        self.theme_popup = popup
        popup.focus_force()
        self._animate_popup_open(popup, x, y, offset_y=int(6 * s))

    def _schedule_poll(self, delay_ms: int) -> None:
        if self._poll_after_id is not None:
            try:
                self.root.after_cancel(self._poll_after_id)
            except Exception:
                pass
            self._poll_after_id = None
        self._last_poll_wall = time.time()
        self._poll_after_id = self.root.after(delay_ms, self._poll)

    def _schedule_tick(self, delay_ms: int) -> None:
        if self._tick_after_id is not None:
            try:
                self.root.after_cancel(self._tick_after_id)
            except Exception:
                pass
            self._tick_after_id = None
        self._last_tick_wall = time.time()
        self._tick_after_id = self.root.after(delay_ms, self._tick)

    def _cancel_win_anim(self) -> None:
        if self._win_anim_id is not None:
            try:
                self.root.after_cancel(self._win_anim_id)
            except Exception:
                pass
            self._win_anim_id = None

    def _animate_popup_open(self, popup: tk.Toplevel, target_x: int, target_y: int,
                            offset_y: int = 8) -> None:
        rest = 0.92 if self.theme_key == "glass" else 1.0
        popup.rest_alpha = rest

        def step(e: float) -> None:
            y = round(target_y + offset_y * (1 - e))
            popup.geometry(f"+{target_x}+{y}")
            popup.attributes("-alpha", rest * e)

        try:
            step(0.0)
        except tk.TclError:
            return
        self._tween(f"popup{popup}", 150, step)

    def _apply_win32_style(self, flush: bool = True) -> None:
        try:
            if flush:
                self.root.update_idletasks()
            hwnd = self.root.winfo_id()
            parent = user32.GetParent(hwnd)
            if parent:
                hwnd = parent
            apply_dwm_theme(hwnd, self.theme_key)
            if self._hicon_small:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, self._hicon_small)
            if self._hicon_big:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, self._hicon_big)
        except Exception:
            pass

    def _resolve_exe_path(self, exe: str) -> str | None:
        p = self.app_paths.get(exe)
        if p and os.path.isfile(p):
            return p
        for k, v in self.app_paths.items():
            if k.lower() == exe.lower() and os.path.isfile(v):
                return v
        # step2: один обхід процесів на 5 с замість обходу для кожного exe
        now = time.monotonic()
        taken, running = getattr(self, "_proc_snapshot", (float("-inf"), {}))
        if now - taken > 5.0:
            running = {}
            for proc in psutil.process_iter(["name", "exe"]):
                try:
                    if proc.info["name"] and proc.info["exe"]:
                        running.setdefault(proc.info["name"].lower(), proc.info["exe"])
                except (psutil.Error, OSError):
                    continue
            self._proc_snapshot = (now, running)
        found = running.get(exe.lower())
        if found:
            self.app_paths[exe] = found
        return found

    def _get_display_name(self, exe: str) -> str:
        lname = exe.lower()
        if lname in self.aliases:
            return self.aliases[lname]
        if lname == "notepad.exe":
            return tr("notepad")
        if lname in CUSTOM_NAMES:
            return CUSTOM_NAMES[lname]
        if exe in self.name_cache:
            return self.name_cache[exe]

        exe_path = self._resolve_exe_path(exe)
        desc = read_exe_description(exe_path) if exe_path else None
        result = desc if desc else fallback_name(exe)
        self.name_cache[exe] = result
        return result

    def _get_icon(self, exe: str) -> ImageTk.PhotoImage:
        if exe in self.icon_cache:
            return self.icon_cache[exe]

        icon_size = max(20, int(24 * self.s))
        pil_img = (load_custom_icon(exe, icon_size)
                   if icon_filename(exe) in self.custom_icons else None)
        if pil_img is None:
            exe_path = self._resolve_exe_path(exe)
            pil_img = extract_exe_icon(exe_path, icon_size) if exe_path else None
        if pil_img is None:
            pil_img = make_fallback_icon(icon_size)

        tk_img = ImageTk.PhotoImage(pil_img)
        self.icon_cache[exe] = tk_img
        return tk_img

    # ---------- власні значки ----------
    def _related_exes(self, exes: set[str]) -> set[str]:
        """Усі .exe з такою самою назвою за всю історію (об'єднані програми)."""
        names = {self._get_display_name(e) for e in exes}
        found = set(exes)
        for apps in self.data.values():
            found.update(e for e in apps if self._get_display_name(e) in names)
        return found

    def _has_custom_icon(self, exes: set[str]) -> bool:
        return any(icon_filename(e) in self.custom_icons for e in exes)

    def _change_icon(self, exes: set[str]) -> None:
        if self._exporting:  # інший файловий діалог уже відкритий
            return
        self._exporting = True
        try:
            path = filedialog.askopenfilename(
                parent=self.root, title=tr("icon_title"),
                filetypes=[(tr("icon_files"), ICON_PATTERNS)])
        finally:
            self._exporting = False
        if not path:
            return
        try:
            img = make_square_icon(path)
            CUSTOM_ICON_DIR.mkdir(parents=True, exist_ok=True)
            for name in {icon_filename(e) for e in exes}:
                tmp = CUSTOM_ICON_DIR / (name + ".tmp")
                img.save(tmp, format="PNG")
                os.replace(tmp, CUSTOM_ICON_DIR / name)
                self.custom_icons.add(name)
        except Exception as exc:
            applog.log.exception("Saving a custom icon failed")
            messagebox.showerror(tr("icon_title"), tr("icon_fail", error=exc), parent=self.root)
        self._refresh_icons(exes)

    def _reset_icon(self, exes: set[str]) -> None:
        try:
            for name in {icon_filename(e) for e in exes}:
                (CUSTOM_ICON_DIR / name).unlink(missing_ok=True)
                self.custom_icons.discard(name)
        except OSError as exc:
            applog.log.exception("Removing a custom icon failed")
            messagebox.showerror(tr("icon_title"), tr("icon_fail", error=exc), parent=self.root)
        self._refresh_icons(exes)

    def _refresh_icons(self, exes: set[str]) -> None:
        names = {e.lower() for e in exes}
        for exe in [e for e in self.icon_cache if e.lower() in names]:
            del self.icon_cache[exe]
        self.struct_sig = None  # одна перебудова списку
        self._render()

    # ---------- трей ----------
    def _start_tray(self) -> None:
        try:
            theme_menu = pystray.Menu(
                pystray.MenuItem(lambda _it, k="theme_dark": tr(k),
                    lambda _i, _it: self.commands.put("theme:dark"),
                    checked=lambda _it: self.theme_key == "dark",
                    radio=True,
                ),
                pystray.MenuItem(lambda _it, k="theme_light": tr(k),
                    lambda _i, _it: self.commands.put("theme:light"),
                    checked=lambda _it: self.theme_key == "light",
                    radio=True,
                ),
                pystray.MenuItem(lambda _it, k="theme_glass_full": tr(k),
                    lambda _i, _it: self.commands.put("theme:glass"),
                    checked=lambda _it: self.theme_key == "glass",
                    radio=True,
                ),
            )
            menu = pystray.Menu(
                pystray.MenuItem(lambda _it, k="open_stats": tr(k), self._tray_open, default=True),
                pystray.MenuItem(lambda _it, k="theme_menu": tr(k), theme_menu),
                pystray.MenuItem(lambda _it, k="hidden_apps": tr(k), self._tray_excluded),
                pystray.MenuItem(lambda _it, k="settings_export": tr(k),
                                 lambda _i, _it: self.commands.put("settings")),
                pystray.MenuItem(lambda _it, k="exit": tr(k), self._tray_quit),
            )
            self.tray = pystray.Icon("screen_time", make_tray_image(), tr("app_title"), menu)
            self._tray_started = time.monotonic()
            self.tray.run_detached()
            self._tray_ok = True
        except Exception:
            applog.log.exception("Tray start failed")
            self.tray = None
            self._tray_ok = False
            if self._watch_after_id is None:  # перший запуск
                self.show_window()

    def _tray_open(self, _icon=None, _item=None) -> None:
        self.commands.put("show")

    def _tray_excluded(self, _icon=None, _item=None) -> None:
        self.commands.put("excluded")

    def _tray_quit(self, _icon=None, _item=None) -> None:
        self.commands.put("quit")

    def _poll(self) -> None:
        try:
            if _show_event and _k32.WaitForSingleObject(_show_event, 0) == 0:
                self.show_window()
            while not self._quitting:
                try:
                    cmd = self.commands.get_nowait()
                except queue.Empty:
                    break
                if cmd == "show":
                    self.show_window()
                elif cmd == "excluded":
                    self.show_window()
                    self.root.after(60, self._open_excluded_popup)
                elif cmd == "settings":
                    self.show_window()
                    self.root.after(120, self._open_settings)
                elif cmd.startswith("theme:"):
                    self._set_theme(cmd.split(":", 1)[1])
                elif cmd == "quit":
                    self.quit_app()
        finally:
            if not self._quitting:
                self._schedule_poll(POLL_MS)

    def show_window(self) -> None:
        self._finish_theme_fade()
        self._cancel_win_anim()
        self._schedule_poll(POLL_MS)
        self._schedule_tick(REFRESH_MS)
        try:
            self.root.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.root.deiconify()
        self._apply_win32_style()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(200, lambda: self.root.attributes("-topmost", self.pinned))
        self.root.focus_force()
        self.root.update_idletasks()
        self.options_stamp = None
        self.file_sig = None
        self._bar_period = None
        self.struct_sig = None
        self._refresh_data()

        target_a = self._target_alpha()
        steps = 7
        state = {"step": 0}

        def fade_in() -> None:
            self._win_anim_id = None
            if not self.root.winfo_exists():
                return
            state["step"] += 1
            alpha = min(target_a, target_a * ((state["step"] / steps) ** 0.7))
            try:
                self.root.attributes("-alpha", alpha)
            except tk.TclError:
                return
            if state["step"] < steps:
                self._win_anim_id = self.root.after(14, fade_in)

        self._win_anim_id = self.root.after(10, fade_in)

    def hide_window(self) -> None:
        self._finish_theme_fade()
        self._stop_bars()
        self._close_popups()
        self._cancel_win_anim()
        try:
            cur_alpha = float(self.root.attributes("-alpha"))
        except Exception:
            cur_alpha = self._target_alpha()

        if cur_alpha <= 0.05 or self.root.state() == "withdrawn":
            self.root.withdraw()
            return

        steps = 5
        state = {"step": 0}

        def fade_out() -> None:
            self._win_anim_id = None
            if not self.root.winfo_exists():
                return
            state["step"] += 1
            alpha = max(0.0, cur_alpha * (1.0 - state["step"] / steps))
            try:
                self.root.attributes("-alpha", alpha)
            except tk.TclError:
                self.root.withdraw()
                return
            if state["step"] < steps:
                self._win_anim_id = self.root.after(12, fade_out)
            else:
                self.root.withdraw()
                self._apply_window_alpha()

        self._win_anim_id = self.root.after(10, fade_out)

    def on_close(self) -> None:
        if self.tray is not None and self._tray_ok:
            self.hide_window()
        else:
            self.root.iconify()  # без значка вікно лишається доступним

    def quit_app(self) -> None:
        applog.log.info("Exit requested")
        self._quitting = True
        self._stop_bars(snap=False)
        self._close_popups()
        self._cancel_win_anim()
        for key in list(self._tweens):
            self._stop_tween(key)
        for aid in (self._poll_after_id, self._tick_after_id, self.scroll_anim_id,
                    self._break_after_id, self._watch_after_id):
            if aid is not None:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:
                pass
            self.tray = None
        try:
            self.root.withdraw()  # disappear at once, then wait for the tracker
            self.root.update_idletasks()
            stop_tracker()
        except Exception:
            applog.log.exception("Stopping the tracker failed")
        if self._hicon_small:
            user32.DestroyIcon(self._hicon_small)
            self._hicon_small = None
        if self._hicon_big:
            user32.DestroyIcon(self._hicon_big)
            self._hicon_big = None
        self.root.destroy()

    # ---------- стабільність ----------
    def _tk_error(self, exc, value, tb) -> None:
        applog.log.error("Tk callback failed", exc_info=(exc, value, tb))

    def _icon_present(self) -> bool:
        data = tray_win32.NOTIFYICONDATAW(
            cbSize=ctypes.sizeof(tray_win32.NOTIFYICONDATAW),
            hWnd=self.tray._hwnd, hID=id(self.tray), uFlags=0)
        return bool(tray_win32.Shell_NotifyIcon(tray_win32.NIM_MODIFY, data))

    def _check_tray(self) -> None:
        """pystray ignores Shell_NotifyIcon failures, so verify the icon ourselves."""
        thread = getattr(self.tray, "_thread", None)
        if self.tray is not None and thread is None and time.monotonic() - self._tray_started < 15:
            return  # ще запускається
        if thread is None or not thread.is_alive():
            applog.log.error("Tray thread is not running, restarting it")
            old, self.tray = self.tray, None
            self._tray_ok = False
            if old is not None:
                try:
                    old.stop()
                except Exception:
                    applog.log.exception("Stopping the old tray icon failed")
            self._start_tray()
            return
        if not self.tray.visible:
            self.tray.visible = True
        self._tray_ok = self._icon_present()
        if not self._tray_ok:
            applog.log.warning("Tray icon is missing, adding it again")
            self.tray._show()
            self._tray_ok = self._icon_present()

    def _watchdog(self) -> None:
        if self._quitting:
            return
        try:
            gc.collect()  # лише в потоці Tk
            for job in (self._check_tray, ensure_tracker):
                try:
                    job()
                except Exception:
                    applog.log.exception("Watchdog job failed")
        finally:
            self._watch_after_id = self.root.after(5000, self._watchdog)

    # ---------- побудова інтерфейсу ----------
    def _build_ui(self) -> None:
        s = self.s
        pad = int(14 * s)
        bg = str(self.pal["bg"])

        self.mode_bar = tk.Canvas(self.root, bg=bg, highlightthickness=0, bd=0,
                                  height=int(30 * s))
        self.mode_bar.pack(fill="x", padx=pad, pady=(pad, int(6 * s)))
        self.mode_bar.bind("<Configure>", lambda _e: self._draw_mode_bar())
        self.mode_bar.bind("<Button-1>", self._on_mode_click)
        self.mode_bar.bind("<Motion>", self._on_mode_motion)
        self.mode_bar.bind("<Leave>", lambda _e: self._set_mode_hover(None))

        self.switcher = tk.Canvas(self.root, bg=bg, highlightthickness=0, bd=0,
                                  height=int(32 * s))
        self.switcher.pack(fill="x", padx=pad, pady=(0, int(4 * s)))
        self.switcher.bind("<Configure>", lambda _e: self._draw_switcher())
        self.switcher.bind("<Button-1>", self._on_switcher_click)
        self.switcher.bind("<Motion>", self._on_switcher_motion)
        self.switcher.bind("<Leave>", self._on_switcher_leave)

        self.total_canvas = tk.Canvas(self.root, bg=bg, highlightthickness=0, bd=0,
                                      height=int(44 * s))
        self.total_canvas.pack(fill="x", padx=pad + int(2 * s), pady=(int(2 * s), 0))
        self._total_text_str = "00:00:00"
        self._total_text_id = self.total_canvas.create_text(
            0, int(22 * s), anchor="w", text=self._total_text_str,
            font=self.f_total, fill=str(self.pal["fg"])
        )

        self.total_canvas.bind("<Configure>", lambda _e: self._draw_header())

        self.sub_canvas = tk.Canvas(self.root, bg=bg, highlightthickness=0, bd=0,
                                    height=int(20 * s))
        self._sub_text_str = ""
        self._sub_text_id = self.sub_canvas.create_text(
            0, int(9 * s), anchor="w", text="",
            font=self.f_sub, fill=str(self.pal["muted"])
        )

        self.chart_wrap = tk.Frame(self.root, bg=bg)
        self.chart_canvas = tk.Canvas(self.chart_wrap, bg=bg, highlightthickness=0, bd=0,
                                      height=int(136 * s))
        self.chart_canvas.pack(fill="x")
        self.chart_canvas.bind("<Configure>", lambda _e: self._draw_chart(force=True))
        self.chart_canvas.bind("<Motion>", self._on_chart_motion)
        self.chart_canvas.bind("<Leave>", self._on_chart_leave)
        self.chart_canvas.bind("<Button-1>", self._on_chart_click)

        self.bottom_bar = tk.Canvas(self.root, bg=bg, highlightthickness=0, bd=0,
                                    height=int(26 * s))
        self.bottom_bar.pack(side="bottom", fill="x", padx=pad, pady=(0, pad))
        self.bottom_bar.bind("<Configure>", lambda _e: self._draw_bottom_bar(force=True))
        self.bottom_bar.bind("<Motion>", self._on_bottom_motion)
        self.bottom_bar.bind("<Leave>", self._on_bottom_leave)
        self.bottom_bar.bind("<Button-1>", self._on_bottom_click)

        self.body = tk.Frame(self.root, bg=bg)
        self.body.pack(fill="both", expand=True, padx=pad, pady=(0, int(6 * s)))

        self.filter_bar = self.total_canvas  # фільтр і сортування поруч із годинником
        self.filter_bar.bind("<Configure>", lambda _e: self._draw_filter_bar(force=True), add="+")
        self.filter_bar.bind("<Motion>", lambda e: self._set_filter_hover(self._filter_hit(e.x)))
        self.filter_bar.bind("<Leave>", lambda _e: self._set_filter_hover(None))
        self.filter_bar.bind("<Button-1>", self._on_filter_click)

        self.canvas = tk.Canvas(self.body, bg=bg, highlightthickness=0, bd=0,
                                yscrollincrement=1)
        self.canvas.pack(fill="both", expand=True)
        self._bar_cmd = self.root.register(self._bar_step)
        self.canvas.bind("<Configure>", lambda _e: self._render())
        self.canvas.bind("<Button-3>", self._on_card_right_click)
        self.root.bind_all("<MouseWheel>", self._on_wheel)
        self.root.bind_all("<Button-1>", self._on_global_click, add="+")

    def _set_total_text(self, text: str) -> None:
        if self._total_text_str != text:
            self._total_text_str = text
            self.total_canvas.itemconfigure(self._total_text_id, text=text)

    def _set_sub_text(self, text: str) -> None:
        if self._sub_text_str != text:
            self._sub_text_str = text
            self.sub_canvas.itemconfigure(self._sub_text_id, text=text)

    def _close_popups(self) -> None:
        # перехід між меню: старе зникає миттєво
        for key, popup in list(self._fading.items()):
            self._stop_tween(key)
            popup.destroy()
        self._fading.clear()
        self._close_panel(animate=False)
        self._close_ctx_menu()
        self._close_action_popup()
        self._close_calendar(animate=False)
        self._close_excluded_popup(animate=False)
        self._close_theme_menu(animate=False)
        self._close_filter_menu(animate=False)

    # ---------- плавний скрол ----------
    def _reset_scroll(self) -> None:
        if self.scroll_anim_id is not None:
            try:
                self.root.after_cancel(self.scroll_anim_id)
            except Exception:
                pass
            self.scroll_anim_id = None
        self.scroll_current = 0.0
        self.scroll_target = 0.0
        self.canvas.yview_moveto(0)

    def _on_wheel(self, event) -> None:
        if self.excl_popup is not None or self.cal_popup is not None or self.action_popup is not None:
            return
        if self.scroll_max <= 0:
            return

        self._close_theme_menu()
        self._close_filter_menu()
        self._close_ctx_menu()
        steps = -event.delta / 120.0
        impulse = steps * (68.0 * self.s)
        self.scroll_target = max(0.0, min(self.scroll_max, self.scroll_target + impulse))

        if self.scroll_anim_id is None:
            self._animate_scroll()

    def _animate_scroll(self) -> None:
        diff = self.scroll_target - self.scroll_current
        if abs(diff) < 0.35:
            self.scroll_current = self.scroll_target
            self.scroll_anim_id = None
        else:
            self.scroll_current += diff * 0.26
            self.scroll_anim_id = self.root.after(16, self._animate_scroll)

        total_h = self.scroll_max + max(1, self.canvas.winfo_height())
        if total_h > 0:
            self.canvas.yview_moveto(self.scroll_current / total_h)

    # ---------- нижня панель: сховані програми + тема ----------
    def _draw_eye_glyph(self, c: tk.Canvas, cx: float, cy: float, color: str) -> None:
        c.create_image(round(cx), round(cy), image=self._ui_icon("eye_off", color))

    def _draw_theme_glyph(self, c: tk.Canvas, cx: float, cy: float, color: str) -> None:
        c.create_image(round(cx), round(cy), image=self._ui_icon(self.theme_key, color))

    def _smooth_box(self, c: tk.Canvas, box: tuple, key: str) -> None:
        p = self.pal
        t = round(self.hov[key] * 6) / 6  # обмежує кеш картинок
        x0, y0, x1, y1 = (round(v) for v in box)
        c.create_image(x0, y0, anchor="nw", image=self._button_image(
            x1 - x0 + 1, y1 - y0 + 1,
            self._lerp(p["card"], p["card_hover"], t),
            self._lerp(p["card_border"], p["accent_soft"], t)))

    def _draw_bottom_bar(self, force: bool = False) -> None:
        c = self.bottom_bar
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 1:
            return

        count = len(self.user_excluded)
        sig = (w, h, count, self.theme_key, self.bottom_hover, tuple(self.hov.values()))
        if not force and sig == self.last_bottom_bar_sig:
            return
        self.last_bottom_bar_sig = sig

        s = self.s
        p = self.pal
        c.delete("all")
        self.excl_box = None
        self.theme_box = None

        gap = int(6 * s)
        radius = int(7 * s)
        theme_label = tr("theme_btn", name=tr("theme_" + self.theme_key))
        theme_w = self.f_pct.measure(theme_label) + int(34 * s)

        if count > 0:
            excl_w = max(int(120 * s), w - theme_w - gap)
            self.excl_box = (0, 0, excl_w - 1, h - 1)
            self.theme_box = (excl_w + gap, 0, w - 1, h - 1)

            hov_e = (self.bottom_hover == "excl")
            self._smooth_box(c, self.excl_box, "excl")
            elabel = tr("hidden_btn", n=count)
            etw = self.f_pct.measure(elabel)
            eiw = int(15 * s)
            egap = int(5 * s)
            esx = (excl_w - (eiw + egap + etw)) / 2
            self._draw_eye_glyph(c, esx + eiw / 2, h / 2, str(p["accent"] if hov_e else p["muted"]))
            c.create_text(
                esx + eiw + egap, h / 2, anchor="w",
                text=elabel, font=self.f_pct,
                fill=self._lerp(p["muted"], p["fg"], self.hov["excl"]),
            )
        else:
            self.theme_box = (0, 0, w - 1, h - 1)

        tx0, ty0, tx1, ty1 = self.theme_box
        tw_box = tx1 - tx0
        hov_t = (self.bottom_hover == "theme")
        self._smooth_box(c, self.theme_box, "theme")
        ttw = self.f_pct.measure(theme_label)
        tiw = int(15 * s)
        tgap = int(5 * s)
        tsx = tx0 + (tw_box - (tiw + tgap + ttw)) / 2
        self._draw_theme_glyph(c, tsx + tiw / 2, h / 2, str(p["accent"] if hov_t else p["muted"]))
        c.create_text(
            tsx + tiw + tgap, h / 2, anchor="w",
            text=theme_label, font=self.f_pct,
            fill=self._lerp(p["muted"], p["fg"], self.hov["theme"]),
        )

    def _on_bottom_motion(self, event) -> None:
        found = None
        if self.excl_box and self.excl_box[0] <= event.x <= self.excl_box[2]:
            found = "excl"
        elif self.theme_box and self.theme_box[0] <= event.x <= self.theme_box[2]:
            found = "theme"
        if found != self.bottom_hover:
            self.bottom_hover = found
            self.bottom_bar.configure(cursor="hand2" if found else "")
            self._hover_bottom()

    def _on_bottom_leave(self, _event) -> None:
        if self.bottom_hover is not None:
            self.bottom_hover = None
            self.bottom_bar.configure(cursor="")
            self._hover_bottom()

    def _on_bottom_click(self, event) -> None:
        if self.excl_box and self.excl_box[0] <= event.x <= self.excl_box[2]:
            self._open_excluded_popup()
        elif self.theme_box and self.theme_box[0] <= event.x <= self.theme_box[2]:
            self._toggle_theme_menu()

    # ---------- керування схованими програмами ----------
    def _close_excluded_popup(self, animate: bool = True) -> None:
        popup, self.excl_popup = self.excl_popup, None
        if popup is not None:
            self._dismiss(popup, animate)

    def _restore_excluded_app(self, exe: str) -> None:
        self.user_excluded.discard(exe.lower())
        save_user_excluded(self.user_excluded)
        self.excl_sig = file_signature(EXCLUDED_PATH)
        self.file_sig = None
        self.struct_sig = None
        self._refresh_data()

    def _button_image(self, w: int, h: int, fill: str, outline: str) -> ImageTk.PhotoImage:
        key = (w, h, fill, outline)
        if key not in self.button_images:
            k = 4
            img = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
            ImageDraw.Draw(img).rounded_rectangle(
                (0, 0, w * k - 1, h * k - 1), radius=int(7 * self.s) * k,
                fill=fill, outline=outline, width=max(1, round(self.s)) * k,
            )
            self.button_images[key] = ImageTk.PhotoImage(
                img.resize((w, h), Image.Resampling.LANCZOS))
        return self.button_images[key]

    def _restore_all_excluded(self) -> None:
        self.user_excluded.clear()
        save_user_excluded(self.user_excluded)
        self.excl_sig = file_signature(EXCLUDED_PATH)
        self.file_sig = None
        self.struct_sig = None
        self._close_excluded_popup()
        self._refresh_data()

    # [patch:popup-border-8]
    def _clear_light_border(self, popup: tk.Toplevel) -> None:
        """Light theme: turn off the system border."""
        # [patch:popup-border-10]
        if self.theme_key != "light":
            return

        def apply() -> None:
            try:
                hwnd = user32.GetParent(popup.winfo_id())
                none = wintypes.DWORD(0xFFFFFFFE)  # DWMWA_COLOR_NONE
                dwmapi.DwmSetWindowAttribute(
                    hwnd, 34, ctypes.byref(none), ctypes.sizeof(none))
            except (OSError, tk.TclError):
                pass  # Windows 11 only

        popup.after(10, apply)

    def _open_excluded_popup(self) -> None:
        if self.excl_popup is not None:
            self._close_excluded_popup()
            return

        self._close_popups()
        s, p = self.s, self.pal
        light = self.theme_key == "light"
        count = len(self.user_excluded)
        searchable = count > 6

        pw, row_h, hdr_h = int(350 * s), int(42 * s), int(38 * s)
        pad, r = int(12 * s), int(10 * s)
        search_h = int(40 * s) if searchable else 0
        body_h = max(1, min(count, 6)) * row_h if count else int(52 * s)
        ph = hdr_h + search_h + body_h + pad
        clip_top = hdr_h + search_h + int(2 * s)
        clip_bot = ph - int(6 * s)
        border = "#94a3b8" if light else str(p["card_border"])
        border_w = max(2, round(1.5 * s)) if light else 1
        header_bg = "#f1f5f9" if light else str(p["card"])
        # [patch:popup-dwm-round]
        chroma = str(p["card"]) if light else "#020304"
        flat = {"outline": ""} if light else {}

        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=chroma)
        if not light:
            try:
                popup.attributes("-transparentcolor", chroma)
            except tk.TclError:
                pass
        cv = tk.Canvas(popup, width=pw, height=ph, bg=chroma, highlightthickness=0, bd=0)
        cv.pack()

        state = {"cur": 0.0, "tgt": 0.0, "max": 0.0, "anim": None, "hov": None, "t": {}}
        boxes: list[tuple[float, float, float, float, str]] = []
        close_box = (pw - int(6 * s) - int(24 * s), int(6 * s),
                     pw - int(6 * s), int(6 * s) + int(24 * s))
        all_w = self.f_pct.measure(tr("restore_all")) + int(16 * s)
        all_box = (close_box[0] - int(6 * s) - all_w, close_box[1],
                   close_box[0] - int(6 * s), close_box[3])
        query = tk.StringVar(master=popup)

        def matches() -> list[str]:
            q = query.get().strip().lower()
            return [e for e in sorted(self.user_excluded)
                    if q in e.lower() or q in self._get_display_name(e).lower()]

        def render() -> None:
            cv.delete("all")
            boxes.clear()
            items = matches()
            state["max"] = max(0.0, float(len(items) * row_h - (clip_bot - clip_top)))
            state["tgt"] = max(0.0, min(state["max"], state["tgt"]))
            state["cur"] = max(0.0, min(state["max"], state["cur"]))

            if not light:
                draw_rounded_poly(cv, 0, 0, pw - 1, ph - 1, r, fill=str(p["card"]), width=0)
            if not items:
                msg = tr("not_found") if self.user_excluded else tr("list_empty")
                cv.create_text(pw / 2, clip_top + int(24 * s), text=msg,
                               font=self.f_time, fill=str(p["muted"]))

            btn_w, btn_h = int(84 * s), int(24 * s)
            for i, exe in enumerate(items):
                y0 = clip_top + int(2 * s) + i * row_h - state["cur"]
                y1 = y0 + row_h - int(4 * s)
                if y1 < clip_top or y0 > clip_bot:
                    continue
                mid = (y0 + y1) / 2
                name = self._get_display_name(exe)
                fit = self._fit(name, pw - pad * 2 - btn_w - int(10 * s))
                if name.lower() != exe.lower():
                    cv.create_text(pad, mid - int(7 * s), anchor="w", text=fit,
                                   font=self.f_name, fill=str(p["fg"]))
                    cv.create_text(pad, mid + int(8 * s), anchor="w", text=exe,
                                   font=self.f_pct, fill=str(p["muted"]))
                else:
                    cv.create_text(pad, mid, anchor="w", text=fit,
                                   font=self.f_name, fill=str(p["fg"]))

                box = (pw - pad - btn_w, mid - btn_h / 2, pw - pad, mid + btn_h / 2)
                boxes.append((*box, exe))
                t = round(state["t"].get(exe, 0.0) * 6) / 6
                hov = t > 0.5
                base, edge = (("#f8fafc", "#cbd5e1") if light
                              else (p["track"], p["card_border"]))
                fill = self._lerp(base, p["accent"], t)
                line = self._lerp(edge, "#5b47c9" if light else p["accent"], t)
                cv.create_image(round(box[0]), round(box[1]), anchor="nw",
                                image=self._button_image(btn_w, btn_h, fill, line))
                cv.create_text((box[0] + box[2]) / 2, mid, text=tr("restore"), font=self.f_pct,
                               fill=str(p["on_accent"] if hov else p["fg"]))

            # маски ховають прокручені рядки під шапкою та біля нижнього краю
            cv.create_rectangle(2, hdr_h, pw - 3, clip_top, fill=str(p["card"]), width=0, **flat)
            cv.create_rectangle(r, clip_bot, pw - r, ph - 2, fill=str(p["card"]), width=0, **flat)
            if light:
                cv.create_rectangle(0, 0, pw, hdr_h, fill=header_bg, width=0, **flat)
            else:
                draw_rounded_poly(cv, 0, 0, pw - 1, hdr_h + r, r, fill=header_bg, width=0)
            cv.create_rectangle(0, hdr_h, pw - 1, hdr_h + r + 1, fill=str(p["card"]), width=0, **flat)
            cv.create_line(0, hdr_h, pw, hdr_h, fill=str(p["card_border"]))

            cv.create_text(pad, hdr_h / 2, anchor="w", font=self.f_nav, fill=str(p["fg"]),
                           text=tr("hidden_title", n=len(self.user_excluded)))
            if self.user_excluded:
                hov = state["hov"] == "__all__"
                t = round(state["t"].get("__all__", 0.0) * 6) / 6
                base, edge = (("#f8fafc", "#cbd5e1") if light
                              else (p["track"], p["card_border"]))
                cv.create_image(all_box[0], all_box[1], anchor="nw", image=self._button_image(
                    all_box[2] - all_box[0], all_box[3] - all_box[1],
                    self._lerp(base, p["accent"], t),
                    self._lerp(edge, "#5b47c9" if light else p["accent"], t)))
                cv.create_text((all_box[0] + all_box[2]) / 2, (all_box[1] + all_box[3]) / 2,
                               text=tr("restore_all"), font=self.f_pct,
                               fill=str(p["on_accent"] if t > 0.5 else p["fg"]))
            cv.create_image(close_box[0], close_box[1], anchor="nw",
                            image=self._close_image(int(24 * s),
                                                    state["t"].get("__close__", 0.0)))

            if not light:
                inset = border_w // 2
                draw_rounded_poly(cv, inset, inset, pw - 1 - inset, ph - 1 - inset, r,
                                  fill="", outline=border, width=border_w)

        def hit(ev) -> str | None:
            for key, (x0, y0, x1, y1) in (("__close__", close_box), ("__all__", all_box)):
                if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                    return key if key == "__close__" or self.user_excluded else None
            if clip_top <= ev.y <= clip_bot:
                for x0, y0, x1, y1, exe in boxes:
                    if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                        return exe
            return None

        def hover(value: str | None) -> None:
            if value != state["hov"]:
                state["hov"] = value
                cv.configure(cursor="hand2" if value else "")
                start = dict(state["t"])
                if value:
                    start.setdefault(value, 0.0)

                def step(e: float) -> None:
                    if not cv.winfo_exists():
                        return
                    for k, a in start.items():
                        state["t"][k] = a + (float(k == state["hov"]) - a) * e
                    render()

                render()
                self._tween("restore", 130, step)

        def on_click(ev) -> None:
            target = hit(ev)
            if target == "__close__":
                self._close_excluded_popup()
            elif target == "__all__":
                self._restore_all_excluded()
            elif target:
                self._restore_excluded_app(target)
                if not self.user_excluded:
                    self._close_excluded_popup()
                else:
                    state["hov"] = None
                    render()

        def animate() -> None:
            state["anim"] = None
            if not popup.winfo_exists():
                return
            diff = state["tgt"] - state["cur"]
            if abs(diff) < 0.35:
                state["cur"] = state["tgt"]
            else:
                state["cur"] += diff * 0.26
                state["anim"] = popup.after(16, animate)
            render()

        def on_wheel(ev) -> None:
            if state["max"] <= 0:
                return
            state["tgt"] = max(0.0, min(state["max"], state["tgt"] - ev.delta / 120.0 * 54 * s))
            if state["anim"] is None:
                state["anim"] = popup.after(16, animate)

        entry = None
        if searchable:
            field, entry = self._field(popup, query, pw - pad * 2)
            field.place(x=pad, y=hdr_h + int(5 * s))
            field.bind("<MouseWheel>", on_wheel)
            hint = tk.Label(entry, text=tr("search_hint"), font=self.f_pct,
                            bg=entry.cget("bg"), fg=str(p["muted"]), bd=0,
                            padx=0, pady=0, cursor="xterm")
            # [patch:hint-shift-5]
            hint_at = {"x": (int(str(entry.cget("bd")))
                             + int(str(entry.cget("highlightthickness"))) + 3),
                       "rely": 0.5, "anchor": "w", "bordermode": "outside"}
            hint.place(**hint_at)
            hint.bind("<Button-1>", lambda _e: entry.focus_force())
            entry.after(60, lambda: entry.winfo_exists() and entry.focus_force())

            def on_query(*_args) -> None:
                if query.get():
                    hint.place_forget()
                else:
                    hint.place(**hint_at)
                state["cur"] = state["tgt"] = 0.0
                render()

            query.trace_add("write", on_query)
            entry.bind("<MouseWheel>", on_wheel)

        def close_if_unfocused() -> None:
            if self.excl_popup is not popup:
                return
            focused = popup.focus_get()
            if focused is None or focused.winfo_toplevel() is not popup:
                self._close_excluded_popup()

        def on_escape(_ev) -> None:
            if query.get():
                query.set("")
            else:
                self._close_excluded_popup()

        render()
        cv.bind("<Motion>", lambda ev: hover(hit(ev)))
        cv.bind("<Leave>", lambda _e: hover(None))
        cv.bind("<Button-1>", on_click)
        cv.bind("<MouseWheel>", on_wheel)
        popup.bind("<FocusOut>", lambda _e: self.root.after(20, close_if_unfocused))
        popup.bind("<Escape>", on_escape)

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if self.bottom_bar.winfo_ismapped():
            sx = self.bottom_bar.winfo_rootx() + (self.bottom_bar.winfo_width() - pw) // 2
            sy = self.bottom_bar.winfo_rooty() - ph - int(6 * s)
        else:
            sx = self.root.winfo_rootx() + (self.root.winfo_width() - pw) // 2
            sy = self.root.winfo_rooty() + (self.root.winfo_height() - ph) // 2
        sx = max(int(8 * s), min(sx, sw - pw - int(8 * s)))
        sy = max(int(8 * s), min(sy, sh - ph - int(8 * s)))

        popup.geometry(f"{pw}x{ph}+{sx}+{sy}")
        if light:  # smooth corners + 1 px gray border
            self._round_popup(popup, border)
        self.excl_popup = popup
        popup.focus_force()
        if entry is not None:
            entry.focus_set()
        self._animate_popup_open(popup, sx, sy, offset_y=int(8 * s))

    # ---------- перейменування та об'єднання (aliases.json) ----------
    def _close_action_popup(self) -> None:
        if self.action_popup is not None:
            try:
                self.action_popup.destroy()
            except Exception:
                pass
            self.action_popup = None

    def _apply_alias(self, exes: set[str], new_name: str) -> None:
        clean = new_name.strip()
        if not clean:
            return
        for exe in exes:
            self.aliases[exe.lower()] = clean
        save_aliases(self.aliases)
        self.aliases_sig = file_signature(ALIASES_PATH)
        self.struct_sig = None
        self._update_data_view()

    def _reset_alias(self, exes: set[str]) -> None:
        changed = False
        for exe in exes:
            if exe.lower() in self.aliases:
                del self.aliases[exe.lower()]
                changed = True
        if changed:
            save_aliases(self.aliases)
            self.aliases_sig = file_signature(ALIASES_PATH)
            self.struct_sig = None
            self._update_data_view()

    def _open_rename_dialog(self, current_name: str, exes: set[str]) -> None:
        self._close_popups()
        s, p = self.s, self.pal
        pw, ph = int(280 * s), int(126 * s)
        pad = int(14 * s)
        chroma = "#fefdfc" if self.theme_key == "light" else "#020304"

        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=chroma)
        self._clear_light_border(popup)
        try:
            popup.attributes("-transparentcolor", chroma)
        except tk.TclError:
            pass

        cv = tk.Canvas(popup, width=pw, height=ph, bg=chroma,
                       highlightthickness=0, bd=0)
        cv.pack()
        draw_rounded_poly(cv, 0, 0, pw - 1, ph - 1, int(10 * s),
                          fill=str(p["card"]), outline=str(p["card_border"]), width=1)
        cv.create_text(pad, int(22 * s), anchor="w", text=tr("rename_title"),
                       font=self.f_nav, fill=str(p["fg"]))

        entry_var = tk.StringVar(master=popup, value=current_name)
        field, entry = self._field(cv, entry_var, pw - pad * 2)
        cv.create_window(pad, int(42 * s), anchor="nw", window=field)
        entry.selection_range(0, "end")

        def on_save(_ev=None) -> None:
            val = entry_var.get().strip()
            self._close_action_popup()
            if val:
                self._apply_alias(exes, val)

        def on_cancel(_ev=None) -> None:
            self._close_action_popup()

        save_w = self.f_pct.measure(tr("save")) + int(28 * s)
        cancel_w = self.f_pct.measure(tr("cancel")) + int(24 * s)
        btn_y = int(84 * s)
        cv.create_window(pw - pad, btn_y, anchor="ne",
                         window=self._chip(cv, tr("save"), True, on_save, save_w))
        cv.create_window(pw - pad - save_w - int(6 * s), btn_y, anchor="ne",
                         window=self._chip(cv, tr("cancel"), False, on_cancel, cancel_w))

        entry.bind("<Return>", on_save)
        popup.bind("<Escape>", on_cancel)

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        sx = self.root.winfo_rootx() + (self.root.winfo_width() - pw) // 2
        sy = self.root.winfo_rooty() + (self.root.winfo_height() - ph) // 2
        sx = max(int(8 * s), min(sx, sw - pw - int(8 * s)))
        sy = max(int(8 * s), min(sy, sh - ph - int(8 * s)))

        popup.geometry(f"{pw}x{ph}+{sx}+{sy}")
        popup.attributes("-topmost", self.pinned)  # не висіти над іншими програмами
        self._set_owner(popup)
        self._make_draggable(popup, (cv,), lambda: int(40 * s))
        cv.bind("<Motion>", lambda ev: cv.configure(
            cursor="fleur" if ev.y <= int(40 * s) else ""))
        popup.focus_force()
        entry.focus_set()
        self._animate_popup_open(popup, sx, sy, offset_y=int(8 * s))
        self.action_popup = popup

    def _open_merge_popup(self, src_name: str, src_exes: set[str]) -> None:
        self._close_popups()
        targets = [dname for dname, _, _, _ in self.all_items if dname != src_name]
        if not targets:
            return

        s = self.s
        p = self.pal
        pw = int(280 * s)
        row_h = int(34 * s)
        hdr_h = int(38 * s)
        visible_rows = min(len(targets), 7)
        ph = hdr_h + visible_rows * row_h + int(10 * s)
        r = int(10 * s)
        chroma = "#fefdfc" if self.theme_key == "light" else "#020304"

        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=chroma)
        self._clear_light_border(popup)
        try:
            popup.attributes("-transparentcolor", chroma)
        except tk.TclError:
            pass

        cv = tk.Canvas(popup, width=pw, height=ph, bg=chroma,
                       highlightthickness=0, bd=0)
        cv.pack()

        state = {"hov": None, "x": 0.0}
        boxes: list[tuple[float, float, float, float, str]] = []
        close_box = (pw - int(6 * s) - int(24 * s), int(6 * s),
                     pw - int(6 * s), int(6 * s) + int(24 * s))
        pad = int(12 * s)

        def render_merge() -> None:
            cv.delete("all")
            boxes.clear()
            draw_rounded_poly(cv, 0, 0, pw - 1, ph - 1, r,
                              fill=str(p["card"]), outline=str(p["card_border"]), width=1)
            title = self._fit(tr("merge_with", name=src_name), pw - pad * 2 - int(26 * s))
            cv.create_text(pad, hdr_h / 2, anchor="w", text=title, font=self.f_nav, fill=str(p["fg"]))
            cv.create_line(pad, hdr_h, pw - pad, hdr_h, fill=str(p["card_border"]))

            cv.create_image(close_box[0], close_box[1], anchor="nw",
                            image=self._close_image(int(24 * s), state["x"]))

            for i, tgt_name in enumerate(targets[:visible_rows]):
                ry0 = hdr_h + int(4 * s) + i * row_h
                ry1 = ry0 + row_h - int(2 * s)
                boxes.append((int(6 * s), ry0, pw - int(6 * s), ry1, tgt_name))
                is_hov = (state["hov"] == tgt_name)
                if is_hov:
                    draw_rounded_poly(cv, int(6 * s), ry0, pw - int(6 * s), ry1, int(6 * s),
                                      fill=str(p["accent"]), width=0)
                cv.create_text(
                    pad, (ry0 + ry1) / 2, anchor="w",
                    text=self._fit(tgt_name, pw - pad * 2),
                    font=self.f_time,
                    fill=str(p["on_accent"] if is_hov else p["fg"]),
                )

        def fade_close() -> None:
            start, goal = state["x"], float(state["hov"] == "__close__")
            if start == goal:
                return

            def step(e: float) -> None:
                state["x"] = start + (goal - start) * e
                render_merge()

            self._tween("merge_x", 130, step)

        def on_motion(ev) -> None:
            new_hov = None
            cx0, cy0, cx1, cy1 = close_box
            if cx0 <= ev.x <= cx1 and cy0 <= ev.y <= cy1:
                new_hov = "__close__"
            else:
                for x0, y0, x1, y1, tgt_name in boxes:
                    if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                        new_hov = tgt_name
                        break
            if new_hov != state["hov"]:
                state["hov"] = new_hov
                cv.configure(cursor="hand2" if new_hov else "")
                render_merge()
                fade_close()

        def on_leave(_ev) -> None:
            if state["hov"] is not None:
                state["hov"] = None
                cv.configure(cursor="")
                render_merge()
                fade_close()

        def on_click(ev) -> None:
            cx0, cy0, cx1, cy1 = close_box
            if cx0 <= ev.x <= cx1 and cy0 <= ev.y <= cy1:
                self._close_action_popup()
                return
            for x0, y0, x1, y1, tgt_name in boxes:
                if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                    self._close_action_popup()
                    self._apply_alias(src_exes, tgt_name)
                    return

        render_merge()
        cv.bind("<Motion>", on_motion)
        cv.bind("<Leave>", on_leave)
        cv.bind("<Button-1>", on_click)
        popup.bind("<FocusOut>", lambda _e: self._close_action_popup())
        popup.bind("<Escape>", lambda _e: self._close_action_popup())

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        sx = self.root.winfo_rootx() + (self.root.winfo_width() - pw) // 2
        sy = self.root.winfo_rooty() + (self.root.winfo_height() - ph) // 2
        sx = max(int(8 * s), min(sx, sw - pw - int(8 * s)))
        sy = max(int(8 * s), min(sy, sh - ph - int(8 * s)))

        popup.geometry(f"{pw}x{ph}+{sx}+{sy}")
        popup.focus_force()
        self._animate_popup_open(popup, sx, sy, offset_y=int(8 * s))
        self.action_popup = popup

    # ---------- контекстне меню картки (правий клік) ----------
    def _close_ctx_menu(self) -> None:
        if self.ctx_menu is not None:
            try:
                self.ctx_menu.destroy()
            except Exception:
                pass
            self.ctx_menu = None

    def _on_card_right_click(self, event) -> None:
        self._close_popups()
        cy = self.canvas.canvasy(event.y)
        target = None
        for y0, y1, dname, exes in self.card_hitboxes:
            if y0 <= cy <= y1:
                target = (dname, exes)
                break
        if target is None:
            return

        dname, exes = target
        has_alias = any(e.lower() in self.aliases for e in exes)
        can_merge = len(self.all_items) > 1

        menu_items: list[tuple[str, object]] = [
            (tr("rename"), lambda: self._open_rename_dialog(dname, exes)),
        ]
        if can_merge:
            menu_items.append((tr("merge_menu"), lambda: self._open_merge_popup(dname, exes)))
        if len(exes) > 1:
             menu_items.append((tr("split", n=len(exes)), lambda: self._reset_alias(exes)))
        elif has_alias:
             menu_items.append((tr("reset_name"), lambda: self._reset_alias(exes)))
        menu_items.append((tr("cat_menu"), lambda: self._open_category_menu(exes)))
        menu_items.append((tr("set_limit"),
                           lambda: self._open_limit_dialog("app", dname, exes)))
        related = self._related_exes(exes)
        menu_items.append((tr("icon_change"), lambda: self._change_icon(related)))
        if self._has_custom_icon(related):
            menu_items.append((tr("icon_reset"), lambda: self._reset_icon(related)))
        menu_items.append((tr("hide"), lambda: self._hide_app_from_tracking(exes)))

        s = self.s
        p = self.pal
        pad_x = int(14 * s)
        row_h = self.f_time.metrics("linespace") + int(12 * s)
        pw = max(self.f_time.measure(lbl) for lbl, _ in menu_items) + pad_x * 2 + int(8 * s)
        ph = len(menu_items) * row_h + int(8 * s)
        r = int(8 * s)

        chroma = "#fefdfc" if self.theme_key == "light" else "#020304"
        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=chroma)
        self._clear_light_border(popup)
        try:
            popup.attributes("-transparentcolor", chroma)
        except tk.TclError:
            pass

        cv = tk.Canvas(popup, width=pw, height=ph, bg=chroma,
                       highlightthickness=0, bd=0, cursor="hand2")
        cv.pack()

        state = {"hov": -1}

        def draw_menu() -> None:
            cv.delete("all")
            draw_rounded_poly(cv, 0, 0, pw - 1, ph - 1, r,
                              fill=str(p["card"]), outline=str(p["card_border"]), width=1)
            for idx, (lbl, _cb) in enumerate(menu_items):
                ry0 = int(4 * s) + idx * row_h
                ry1 = ry0 + row_h
                is_hov = (state["hov"] == idx)
                if is_hov:
                    draw_rounded_poly(
                        cv, int(4 * s), ry0, pw - int(4 * s), ry1 - 1, int(6 * s),
                        fill=str(p["accent"]), width=0,
                    )
                txt_col = str(p["on_accent"] if is_hov else p["fg"])
                cv.create_text(pad_x, (ry0 + ry1) / 2, anchor="w",
                               text=lbl, font=self.f_time, fill=txt_col)

        def on_motion(ev) -> None:
            idx = int((ev.y - int(4 * s)) // row_h)
            if not (0 <= idx < len(menu_items)):
                idx = -1
            if idx != state["hov"]:
                state["hov"] = idx
                draw_menu()

        def on_leave(_ev) -> None:
            if state["hov"] != -1:
                state["hov"] = -1
                draw_menu()

        def on_click(ev) -> None:
            idx = int((ev.y - int(4 * s)) // row_h)
            if 0 <= idx < len(menu_items):
                _, cb = menu_items[idx]
                self._close_ctx_menu()
                cb()

        draw_menu()
        cv.bind("<Motion>", on_motion)
        cv.bind("<Leave>", on_leave)
        cv.bind("<Button-1>", on_click)
        popup.bind("<FocusOut>", lambda _e: self._close_ctx_menu())
        popup.bind("<Escape>", lambda _e: self._close_ctx_menu())

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x = min(event.x_root, sw - pw - int(8 * s))
        y = min(event.y_root, sh - ph - int(8 * s))
        popup.geometry(f"{pw}x{ph}+{x}+{y}")
        popup.focus_force()
        self._animate_popup_open(popup, x, y, offset_y=int(5 * s))

        self.ctx_menu = popup

    def _hide_app_from_tracking(self, exes: set[str]) -> None:
        self.user_excluded.update(e.lower() for e in exes)
        save_user_excluded(self.user_excluded)
        self.excl_sig = file_signature(EXCLUDED_PATH)
        self.file_sig = None
        self.struct_sig = None
        self._refresh_data()

    def _smooth_dot(self, size: int, color: str) -> ImageTk.PhotoImage:
        key = ("smooth_dot", size, color)
        if key not in self.button_images:
            big = size * 4
            img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
            ImageDraw.Draw(img).ellipse((0, 0, big - 1, big - 1), fill=color)
            self.button_images[key] = ImageTk.PhotoImage(
                img.resize((size, size), Image.Resampling.LANCZOS))
        return self.button_images[key]

    def _selected_image(self, w: int, h: int) -> ImageTk.PhotoImage:
        """Світла тема: акцентний фон і біла рамка на 1 px всередині нього."""
        fill, s = str(self.pal["accent"]), self.s
        key = ("selected", w, h, fill)
        if key not in self.button_images:
            k = 4
            img = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((0, 0, w * k - 1, h * k - 1),
                                radius=int(7 * s) * k, fill=fill)
            gap = max(1, round(s)) * k
            d.rounded_rectangle((gap, gap, w * k - 1 - gap, h * k - 1 - gap),
                                radius=int(7 * s) * k - gap, outline="#ffffff",
                                width=round(1.2 * s * k))
            self.button_images[key] = ImageTk.PhotoImage(
                img.resize((w, h), Image.Resampling.LANCZOS))
        return self.button_images[key]

    # ---------- міні-календар ----------
    def _close_calendar(self, animate: bool = True) -> None:
        popup, self.cal_popup = self.cal_popup, None
        if popup is not None:
            self._dismiss(popup, animate)

    def _min_available_date(self) -> date:
        today_d = date.today()
        candidates = [today_d]
        for k in self.data:
            try:
                candidates.append(date.fromisoformat(k))
            except ValueError:
                continue
        for p in (LOG_PATH, Path(__file__)):
            try:
                if p.exists():
                    candidates.append(date.fromtimestamp(p.stat().st_ctime))
            except OSError:
                pass
        return min(candidates)

    def _current_active_date(self) -> date:
        if self.mode == "day":
            return date.fromisoformat(self._key_for(self.selected))
        return date.today() - timedelta(days=self.week_offset * 7)

    def _jump_to_date(self, target_d: date) -> None:
        self._close_calendar()
        today_d = date.today()
        if target_d > today_d:
            target_d = today_d

        if self.mode == "day":
            if target_d == today_d:
                self.selected = "today"
            elif target_d == today_d - timedelta(days=1) and any(k == "yesterday" for _, k in self.options):
                self.selected = "yesterday"
            else:
                iso = target_d.isoformat()
                if iso not in [k for _, k in self.options]:
                    self.options.append((target_d.strftime("%d.%m.%Y"), iso))
                self.selected = iso
            self._reset_scroll()
            self._update_data_view()
        else:
            diff_days = max(0, (today_d - target_d).days)
            self.week_offset = diff_days // 7
            self.hovered_bar = None
            self._reset_scroll()
            self._update_data_view()

    def _open_calendar(self) -> None:
        if self.cal_popup is not None:
            self._close_calendar()
            return
        # клік по кнопці спершу забирає фокус у календаря: не відкриваємо його повторно
        if time.monotonic() - self.calendar_closed_at < 0.25:
            return

        self._close_popups()
        s = self.s
        p = self.pal
        active_d = self._current_active_date()
        today_d = date.today()
        min_d = self._min_available_date()
        state = {"year": active_d.year, "month": active_d.month}

        pw = int(258 * s)
        ph = int(268 * s)
        r = int(10 * s)
        chroma = "#fefdfc" if self.theme_key == "light" else "#020304"

        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=chroma)
        self._clear_light_border(popup)
        try:
            popup.attributes("-transparentcolor", chroma)
        except tk.TclError:
            pass

        cv = tk.Canvas(popup, width=pw, height=ph, bg=chroma,
                       highlightthickness=0, bd=0)
        cv.pack()

        day_cells: list[tuple[float, float, float, float, date]] = []
        nav_boxes: dict[str, tuple[float, float, float, float]] = {}
        hov_item: dict[str, object] = {"val": None}

        def render_cal() -> None:
            cv.delete("all")
            day_cells.clear()
            nav_boxes.clear()

            draw_rounded_poly(cv, 0, 0, pw - 1, ph - 1, r,
                              fill=str(p["card"]), outline=str(p["card_border"]), width=1)

            y_cur, m_cur = state["year"], state["month"]
            can_prev = (y_cur, m_cur) > (min_d.year, min_d.month)
            can_next = (y_cur, m_cur) < (today_d.year, today_d.month)

            hdr_y = int(20 * s)
            prev_box = (int(10 * s), int(6 * s), int(38 * s), int(34 * s))
            next_box = (pw - int(38 * s), int(6 * s), pw - int(10 * s), int(34 * s))

            for key, box, enabled in (("prev", prev_box, can_prev),
                                      ("next", next_box, can_next)):
                if enabled:
                    nav_boxes[key] = box
                cv.create_image(box[0], box[1], anchor="nw", image=self._arrow_image(
                    box[2] - box[0], box[3] - box[1], key == "prev",
                    str(p["fg"] if enabled else p["dim"]),
                    float(enabled and hov_item["val"] == key), p["card_hover"]))

            cv.create_text(pw / 2, hdr_y,
                           text=f"{tr('months').split()[m_cur - 1]} {y_cur}",
                           font=self.f_nav, fill=str(p["fg"]))

            pad_x = int(12 * s)
            cell_w = (pw - pad_x * 2) / 7
            wd_y = int(46 * s)
            for idx, wd in enumerate(tr("weekdays").split()):
                cx = pad_x + cell_w * (idx + 0.5)
                cv.create_text(cx, wd_y, text=wd, font=self.f_chart, fill=str(p["muted"]))

            weeks = calendar.monthcalendar(y_cur, m_cur)
            grid_top = int(60 * s)
            cell_h = int(28 * s)

            for r_idx, week in enumerate(weeks):
                for c_idx, day_num in enumerate(week):
                    if day_num == 0:
                        continue
                    d_obj = date(y_cur, m_cur, day_num)
                    is_disabled = (d_obj < min_d) or (d_obj > today_d)
                    is_sel = (d_obj == active_d)
                    is_today = (d_obj == today_d)
                    has_data = bool(self.data.get(d_obj.isoformat()))

                    x0 = pad_x + c_idx * cell_w + int(2 * s)
                    y0 = grid_top + r_idx * cell_h + int(2 * s)
                    x1 = pad_x + (c_idx + 1) * cell_w - int(2 * s)
                    y1 = grid_top + (r_idx + 1) * cell_h - int(2 * s)

                    if not is_disabled:
                        day_cells.append((x0, y0, x1, y1, d_obj))

                    is_hov = (hov_item["val"] == d_obj)
                    if (is_sel or is_hov or is_today) and not is_disabled:
                        ring = str(p["accent"]) if self.theme_key == "light" else "#ffffff"
                        if is_sel:
                            fill, edge = str(p["accent"]), ring
                        elif is_hov:
                            fill, edge = str(p["card_hover"]), ring
                        else:  # сьогодні
                            fill, edge = str(p["card"]), str(p["accent"])
                        left, top = round(x0), round(y0)
                        cw, ch = round(x1) - left, round(y1) - top
                        cv.create_image(left, top, anchor="nw", image=(
                            self._selected_image(cw, ch)
                            if is_sel and self.theme_key == "light"
                            else self._button_image(cw, ch, fill, edge)))
                        txt_col = str(p["on_accent"] if is_sel else p["fg"])
                    else:
                        txt_col = str(p["dim"] if is_disabled else (p["fg"] if has_data else p["muted"]))

                    cv.create_text((x0 + x1) / 2, (y0 + y1) / 2 - (int(1 * s) if (has_data and not is_disabled) else 0),
                                   text=str(day_num), font=self.f_time, fill=txt_col)

                    if has_data and not is_disabled:
                        dot_col = "#ffffff" if is_sel else str(p["accent"])
                        cx = (x0 + x1) / 2
                        dy = y1 - int((5 if is_sel and self.theme_key == "light" else 4) * s)
                        cv.create_image(round(cx), round(dy), image=self._smooth_dot(
                            max(4, round(4 * s)), dot_col))

            foot_box = (pad_x, ph - int(32 * s), pw - pad_x, ph - int(8 * s))
            nav_boxes["today"] = foot_box
            t = round(today_look["t"] * 6) / 6
            fill = self._lerp(p["track"], p["accent"], 0.3 * t)
            edge = self._lerp(p["card_border"], p["accent_soft"], t)
            cv.create_image(foot_box[0], foot_box[1], anchor="nw", image=self._button_image(
                foot_box[2] - foot_box[0], foot_box[3] - foot_box[1], fill, edge))
            cv.create_text(pw / 2, (foot_box[1] + foot_box[3]) / 2,
                           text=tr("today"), font=self.f_time,
                           fill=str(p["fg"]) if self.theme_key == "light" else "#ffffff")

        today_look = {"t": 0.0}

        def fade_today() -> None:
            start, goal = today_look["t"], float(hov_item["val"] == "today")
            if start == goal:
                return

            def step(e: float) -> None:
                today_look["t"] = start + (goal - start) * e
                render_cal()

            self._tween("cal_today", 130, step)

        def on_motion(ev) -> None:
            found = None
            for key, (x0, y0, x1, y1) in nav_boxes.items():
                if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                    found = key
                    break
            if found is None:
                for x0, y0, x1, y1, d_obj in day_cells:
                    if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                        found = d_obj
                        break
            if found != hov_item["val"]:
                hov_item["val"] = found
                cv.configure(cursor="hand2" if found is not None else "")
                render_cal()
                fade_today()

        def on_leave(_ev) -> None:
            if hov_item["val"] is not None:
                hov_item["val"] = None
                cv.configure(cursor="")
                render_cal()
                fade_today()

        def on_click(ev) -> None:
            for key, (x0, y0, x1, y1) in nav_boxes.items():
                if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                    if key == "prev":
                        if state["month"] == 1:
                            state["month"] = 12
                            state["year"] -= 1
                        else:
                            state["month"] -= 1
                        hov_item["val"] = None
                        render_cal()
                    elif key == "next":
                        if state["month"] == 12:
                            state["month"] = 1
                            state["year"] += 1
                        else:
                            state["month"] += 1
                        hov_item["val"] = None
                        render_cal()
                    elif key == "today":
                        self._jump_to_date(today_d)
                    return

            for x0, y0, x1, y1, d_obj in day_cells:
                if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                    self._jump_to_date(d_obj)
                    return

        render_cal()
        cv.bind("<Motion>", on_motion)
        cv.bind("<Leave>", on_leave)
        cv.bind("<Button-1>", on_click)
        def focus_out(_ev) -> None:
            if self.cal_popup is popup:
                self.calendar_closed_at = time.monotonic()
                self._close_calendar()

        popup.bind("<FocusOut>", focus_out)
        popup.bind("<Escape>", lambda _e: self._close_calendar())

        sx = self.switcher.winfo_rootx() + (self.switcher.winfo_width() - pw) // 2
        sy = self.switcher.winfo_rooty() + self.switcher.winfo_height() + int(4 * s)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        sx = max(int(8 * s), min(sx, sw - pw - int(8 * s)))
        sy = min(sy, sh - ph - int(8 * s))

        popup.geometry(f"{pw}x{ph}+{sx}+{sy}")
        popup.slide_close = True
        popup.focus_force()
        self._animate_popup_open(popup, sx, sy)  # той самий зсув, що й у «Налаштуваннях»
        self.cal_popup = popup

    # ---------- вкладки День / Тиждень ----------
    def _draw_mode_bar(self) -> None:
        c = self.mode_bar
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 1:
            return

        sig = (w, h, self.mode, self.theme_key, self.mode_hover, self.tab_pos)
        if sig == self.last_mode_sig:
            return
        self.last_mode_sig = sig

        p = self.pal
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self._button_image(
            w, h, str(p["card"]), str(p["card_border"])))

        mid = w / 2
        pad_in = int(3 * self.s)
        tab_w, tab_h = int(mid) - 1 - pad_in, h - pad_in * 2  # сталий розмір: один кеш
        left = pad_in + (mid + 1 - pad_in) * self.tab_pos
        c.create_image(round(left), pad_in, anchor="nw", image=self._button_image(
            tab_w, tab_h, str(p["accent"]), str(p["accent"])))

        if self.mode_hover and self.mode_hover != self.mode:
            left = pad_in if self.mode_hover == "day" else int(mid) + 1
            c.create_image(left, pad_in, anchor="nw", image=self._button_image(
                tab_w, tab_h, str(p["card_hover"]), str(p["accent_soft"])))
        c.create_text(w * 0.25, h / 2, text=tr("day"), font=self.f_nav,
                      fill=self._lerp(p["on_accent"], p["muted"], self.tab_pos))
        c.create_text(w * 0.75, h / 2, text=tr("week"), font=self.f_nav,
                      fill=self._lerp(p["muted"], p["on_accent"], self.tab_pos))

    def _on_mode_click(self, event) -> None:
        self._close_popups()
        new_mode = "day" if event.x < self.mode_bar.winfo_width() / 2 else "week"
        if new_mode != self.mode:
            self._set_mode(new_mode)

    def _on_mode_motion(self, event) -> None:
        self.mode_bar.configure(cursor="hand2")
        side = "day" if event.x < self.mode_bar.winfo_width() / 2 else "week"
        self._set_mode_hover(side)

    def _set_mode_hover(self, side: str | None) -> None:
        if side != self.mode_hover:
            self.mode_hover = side
            self._draw_mode_bar()

    def _set_mode(self, new_mode: str) -> None:
        self.mode = new_mode
        self.hovered_bar = None
        self._reset_scroll()
        pad = int(14 * self.s)

        if self.mode == "week":
            self.sub_canvas.pack(fill="x", padx=pad + int(2 * self.s), pady=(0, int(6 * self.s)),
                                 after=self.total_canvas)
            self.chart_wrap.pack(fill="x", padx=pad, pady=(0, int(8 * self.s)),
                                 after=self.sub_canvas)
        else:
            self.sub_canvas.pack_forget()
            self.chart_wrap.pack_forget()

        self._slide_tab()
        self.last_switch_sig = None
        self.struct_sig = None
        self._update_data_view()

    def _arrow_image(self, w: int, h: int, left: bool, color: str,
                     t: float, hover_fill) -> ImageTk.PhotoImage:
        p, s = self.pal, self.s
        t = round(t * 6) / 6  # обмежує кеш картинок
        ring = str(p["accent"]) if self.theme_key == "light" else "#ffffff"
        fill = self._lerp(p["card"], hover_fill, t)
        edge = self._lerp(p["card"], ring, t)
        key = ("arrow", w, h, left, color, t, fill, edge)
        if key not in self.button_images:
            k = 4
            img = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            if t:
                d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), radius=int(6 * s) * k,
                                    fill=fill, outline=edge, width=max(1, round(s)) * k)
            cx, cy = (w * k - 1) / 2, (h * k - 1) / 2
            dx, dy = (2.5 if left else -2.5) * s * k, 5 * s * k
            pts = [(cx + dx, cy - dy), (cx - dx, cy), (cx + dx, cy + dy)]
            stroke = round(1.7 * s * k)
            d.line(pts, fill=color, width=stroke, joint="curve")
            r = stroke / 2
            for x, y in pts:
                d.ellipse((x - r, y - r, x + r, y + r), fill=color)
            self.button_images[key] = ImageTk.PhotoImage(
                img.resize((w, h), Image.Resampling.LANCZOS))
        return self.button_images[key]

    # ---------- перемикач дати / тижня + іконка календаря ----------
    def _selected_index(self) -> int:
        keys = [k for _, k in self.options]
        return keys.index(self.selected) if self.selected in keys else 0

    def _max_week_offset(self) -> int:
        if not self.data:
            return 0
        try:
            oldest = min(date.fromisoformat(k) for k, v in self.data.items() if v)
        except ValueError:
            return 0
        days_ago = max(0, (date.today() - oldest).days)
        return days_ago // 7

    def _week_range_label(self) -> str:
        end_d = date.today() - timedelta(days=self.week_offset * 7)
        start_d = end_d - timedelta(days=6)
        if self.week_offset == 0:
            return tr("last7", start=start_d.strftime("%d.%m"), end=end_d.strftime("%d.%m"))
        return f"{start_d.strftime('%d.%m')} – {end_d.strftime('%d.%m.%Y')}"

    def _draw_calendar_glyph(self, c: tk.Canvas, cx: float, cy: float, color: str) -> None:
        c.create_image(round(cx), round(cy), image=self._ui_icon("calendar", color))

    def _draw_switcher(self, force: bool = False) -> None:
        c = self.switcher
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 1:
            return

        if self.mode == "day":
            idx = self._selected_index()
            can_older = idx < len(self.options) - 1
            can_newer = idx > 0
            label = self.options[idx][0]
        else:
            can_older = self.week_offset < self._max_week_offset()
            can_newer = self.week_offset > 0
            label = self._week_range_label()

        sig = (self.mode, w, h, label, can_older, can_newer, self.cal_hovered, self.theme_key, self.arrow_hover, tuple(self.hov.values()))
        if not force and sig == self.last_switch_sig:
            return
        self.last_switch_sig = sig

        s = self.s
        p = self.pal
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self._button_image(
            w, h, str(p["card"]), str(p["card_border"])))
        for side, enabled, x in (("older", can_older, int(18 * s)),
                                 ("newer", can_newer, w - int(18 * s))):
            half, top = int(12 * s), int(4 * s)
            c.create_image(x - half, top, anchor="nw", image=self._arrow_image(
                half * 2, h - top * 2, side == "older",
                str(p["fg"] if enabled else p["dim"]),
                self.hov[side] if enabled else 0.0, p["track"]))

        txt_w = self.f_nav.measure(label)
        gap = int(8 * s)
        icon_w = int(16 * s)
        total_w = txt_w + gap + icon_w
        start_x = (w - total_w) / 2

        c.create_text(start_x, h / 2, anchor="w", text=label, font=self.f_nav, fill=str(p["fg"]))

        ic_cx = start_x + txt_w + gap + icon_w / 2
        ic_cy = h / 2
        pad_btn = int(11 * s)
        bx0, by0, bx1, by1 = ic_cx - pad_btn, ic_cy - pad_btn, ic_cx + pad_btn, ic_cy + pad_btn
        self.cal_btn_box = (bx0, by0, bx1, by1)

        if self.cal_hovered:
            left, top = round(bx0), round(by0)
            edge = p["accent"] if self.theme_key == "light" else p["track"]
            c.create_image(left, top, anchor="nw", image=self._button_image(
                round(bx1) - left, round(by1) - top, str(p["track"]), str(edge)))
        self._draw_calendar_glyph(c, ic_cx, ic_cy, str(p["accent"] if self.cal_hovered else p["muted"]))

    def _in_cal_btn(self, x: float, y: float) -> bool:
        if not self.cal_btn_box:
            return False
        x0, y0, x1, y1 = self.cal_btn_box
        return x0 <= x <= x1 and y0 <= y <= y1

    def _on_switcher_click(self, event) -> None:
        if self._in_cal_btn(event.x, event.y):
            self._open_calendar()
            return

        zone = int(38 * self.s)
        w = self.switcher.winfo_width()
        if event.x < zone:
            self._close_popups()
            self._shift_period(+1)
        elif event.x > w - zone:
            self._close_popups()
            self._shift_period(-1)

    def _on_switcher_motion(self, event) -> None:
        on_cal = self._in_cal_btn(event.x, event.y)
        if on_cal != self.cal_hovered:
            self.cal_hovered = on_cal
            self._draw_switcher(force=True)

        zone = int(38 * self.s)
        w = self.switcher.winfo_width()
        if self.mode == "day":
            idx = self._selected_index()
            can_older = idx < len(self.options) - 1
            can_newer = idx > 0
        else:
            can_older = self.week_offset < self._max_week_offset()
            can_newer = self.week_offset > 0

        on_older = event.x < zone and can_older
        on_newer = event.x > w - zone and can_newer
        self.switcher.configure(cursor="hand2" if (on_cal or on_older or on_newer) else "")
        side = "older" if on_older else "newer" if on_newer else None
        if side != self.arrow_hover:
            self.arrow_hover = side
            self._hover_arrows()

    def _on_switcher_leave(self, _event) -> None:
        if self.cal_hovered:
            self.cal_hovered = False
            self._draw_switcher(force=True)
        if self.arrow_hover is not None:
            self.arrow_hover = None
            self._hover_arrows()
        self.switcher.configure(cursor="")

    def _shift_period(self, delta: int) -> None:
        if self.mode == "day":
            idx = self._selected_index() + delta
            if 0 <= idx < len(self.options):
                self.selected = self.options[idx][1]
                self._reset_scroll()
                self._update_data_view()
        else:
            new_off = self.week_offset + delta
            if 0 <= new_off <= self._max_week_offset():
                self.week_offset = new_off
                self.hovered_bar = None
                self._reset_scroll()
                self._update_data_view()

    # ---------- тижневий графік ----------
    def _draw_chart(self, force: bool = False) -> None:
        if self.mode != "week":
            return
        c = self.chart_canvas
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 1 or h <= 1:
            return

        sig = (w, h, tuple((d.isoformat(), sec) for d, sec in self.week_days),
               self.daily_avg, self.hovered_bar, self.theme_key)
        if not force and sig == self.last_chart_sig:
            return
        self.last_chart_sig = sig

        s = self.s
        p = self.pal
        c.delete("all")
        self.bar_hitboxes = []

        c.create_rectangle(0, 0, w - 1, h - 1, fill=str(p["card"]), outline=str(p["card_border"]))

        pad_x = int(14 * s)
        top_y = int(24 * s)
        bot_y = h - int(22 * s)
        plot_h = max(20, bot_y - top_y)
        plot_w = max(40, w - pad_x * 2)

        max_sec = max([sec for _, sec in self.week_days] + [self.daily_avg, 60])

        if self.daily_avg > 0:
            avg_y = bot_y - (self.daily_avg / max_sec) * plot_h
            c.create_line(pad_x, avg_y, w - pad_x, avg_y, fill=str(p["dim"]), dash=(3, 3))
            c.create_text(pad_x, int(5 * s), anchor="nw",
                          text=tr("avg", time=fmt_short_hm(self.daily_avg)),
                          fill=str(p["muted"]), font=self.f_chart)

        n = len(self.week_days)
        if n == 0:
            return

        slot_w = plot_w / n
        bar_w = min(int(26 * s), max(int(12 * s), slot_w * 0.52))
        today_d = date.today()

        for i, (day_d, secs) in enumerate(self.week_days):
            cx = pad_x + slot_w * (i + 0.5)
            x0 = cx - bar_w / 2
            x1 = cx + bar_w / 2

            bar_h = (secs / max_sec) * plot_h if secs > 0 else max(2, int(2 * s))
            y0 = bot_y - bar_h

            is_hov = (self.hovered_bar == i)
            is_today = (day_d == today_d)

            if secs == 0:
                fill_col = str(p["track"])
            elif is_hov:
                fill_col = "#5B3FD9" if self.theme_key == "light" else str(p["fg"])
            elif is_today:
                fill_col = str(p["accent"])
            else:
                fill_col = str(p["accent_soft"])

            c.create_rectangle(x0, y0, x1, bot_y, fill=fill_col, width=0)

            wd_label = tr("weekdays").split()[day_d.weekday()]
            c.create_text(cx, h - int(11 * s), text=wd_label, font=self.f_chart,
                          fill=str(p["fg"] if (is_today or is_hov) else p["muted"]))

            if is_hov:
                tip = f"{day_d.strftime('%d.%m')} • {fmt_short_hm(secs)}"
                c.create_text(w - pad_x, int(5 * s), anchor="ne", text=tip, font=self.f_chart, fill=str(p["fg"]))

            self.bar_hitboxes.append((pad_x + slot_w * i, pad_x + slot_w * (i + 1), day_d, secs))

    def _on_chart_motion(self, event) -> None:
        new_hov = None
        for i, (x0, x1, _d, _s) in enumerate(self.bar_hitboxes):
            if x0 <= event.x <= x1:
                new_hov = i
                break
        if new_hov != self.hovered_bar:
            self.hovered_bar = new_hov
            self.chart_canvas.configure(cursor="hand2" if new_hov is not None else "")
            self._draw_chart(force=True)

    def _on_chart_leave(self, _event) -> None:
        if self.hovered_bar is not None:
            self.hovered_bar = None
            self.chart_canvas.configure(cursor="")
            self._draw_chart(force=True)

    def _on_chart_click(self, event) -> None:
        for x0, x1, day_d, _secs in self.bar_hitboxes:
            if x0 <= event.x <= x1:
                today_d = date.today()
                if day_d == today_d:
                    self.selected = "today"
                elif day_d == today_d - timedelta(days=1) and any(k == "yesterday" for _, k in self.options):
                    self.selected = "yesterday"
                else:
                    self.selected = day_d.isoformat()
                self._set_mode("day")
                return

    # ---------- дані ----------
    def _key_for(self, selected: str) -> str:
        today = date.today()
        if selected == "today":
            return today.isoformat()
        if selected == "yesterday":
            return (today - timedelta(days=1)).isoformat()
        return selected

    def _sync_options(self) -> None:
        today = date.today()
        today_iso = today.isoformat()

        # step2: щосекундна зміна часу не перебудовує список дат
        stamp = (today_iso, self.selected,
                 tuple(k for k, v in self.data.items() if v))
        if stamp == self.options_stamp:
            return
        self.options_stamp = stamp

        yest_iso = (today - timedelta(days=1)).isoformat()
        past_keys = [k for k in sorted(self.data, reverse=True) if k < today_iso and self.data[k]]

        options = [(tr("today"), "today")]
        if past_keys:
            options.append((tr("yesterday"), "yesterday"))

        for key in past_keys:
            if key == yest_iso:
                continue
            try:
                label = date.fromisoformat(key).strftime("%d.%m.%Y")
            except ValueError:
                continue
            options.append((label, key))

        if self.selected == today_iso:
            self.selected = "today"
        elif self.selected == yest_iso and past_keys:
            self.selected = "yesterday"
        elif self.selected not in [k for _, k in options]:
            if self.selected == "yesterday" and not past_keys:
                self.selected = "today"
            else:
                try:
                    d = date.fromisoformat(self.selected)
                    options.append((d.strftime("%d.%m.%Y"), self.selected))
                except ValueError:
                    self.selected = "today"

        self.options = options

    def _group_apps(self, apps: dict[str, int]) -> list[tuple[str, int, str, set[str]]]:
        grouped: dict[str, dict] = {}
        for exe, secs in apps.items():
            dname = self._get_display_name(exe)
            if dname not in grouped:
                grouped[dname] = {"secs": 0, "exe": exe, "exes": set()}
            grouped[dname]["secs"] += secs
            grouped[dname]["exes"].add(exe)
            if exe.lower() == "virtualbox.exe" or (
                exe in self.app_paths and grouped[dname]["exe"] not in self.app_paths
            ):
                grouped[dname]["exe"] = exe

        for info in grouped.values():  # значок групи не залежить від дня
            info["exe"] = next((e for e in sorted(info["exes"])
                                if icon_filename(e) in self.custom_icons), info["exe"])

        return sorted(
            [(dname, info["secs"], info["exe"], info["exes"]) for dname, info in grouped.items()],
            key=lambda kv: kv[1],
            reverse=True,
        )

    def _update_data_view(self) -> None:
        if self.mode == "day":
            apps = self.data.get(self._key_for(self.selected), {})
            self.all_items = self._group_apps(apps)
            self.total = sum(apps.values())
            self._set_total_text(fmt_time(self.total))
        else:
            end_d = date.today() - timedelta(days=self.week_offset * 7)
            days_list = [end_d - timedelta(days=offset) for offset in range(6, -1, -1)]

            week_days: list[tuple[date, int]] = []
            merged_apps: dict[str, int] = {}
            active_days = 0

            for d in days_list:
                day_apps = self.data.get(d.isoformat(), {})
                day_sum = sum(day_apps.values())
                week_days.append((d, day_sum))
                if day_sum > 0:
                    active_days += 1
                for exe, secs in day_apps.items():
                    merged_apps[exe] = merged_apps.get(exe, 0) + secs

            self.week_days = week_days
            self.all_items = self._group_apps(merged_apps)
            self.total = sum(merged_apps.values())
            denom = active_days if active_days > 0 else 7
            self.daily_avg = round(self.total / denom)

            self._set_total_text(fmt_time(self.daily_avg))
            previous = sum(
                sum(self.data.get((d - timedelta(days=7)).isoformat(), {}).values())
                for d in days_list)
            trend = ""
            if previous > 0:
                diff = round((self.total - previous) * 100 / previous)
                arrow = "↑" if diff > 0 else "↓" if diff < 0 else "→"
                trend = f"  {arrow} {diff:+d}%"
            self._week_sub = (
                tr("week_sub", time=fmt_time(self.total), trend=trend))
            if self.cat_filter is None:
                self._set_sub_text(self._week_sub)

            self._draw_chart()

        self._draw_switcher()
        self._draw_bottom_bar()
        self._render()

    # ---------- фільтр за категорією та сортування ----------
    NO_CAT = ""  # фільтр «Без категорії»; назви категорій не бувають порожніми

    @staticmethod
    def _name_key(item: tuple) -> list[int]:
        """Український алфавітний порядок (і, ї, є, ґ на своїх місцях)."""
        ua = "абвгґдеєжзиіїйклмнопрстуфхцчшщьюя"
        return [0x10000 + ua.index(ch) if ch in ua else ord(ch)
                for ch in item[0].casefold()]

    def _apply_view(self) -> None:
        if self.cat_filter and self.cat_filter not in CATEGORIES:
            self.cat_filter = None  # категорію видалили
        items = self.all_items
        if self.cat_filter is not None:
            want = self.cat_filter or None
            items = [it for it in items if self._category_of(it[3]) == want]
        if self.sort_mode == "name":
            items = sorted(items, key=self._name_key)
        self.items = list(items)
        filtered = self.cat_filter is not None
        secs = (sum(it[1] for it in items) if filtered
                else self.total if self.mode == "day" else self.daily_avg)
        self._set_total_text(fmt_time(secs))
        if self.mode == "week":
            self._set_sub_text(tr("week_cat") if filtered
                               else getattr(self, "_week_sub", ""))
        self._draw_filter_bar()

    def _set_filter(self, value: str | None) -> None:
        self._close_popups()
        self.cat_filter = value
        self.filter_hover = None
        self.hov["fclear"] = 0.0
        self.filter_bar.configure(cursor="")
        self.canvas.configure(cursor="")
        self.struct_sig = None
        self._reset_scroll()
        self._render()

    def _toggle_sort(self) -> None:
        self._close_popups()
        self.sort_mode = "time" if self.sort_mode == "name" else "name"
        self._save_setting("sort", self.sort_mode)
        self.struct_sig = None
        self._reset_scroll()
        self._render()

    def _chevron(self, color: str) -> ImageTk.PhotoImage:
        size = int(10 * self.s)
        key = ("chevron", size, color)
        if key not in self.button_images:
            big = size * 4
            img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
            ImageDraw.Draw(img).line(
                [(big * .15, big * .35), (big * .5, big * .68), (big * .85, big * .35)],
                fill=color, width=max(4, round(big * .13)), joint="curve")
            self.button_images[key] = ImageTk.PhotoImage(
                img.resize((size, size), Image.Resampling.LANCZOS))
        return self.button_images[key]

    def _draw_filter_bar(self, force: bool = False) -> None:
        c, s, p = self.filter_bar, self.s, self.pal
        w = c.winfo_width()
        if w <= 1:
            return
        value = self.cat_filter
        active = value is not None
        label = tr("all_cats") if value is None else cat_label(value) if value else tr("no_cat")
        color = CATEGORIES.get(value) if value else None
        sig = (w, self.f_total.measure(self._total_text_str), self.theme_key, label, color, self.sort_mode,
               tuple(self.hov[k] for k in ("fcat", "fsort", "fclear")))
        if not force and sig == self.last_filter_sig:
            return
        self.last_filter_sig = sig
        c.delete("flt")

        gap, mid, r = int(6 * s), int(22 * s), int(13 * s)
        sort_w = self.f_pct.measure(tr("sort_time")) + int(14 * s)  # ширина незмінна
        left = max(self.f_total.measure("00:00:00"),
                   self.f_total.measure(self._total_text_str)) + gap
        pin_left = w - int(14 * s) - r - gap - r * 2  # лівий край Pin
        cat_w = pin_left - gap - sort_w - gap - left  # увесь вільний залишок
        sort_x = pin_left - gap - sort_w

        def box(key: str, x0: int, width: int) -> None:
            t = round(self.hov[key] * 6) / 6
            light = self.theme_key == "light"
            edge = p["accent"] if light else p["card_border"]
            c.create_image(x0, mid - r, anchor="nw", tags="flt", image=self._button_image(
                width, r * 2, self._lerp(p["card"], p["card_hover"], t),
                self._lerp(edge, p["accent"] if light else p["accent_soft"], t)))

        box("fcat", left, cat_w)
        x = left + int(8 * s)
        if color:
            c.create_image(x + int(4 * s), mid, tags="flt",
                           image=self._smooth_dot(int(8 * s), color))
            x += int(13 * s)
        room = left + cat_w - int(23 * s) - x  # праворуч стрілка або хрестик
        if self.f_pct.measure(label) > room:
            while label and self.f_pct.measure(label + "...") > room:
                label = label[:-1]
            label = label.rstrip() + "..."
        c.create_text(x, mid, anchor="w", text=label, font=self.f_pct,
                      fill=str(p["fg"]), tags="flt")

        self.filter_boxes = {}
        if active:
            size = int(18 * s)
            bx = left + cat_w - size - int(4 * s)
            c.create_image(bx, mid - size // 2, anchor="nw", tags="flt",
                           image=self._close_image(size, self.hov["fclear"]))
            self.filter_boxes["fclear"] = (bx, bx + size)  # перевіряється першим
        else:
            c.create_image(left + cat_w - int(12 * s), mid, tags="flt",
                           image=self._chevron(str(p["muted"])))
        self.filter_boxes["fcat"] = (left, left + cat_w)

        box("fsort", sort_x, sort_w)
        c.create_text(sort_x + sort_w // 2, mid, font=self.f_pct, fill=str(p["fg"]),
                      text=tr("sort_name") if self.sort_mode == "name" else tr("sort_time"), tags="flt")
        self.filter_boxes["fsort"] = (sort_x, sort_x + sort_w)

    def _filter_hit(self, x: int) -> str | None:
        return next((k for k, (x0, x1) in self.filter_boxes.items() if x0 <= x <= x1), None)

    def _set_filter_hover(self, key: str | None) -> None:
        if key != self.filter_hover:
            self.filter_hover = key
            self.filter_bar.configure(cursor="hand2" if key else "")
            self._fade_hover(
                "filter", {k: key == k for k in ("fcat", "fsort", "fclear")},
                lambda: self._draw_filter_bar(force=True))

    def _on_filter_click(self, event) -> None:
        key = self._filter_hit(event.x)
        if key == "fcat":
            self._toggle_filter_menu()
        elif key == "fsort":
            self._toggle_sort()
        elif key == "fclear":
            self._set_filter(None)

    def _close_filter_menu(self, animate: bool = True) -> None:
        popup, self.filter_popup = self.filter_popup, None
        if popup is not None:
            self._dismiss(popup, animate)

    def _toggle_filter_menu(self) -> None:
        if self.filter_popup is not None:
            self._close_filter_menu()
            return
        if time.monotonic() - self.filter_closed_at < 0.25:
            return
        self._close_popups()
        s, p = self.s, self.pal
        rows: list[tuple] = [(None, tr("all_cats"), None)]
        rows += [(n, cat_label(n), col) for n, col in CATEGORIES.items()]
        if self.cat_filter == self.NO_CAT or any(
                self._category_of(it[3]) is None for it in self.all_items):
            rows.append((self.NO_CAT, tr("no_cat"), str(p["dim"])))
        row_h, edge = int(29 * s), int(4 * s)
        pw = min(int(240 * s), max(int(170 * s), max(
            self.f_time.measure(r[1]) for r in rows) + int(64 * s)))
        ph = row_h * len(rows) + edge * 2

        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=str(p["card"]))
        popup.attributes("-alpha", 0.0)
        cv = tk.Canvas(popup, width=pw, height=ph, bg=str(p["card"]),
                       highlightthickness=0, bd=0, cursor="hand2")
        cv.pack()
        state = {"hov": -1}

        def draw() -> None:
            cv.delete("all")
            for i, (value, text, color) in enumerate(rows):
                y0 = edge + i * row_h
                mid = y0 + row_h // 2
                hov, chosen = state["hov"] == i, value == self.cat_filter
                if hov or chosen:
                    cv.create_image(edge, y0 + 1, anchor="nw", image=self._button_image(
                        pw - edge * 2, row_h - 2,
                        str(p["accent"] if hov else p["card_hover"]),
                        str(p["accent"] if hov else p["card_hover"])))
                if color:
                    cv.create_image(int(18 * s), mid,
                                    image=self._smooth_dot(int(9 * s), color))
                cv.create_text(int(31 * s), mid, anchor="w", font=self.f_time,
                               text=self._fit(text, pw - int(60 * s)),
                               fill=str(p["on_accent"] if hov else p["fg"]))
                if chosen:
                    cv.create_image(pw - int(17 * s), mid, image=self._ui_icon(
                        "check", str(p["on_accent"] if hov else p["accent"])))

        def row_at(ev) -> int:
            i = int((ev.y - edge) // row_h)
            return i if 0 <= i < len(rows) else -1

        def hover(i: int) -> None:
            if i != state["hov"]:
                state["hov"] = i
                draw()

        def click(ev) -> None:
            i = row_at(ev)
            if i >= 0:
                self._set_filter(rows[i][0])

        def focus_out(_ev) -> None:
            if self.filter_popup is popup:
                self.filter_closed_at = time.monotonic()
                self._close_filter_menu()

        draw()
        cv.bind("<Motion>", lambda ev: hover(row_at(ev)))
        cv.bind("<Leave>", lambda _e: hover(-1))
        cv.bind("<Button-1>", click)
        popup.bind("<FocusOut>", focus_out)
        popup.bind("<Escape>", lambda _e: self._close_filter_menu())

        x = self.filter_bar.winfo_rootx() + self.filter_boxes["fcat"][0]
        y = self.filter_bar.winfo_rooty() + self.filter_bar.winfo_height() + edge
        x = max(edge, min(x, self.root.winfo_screenwidth() - pw - edge))
        if y + ph > self.root.winfo_screenheight() - int(48 * s):
            y = max(edge, self.filter_bar.winfo_rooty() - ph - edge)
        popup.geometry(f"{pw}x{ph}+{x}+{y}")
        self._round_popup(popup, str(p["accent" if self.theme_key == "light"
                                       else "card_border"]))
        self.filter_popup = popup
        popup.focus_force()
        self._animate_popup_open(popup, x, y, offset_y=-int(6 * s))

    def _round_popup(self, popup: tk.Toplevel, border: str) -> None:
        """Системне згладжене заокруглення та обводка (Windows 11)."""
        try:
            popup.update_idletasks()
            hwnd = user32.GetParent(popup.winfo_id())
            corner = ctypes.c_int(2)
            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner), 4)
            color = wintypes.DWORD(int(border[5:7] + border[3:5] + border[1:3], 16))
            dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(color), 4)
        except Exception:
            pass

    def _badge_image(self, color: str, hover: bool) -> ImageTk.PhotoImage:
        size = int(20 * self.s)
        halo = self._lerp(self.pal["card"], color, 0.3) if hover else None
        key = ("badge", size, color, halo)
        if key not in self.button_images:
            big = size * 4
            img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            if halo:
                d.ellipse((0, 0, big - 1, big - 1), fill=halo)
            r = big * (0.27 if hover else 0.22)
            d.ellipse((big / 2 - r, big / 2 - r, big / 2 + r, big / 2 + r), fill=color)
            self.button_images[key] = ImageTk.PhotoImage(
                img.resize((size, size), Image.Resampling.LANCZOS))
        return self.button_images[key]

    def _draw_badge(self, index: int, x: int, y: int, category: str) -> None:
        c, tag = self.canvas, f"badge{index}"
        color = CATEGORIES[category]
        item = c.create_image(x, y, image=self._badge_image(color, False), tags=(tag,))

        def hover(on: bool) -> None:
            c.configure(cursor="hand2" if on else "")
            c.itemconfigure(item, image=self._badge_image(color, on))

        def click(_e) -> None:
            target = None if self.cat_filter == category else category
            self.root.after_idle(lambda: self._set_filter(target))

        # step2: повторний tag_bind не видаляє стару Tcl-команду
        binds = self.__dict__.setdefault("_badge_binds", {})
        for sequence, funcid in binds.pop(tag, ()):
            c.tag_unbind(tag, sequence, funcid)
        binds[tag] = [(sequence, c.tag_bind(tag, sequence, func)) for sequence, func in (
            ("<Enter>", lambda _e: hover(True)),
            ("<Leave>", lambda _e: hover(False)),
            ("<Button-1>", click))]

    # ---------- відмальовування карток ----------
    def _fit(self, text: str, max_px: int) -> str:
        if self.f_name.measure(text) <= max_px:
            return text
        while text and self.f_name.measure(text + "…") > max_px:
            text = text[:-1]
        return text + "…"

    def _ratio(self, secs: int) -> float:
        return secs / self.total if self.total else 0.0

    @staticmethod
    def _bar_px(span: int, ratio: float) -> int:
        return min(span, max(2, round(span * ratio)))

    # ---------- анімація смуг: один таймер, одна Tcl-команда ----------
    def _draw_bars(self) -> None:
        for r in self.rows:
            px = self._bar_px(r["span"], self.bar_anim[r["name"]][0])
            if px != r["px"]:
                r["px"] = px
                self.canvas.coords(r["fill_id"], r["x0"], r["top"],
                                   r["x0"] + px, r["bottom"])

    def _cancel_bar_timer(self) -> None:
        if self._bar_after_id is not None:
            # не root.after_cancel: він видалив би постійну команду
            self.root.tk.call("after", "cancel", self._bar_after_id)
            self._bar_after_id = None

    def _stop_bars(self, snap: bool = True) -> None:
        self._cancel_bar_timer()
        if snap:
            for state in self.bar_anim.values():
                state[0] = state[1]
            self._draw_bars()

    def _bars_settled(self) -> bool:
        return all(abs(s[1] - s[0]) <= 0.001 for s in self.bar_anim.values())

    def _start_bars(self) -> None:
        if self.root.state() in ("withdrawn", "iconic") or self._bars_settled():
            self._stop_bars()
            return
        self._cancel_bar_timer()
        for state in self.bar_anim.values():
            state[2] = state[0]  # старт із того, що зараз на екрані
        self._bar_t0 = time.perf_counter()
        self._bar_after_id = self.root.tk.call("after", 33, self._bar_cmd)

    def _bar_step(self) -> None:
        self._bar_after_id = None
        t = min(1.0, (time.perf_counter() - self._bar_t0) / 0.3)
        ease = 1.0 - (1.0 - t) ** 3
        for state in self.bar_anim.values():
            state[0] = state[2] + (state[1] - state[2]) * ease
        if t >= 1.0 or self._bars_settled():
            self._stop_bars()
            return
        self._draw_bars()
        self._bar_after_id = self.root.tk.call("after", 33, self._bar_cmd)

    def _render(self) -> None:
        c = self.canvas
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 1:
            return

        self._apply_view()
        period_key = self._key_for(self.selected) if self.mode == "day" else f"week:{self.week_offset}"
        struct = (self.mode, period_key,
                  tuple(dname for dname, _, _, _ in self.items), w, h, self.theme_key)
        if struct != self.struct_sig or len(self.rows) != len(self.items):
            self.struct_sig = struct
            self._rebuild(w, h)
        else:
            self._light_update()
        self._paint_limits()

    # [patch:round-cards-6]
    def _card_image(self, w: int, h: int) -> ImageTk.PhotoImage:
        """Заокруглена картка програми з рамкою 1 px."""
        fill, edge = str(self.pal["card"]), str(self.pal["card_border"])
        key = ("card", w, h, fill, edge)
        # саме в button_images, щоб анімація теми плавно перефарбовувала картки
        if key not in self.button_images:
            for old in [k for k in self.button_images
                        if k[0] == "card" and k[1:3] != (w, h)]:
                del self.button_images[old]  # після зміни розміру вікна
            k = 4
            img = Image.new("RGBA", (w * k, h * k), (0, 0, 0, 0))
            ImageDraw.Draw(img).rounded_rectangle(
                (0, 0, w * k - 1, h * k - 1), radius=int(7 * self.s) * k,
                fill=fill, outline=edge, width=k)
            self.button_images[key] = ImageTk.PhotoImage(
                img.resize((w, h), Image.Resampling.LANCZOS))
        return self.button_images[key]

    def _rebuild(self, w: int, h: int) -> None:
        c = self.canvas
        s = self.s
        p = self.pal
        period = (self.mode, self._key_for(self.selected) if self.mode == "day"
                  else self.week_offset)
        self._stop_bars(snap=False)
        fresh = period != self._bar_period
        resized = w != self._bar_width
        old = {} if fresh else self.bar_anim
        anim: dict[str, list[float]] = {}
        self._bar_period, self._bar_width = period, w
        c.delete("all")
        self._lim_sig = None
        self.rows = []
        self.card_hitboxes = []

        if not self.items:
            self.bar_anim = {}
            msg = tr("no_day") if self.mode == "day" else tr("no_week")
            if self.cat_filter is not None and self.all_items:
                msg = tr("cat_empty")
            c.create_text(w / 2, int(48 * s), text=msg, fill=str(p["muted"]), font=self.f_time)
            self.scroll_max = 0.0
            self.scroll_current = 0.0
            self.scroll_target = 0.0
            c.configure(scrollregion=(0, 0, w, h))
            return

        card_h = int(48 * s)
        step = int(54 * s)
        pad_x = int(12 * s)
        icon_size = max(20, int(24 * s))
        content_x = pad_x + icon_size + int(10 * s)

        bar_h = max(3, int(4 * s))
        time_w = self.f_time.measure("00:00:00") + int(10 * s)
        pct_w = self.f_pct.measure("100%") + int(8 * s)
        x0 = content_x
        x1 = w - pad_x - pct_w
        span = max(20, x1 - x0)

        for i, (dname, secs, exe, exes) in enumerate(self.items):
            y = i * step
            c.create_image(0, y, anchor="nw", image=self._card_image(w, card_h + 1))
            self.card_hitboxes.append((y, y + card_h, dname, exes))

            icon_img = self._get_icon(exe)
            c.create_image(pad_x + icon_size // 2, y + card_h // 2, image=icon_img)

            name = self._fit(dname, w - content_x - pad_x - time_w - int(16 * s)
- self._limit_room(exes))
            c.create_text(content_x, y + int(16 * s), anchor="w", text=name,
                          fill=str(p["fg"]), font=self.f_name)
            category = self._category_of(exes)
            if category:
                self._draw_badge(i, content_x + self.f_name.measure(name) + int(10 * s),
                                 y + int(16 * s), category)
            time_id = c.create_text(w - pad_x, y + int(16 * s), anchor="e",
                                    text=fmt_time(secs), fill=str(p["muted"]), font=self.f_time)

            by = y + int(34 * s)
            top = by - bar_h // 2
            bottom = top + bar_h
            c.create_rectangle(x0, top, x1, bottom, fill=str(p["track"]), width=0)
            target = self._ratio(secs)
            current = (0.0 if dname not in old else old[dname][0])
            if resized and not fresh:
                current = target
            anim[dname] = [current, target, current]  # зараз, ціль, старт
            px = self._bar_px(span, current)
            fill_id = c.create_rectangle(x0, top, x0 + px, bottom, fill=str(p["accent"]), width=0)
            pct_text = fmt_percent(secs, self.total)
            pct_id = c.create_text(w - pad_x, by, anchor="e", text=pct_text,
                                   fill=str(p["muted"]), font=self.f_pct)

            self.rows.append({
                "name": dname, "px": px,
                "secs": secs, "pct": pct_text,
                "time_id": time_id, "pct_id": pct_id, "fill_id": fill_id,
                "x0": x0, "top": top, "bottom": bottom, "span": span,
            })

        self.bar_anim = anim  # зниклі програми відкинуто
        self._start_bars()
        total_h = max(len(self.items) * step - int(6 * s), h)
        self.scroll_max = max(0.0, float(total_h - h))
        self.scroll_current = min(self.scroll_current, self.scroll_max)
        self.scroll_target = min(self.scroll_target, self.scroll_max)
        c.configure(scrollregion=(0, 0, w, total_h))
        if total_h > 0:
            c.yview_moveto(self.scroll_current / total_h)

    def _light_update(self) -> None:
        c = self.canvas
        changed = False
        for row, (_dname, secs, _exe, _exes) in zip(self.rows, self.items):
            if secs != row["secs"]:
                c.itemconfigure(row["time_id"], text=fmt_time(secs))
                row["secs"] = secs

            pct_text = fmt_percent(secs, self.total)
            if pct_text != row["pct"]:
                c.itemconfigure(row["pct_id"], text=pct_text)
                row["pct"] = pct_text

            state = self.bar_anim[row["name"]]
            target = self._ratio(secs)
            if target != state[1]:
                state[1] = target
                changed = True
        if changed:
            self._start_bars()

    # ---------- автооновлення ----------
    def _refresh_data(self) -> None:
        asig = file_signature(ALIASES_PATH)
        if asig != self.aliases_sig:
            self.aliases = load_aliases()
            self.aliases_sig = asig
            self.struct_sig = None

        esig = file_signature(EXCLUDED_PATH)
        if esig != self.excl_sig:
            self.user_excluded = load_user_excluded()
            self.excl_sig = esig
            self.file_sig = None
            self.struct_sig = None

        psig = file_signature(PATHS_PATH)
        if psig != self.paths_sig:
            self.paths_sig = psig
            changed = {k: v for k, v in read_paths().items() if self.app_paths.get(k) != v}
            if changed:
                self.app_paths.update(changed)
                names = {k.lower() for k in changed}
                for cache in (self.icon_cache, self.name_cache):
                    for exe in [e for e in cache if e.lower() in names]:
                        del cache[exe]
                self.struct_sig = None

        sig = file_signature(LOG_PATH)
        if sig != self.file_sig or self.data_version == 0:
            data = read_log(self.user_excluded)
            if data is not None:
                self.file_sig = sig
                if data != self.data or self.data_version == 0:
                    self.data = data
                    self.data_version += 1
        self._sync_options()
        stamp = (self.data_version, date.today(), frozenset(self.user_excluded))
        if stamp != self.view_stamp or self.struct_sig is None:
            self.view_stamp = stamp
            self._update_data_view()

    def _poll_tick_safe(self) -> None:
        now_wall = time.time()
        if now_wall - self._last_poll_wall < -CLOCK_DRIFT_LIMIT or now_wall - self._last_poll_wall > 5.0:
            self._schedule_poll(POLL_MS)

    def _tick(self) -> None:
        self._tick_after_id = None
        now_wall = time.time()
        drifted = (now_wall - self._last_tick_wall < -CLOCK_DRIFT_LIMIT)
        try:
            if drifted:
                self.options_stamp = None
                self.file_sig = None
            if self.root.state() not in ("withdrawn", "iconic"):
                self.tick_count += 1
                is_live = (self.mode == "day" and self.selected == "today") or (
                    self.mode == "week" and self.week_offset == 0
                )
                if is_live or drifted or self.tick_count % SLOW_EVERY == 0:
                    self._refresh_data()
        finally:
            if self.root.winfo_exists():
                self._schedule_tick(REFRESH_MS)

    def run(self) -> None:
        if "--tray" not in sys.argv:
            self.root.after(80, self.show_window)
        self.root.mainloop()


if __name__ == "__main__":
    try:
        if "--install-autostart" in sys.argv or "--remove-autostart" in sys.argv:
            set_autostart("--install-autostart" in sys.argv)
        elif not already_running():
            applog.session_start("ui")
            # only the instance that owns the mutex may consume the marker
            LANG = apply_install_language() or LANG
            try:
                ensure_tracker()
            except Exception:
                applog.log.exception("Could not start the tracker")
            App().run()
    except Exception:
        applog.log.critical("UI crashed", exc_info=True)
        raise
