# -*- mode: python ; coding: utf-8 -*-
# Сборка ScreenAnswer.exe: один файл, без консоли, со значком и метаданными.
# Из пакета Qt выкидываем то, что программа не использует: переводы, лишние форматы
# картинок, SVG и запасные плагины экрана. UPX отключён — он усиливает ложные срабатывания
# антивирусов. Запуск: .\.venv\Scripts\python.exe -m PyInstaller ScreenAnswer.spec
import os

PROJ = SPECPATH
ASSETS = os.path.join(PROJ, "assets")

a = Analysis(
    [os.path.join(PROJ, "main.py")],
    pathex=[PROJ],
    binaries=[], datas=[], hiddenimports=[],
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=[
        # Крупные модули стандартной библиотеки, которые программе не нужны.
        "tkinter", "unittest", "pydoc", "pdb", "doctest", "lib2to3",
        "test", "distutils", "setuptools", "pip",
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
