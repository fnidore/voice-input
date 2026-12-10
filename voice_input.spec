# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置 — Voice Input（跨平台, CPU 版 torch, 不含模型权重）。

打包:  pyinstaller voice_input.spec
产物:
  Linux/Windows:  dist/voice-input/        (onedir)
  macOS:          dist/Voice Input.app     (.app bundle)

模型权重不打进包，首次运行从 ModelScope 下载到 ~/.cache/modelscope。
"""

import os
import runpy
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

datas = []
binaries = []
hiddenimports = []

# 修复 conda 环境下 pyexpat 的符号不匹配：系统旧版 libexpat 缺
# XML_SetAllocTrackerActivationThreshold，conda Python 的 pyexpat 需要它。
# 显式打包 conda 的 libexpat.so.1 并 insert(0) 以在去重中优先保留。
_conda_prefix = os.environ.get("CONDA_PREFIX", "")
if _conda_prefix:
    _libexpat = os.path.join(_conda_prefix, "lib", "libexpat.so.1")
    if os.path.exists(_libexpat):
        binaries.insert(0, (_libexpat, "."))

# funasr / modelscope 动态导入与数据文件极多，全量收集
for pkg in ("funasr", "modelscope", "sounddevice", "pynput", "pyperclip"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception as exc:  # 某个包收集失败不致命，打印后继续
        print(f"[spec] collect_all({pkg}) skipped: {exc}")

hiddenimports += collect_submodules("funasr")
hiddenimports += collect_submodules("transformers.models.qwen3_asr")
hiddenimports += ["sounddevice", "numpy", "core", "gui"]
# 常用词库的中文分词在本机读取 jieba 的默认词典。
datas += collect_data_files("jieba", includes=["dict.txt"])

# pynput 在 Linux 通过 python-xlib (Xlib) 访问 X11，属运行时动态导入，
# PyInstaller 静态分析抓不到，需显式收集，否则打包后报 No module named 'Xlib'
if sys.platform.startswith("linux"):
    hiddenimports += collect_submodules("Xlib")

a = Analysis(
    ["voice_input_gui.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    # 排除明显用不到的重型可选依赖，给体积瘦身
    excludes=["tkinter", "matplotlib", "tensorflow", "jax", "tensorboard"],
    noarchive=False,
)

pyz = PYZ(a.pure)

# 应用图标：Windows 用 .ico，macOS 用 .icns（Linux ELF 无图标，PyInstaller 忽略）
_icon = None
if sys.platform == "win32":
    _icon = "assets/icon.ico"
elif sys.platform == "darwin":
    _icon = "assets/icon.icns"

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="voice-input",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=_icon,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="voice-input",
)

# macOS 需要 .app bundle 才能双击运行、申请麦克风权限、作为托盘应用常驻。
if sys.platform == "darwin":
    # 从同一次构建使用的版本文件读取应用包元数据。
    version_file = os.path.join(SPECPATH, "core", "version.py")
    app_version = runpy.run_path(version_file)["__version__"]
    app = BUNDLE(
        coll,
        name="Voice Input.app",
        icon="assets/icon.icns",
        bundle_identifier="com.fnidore.voiceinput",
        info_plist={
            "CFBundleShortVersionString": app_version,
            "CFBundleVersion": app_version,
            # 录音权限说明（macOS 弹窗会显示这句话），缺失会被系统直接拒绝麦克风
            "NSMicrophoneUsageDescription": "Voice Input 需要使用麦克风录音以进行语音识别。",
            # 托盘/菜单栏应用：不在 Dock 显示图标、不抢焦点
            "LSUIElement": True,
            "NSHighResolutionCapable": True,
        },
    )
