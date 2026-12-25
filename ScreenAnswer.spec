# -*- mode: python ; coding: utf-8 -*-
# Сборка ScreenAnswer.exe: один файл, без консоли, со значком и метаданными.
# Из пакета Qt выкидываем то, что программа не использует: переводы, лишние форматы
# картинок, SVG, запасные плагины экрана, программный OpenGL и сеть; из Pillow — все кодеки,
# кроме нужных для JPEG и PNG. UPX отключён — он усиливает ложные срабатывания
# антивирусов. Запуск: .\.venv\Scripts\python.exe -m PyInstaller ScreenAnswer.spec
import os

from PyInstaller.utils.hooks import collect_submodules

PROJ = SPECPATH
ASSETS = os.path.join(PROJ, "assets")

# Эти пять форматов Pillow сам загружает при первом сохранении, остальные программе не нужны.
FORMATS = {"Bmp", "Gif", "Jpeg", "Png", "Ppm"}
unused_formats = [
    name for name in collect_submodules("PIL")
    if name.endswith("ImagePlugin") and name.removeprefix("PIL.").removesuffix("ImagePlugin") not in FORMATS
]

a = Analysis(
    [os.path.join(PROJ, "main.py")],
    pathex=[PROJ],
    binaries=[], datas=[], hiddenimports=[],
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=[
        # Крупные модули стандартной библиотеки, которые программе не нужны.
        "tkinter", "unittest", "pydoc", "pdb", "doctest", "lib2to3",
        "test", "distutils", "setuptools", "pip",
        # Pillow: AVIF, WebP, шрифты и цветовые профили. Снимок сохраняется только в JPEG и PNG.
        *unused_formats, "PIL._avif", "PIL._webp", "PIL._imagingft", "PIL._imagingcms", "PIL._imagingtk",
        # Необязательные части библиотек: их импорт обёрнут в try/except или нужен другим системам.
        # _decimal и _wmi сюда не добавлять: без первого не работает PNG, без второго медленнее снимок.
        "multiprocessing", "concurrent.futures.process", "xml", "xmlrpc", "bz2", "lzma", "tarfile",
        "_pydecimal", "_pydatetime", "argparse", "asyncio.unix_events", "anyio._backends._trio",
        "mss.linux", "mss.darwin", "httpx._main",
    ],
    noarchive=False,
    optimize=2,  # убирает docstring и assert (в коде программы load-bearing assert нет)
)


def keep(dest: str) -> bool:
    d = dest.replace("\\", "/").lower()
    if "/translations/" in d or d.startswith("pyqt6/qt6/translations"):
        return False  # у программы свои русские строки
    if "/imageformats/" in d and not d.endswith("qico.dll"):
        return False  # иконки рисуются в коде, картинки из файлов не грузятся
    if d.endswith("qt6svg.dll") or "/iconengines/qsvgicon" in d:
        return False  # SVG не используется
    if "/platforms/qminimal" in d or "/platforms/qoffscreen" in d or "/platforms/qdirect2d" in d:
        return False  # запасные плагины экрана нужны только для тестов
    if d.endswith("opengl32sw.dll"):
        return False  # программный OpenGL на 20 МБ: обычные окна Qt рисуются без него
    if d.endswith("qt6network.dll"):
        return False  # нужен только плагину tuio из строки ниже
    if "/generic/" in d:
        return False  # плагины ввода вроде tuio
    return True


a.datas = TOC([t for t in a.datas if keep(t[0])])
a.binaries = TOC([t for t in a.binaries if keep(t[0])])

pyz = PYZ(a.pure)

exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="ScreenAnswer",
    debug=False, bootloader_ignore_signals=False,
    strip=False, upx=False, upx_exclude=[],
    runtime_tmpdir=None, console=False,
    disable_windowed_traceback=False, argv_emulation=False,
    target_arch=None, codesign_identity=None, entitlements_file=None,
    icon=os.path.join(ASSETS, "icon.ico"),
    version=os.path.join(ASSETS, "version.txt"),
)
