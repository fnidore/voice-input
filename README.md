<p align="center">
  <img src="assets/icon.png" alt="Voice Input" width="150">
</p>

<h1 align="center">🎤 Voice Input · 全局语音输入</h1>

<p align="center">
  按住快捷键说话，松开就把识别结果打到当前光标位置 · 中英文混说、自动加标点<br>
  Qwen3-ASR / SenseVoice 本地推理 + PySide6 托盘 GUI · 主攻 Linux/X11
</p>

<p align="center">
  <img src="https://img.shields.io/badge/License-MIT-green.svg" alt="License: MIT">
  <img src="https://img.shields.io/badge/Python-3.10-blue.svg" alt="Python 3.10">
  <img src="https://img.shields.io/badge/Platform-Linux%20%7C%20Windows%20%7C%20macOS-orange.svg" alt="Platform Linux | Windows | macOS">
  <img src="https://img.shields.io/badge/PyTorch-%E2%89%A52.7%20cu128-ee4c2c.svg" alt="PyTorch >=2.7">
  <img src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg" alt="PRs welcome">
  <img src="https://img.shields.io/github/stars/fnidore/voice-input?style=social" alt="GitHub stars">
</p>

## ✨ 特性

- 🎤 **按住说话，松开即输入** —— push-to-talk，识别结果自动打到光标处
- 🌏 **多模型识别** —— Qwen3-ASR 1.7B 支持多语种与热词上下文，SenseVoice 保留为轻快模式
- ⚡ **本地 GPU 推理** —— RTX 5060 上，单条 5 秒样本热启动：Qwen3-ASR 约 0.24 秒，SenseVoice 约 0.06 秒；耗时随音频变化
- 🖥️ **系统托盘 GUI** —— 青绿色声波图标、侧栏导航、暖白 / 深色主题
- 💊 **录音胶囊浮窗** —— 聆听/识别/已粘贴实时状态，可按住拖到任意位置（自动记忆），不抢焦点
- 📝 **识别历史 + 热词增强** —— 专有名词识别更准
- 🚀 **开机自启 + 一键安装/卸载** —— `install.sh` / `uninstall.sh` 全自动

## 📸 界面预览

![设置窗口](docs/previews/settings-light.png)

[深色主题预览](docs/previews/settings-dark.png)

## 开发 / 测试环境（作者实测）

- AMD Ryzen AI 7 H 350 / 30GB RAM
- RTX 5060 Laptop 8GB（Blackwell, sm_120, 需要 PyTorch ≥ 2.7 + CUDA 12.8）
- Ubuntu 22.04, X11

> ✅ **Linux + X11** 是一等公民（托盘 / 全局热键 / 文字注入体验完整，依赖 xdotool/xclip）。
> 🧪 **Windows / macOS** 已提供原生安装包（CPU 版，跨平台支持目前为实验性，欢迎反馈）。Linux 下 **Wayland** 暂未适配。

## 项目结构

```
voice_input/
├── core/                  ← 业务核心（无 GUI 依赖）
│   ├── config.py          ← 配置 ~/.config/voice-input/config.json
│   ├── logger.py          ← 日志 ~/.local/share/voice-input/logs/
│   ├── audio.py           ← 录音 + 音量回调
│   ├── recognizer.py      ← 多模型入口与 FunASR 推理
│   ├── qwen_recognizer.py ← Qwen3-ASR 原生 Transformers 推理
│   ├── inject.py          ← 剪贴板粘贴（自动适配终端）
│   ├── hotkey.py          ← 全局快捷键
│   ├── history.py         ← 识别历史 ~/.local/share/voice-input/history.json
│   └── sound.py           ← 录音提示音（开始/结束 ding）
├── gui/                   ← PySide6 界面层
│   ├── icons.py           ← 动态生成三态托盘图标
│   ├── volume_meter.py    ← 实时音量条
│   ├── hotkey_capture.py  ← 自定义快捷键按钮
│   ├── settings_window.py ← 设置窗口（5 个 tab）
│   ├── tray_app.py        ← 托盘应用 + 状态机
│   └── autostart.py       ← systemd 自启管理
├── voice_input_gui.py     ← GUI 主入口（推荐）
├── main.py                ← CLI 入口（保留，无需 GUI 时用）
├── run_gui.sh             ← 启动 GUI
├── run.sh                 ← 启动 CLI（兼容老版本）
├── install_system_deps.sh ← 装 xdotool/xclip/portaudio
├── install_autostart.sh   ← 安装 systemd user service
└── setup_env.sh           ← 建 conda 环境 + 装 PyTorch/FunASR
```

## 安装

### 📦 方式一：下载原生安装包（推荐，开箱即用）

不用装 Python、不用配环境，到 [**Releases**](https://github.com/fnidore/voice-input/releases/latest) 下载对应平台的安装包即可：

| 平台 | 安装包 | 安装方式 |
|------|--------|----------|
| 🐧 Linux (X11) | `voice-input_*_amd64.deb` | `sudo dpkg -i voice-input_*.deb` |
| 🪟 Windows x64 | `voice-input-*-setup.exe` | 双击运行安装向导 |
| 🍎 macOS (Apple Silicon) | `voice-input-*.dmg` | 打开 dmg 拖入「应用程序」 |

> - 📥 首次运行会自动下载约 **1GB** 的 SenseVoice 模型（联网，存到 `~/.cache/modelscope`）。
> - 🧮 原生包内置 **CPU 版 PyTorch**；有 **N 卡**的用户在 设置 →「基础」→「⚡ 启用 GPU 加速」**一键下载 CUDA 运行时**（约 3GB，重启生效），无需源码安装。
> - 🍎 macOS 需在「系统设置 → 隐私与安全性 → 辅助功能 / 麦克风」授权后才能录音与模拟按键。
> - 🧪 Windows / macOS 包为跨平台支持，目前为实验性，遇到问题欢迎提 [Issue](https://github.com/fnidore/voice-input/issues) 反馈。

### 🛠️ 方式二：从源码安装（开发者）

#### 🐧 Linux (X11)

```bash
# 0) 克隆仓库
git clone https://github.com/fnidore/voice-input.git
cd voice-input

# 1) 系统依赖（一次性，要 sudo）
bash install_system_deps.sh

# 2) 建 conda 环境 + 装 PyTorch + FunASR + PySide6 （首次 10-20 分钟）
bash setup_env.sh

# 3) 启动 GUI
bash run_gui.sh
```

#### 🪟 Windows

```powershell
git clone https://github.com/fnidore/voice-input.git
cd voice-input
powershell -ExecutionPolicy Bypass -File install_windows.ps1
# 启动
.venv\Scripts\python voice_input_gui.py
```

#### 🍎 macOS

```bash
git clone https://github.com/fnidore/voice-input.git
cd voice-input
bash install_macos.sh
# 启动
.venv/bin/python voice_input_gui.py
```

> macOS 首次运行需在「系统设置 → 隐私与安全性 → 辅助功能」授权，pynput 才能模拟按键。

启动后会出现一个**麦克风图标**在系统托盘里：
- 灰色 = 待机
- 红色 = 录音中（按住 F4 时）
- 蓝色 = 识别中
- 红色 = 错误

**双击托盘图标** 打开设置窗口；**右键** 看菜单（暂停/重新加载模型/退出）。

## GUI 设置窗口（双击托盘）

5 个 Tab：

| Tab | 内容 |
|---|---|
| **基础** | 模型设备 (cuda:0/cpu)、**⚡ GPU 加速一键启用**（N 卡用户）、语言、输入方式、麦克风（带音量条测试按钮）、提示音、录音浮窗开关（含恢复默认位置）、开机自启；底栏显示版本与实际设备（如 `v0.3.5 · CUDA`） |
| **快捷键** | 自定义说话快捷键（点按钮捕获）、自定义粘贴键 |
| **热词** | 查看自动选用的热词，管理固定热词，搜索本机常用词 |
| **历史** | 最近 20 条识别结果，单击复制到剪贴板 |
| **日志** | 实时显示最后 200 行日志，方便排查 |

### 本机常用词

「设置 → 热词」默认开启自动收集和自动热词。Qwen3-ASR 和 Paraformer 中文在每次识别前自动加入最多 16 个常用词。手动添加的固定热词优先保留，同一个词只选一次。

- **打字**：Linux 下启动时和之后每分钟检查一次 Fcitx5 拼音／双拼的个人词库 `user.dict`。只读输入法已经保存的个人词条，更新时机会受输入法写盘时间影响。需要 `libime_pinyindict`，Ubuntu／Debian 对应软件包为 `libime-bin`。
- **语音**：第一次开启时补录现存识别历史，之后从每次语音输入成功的转写中提词。同一个词在一条转写里最多计一次，出现在至少两条转写里才单独显示为候选。
- **自动选词**：优先按语音次数挑词。输入法个人词库里的词说过一次也能入选，另外最多留 4 个位置给同步时发现的最新输入法新增词。
- **保存**：词条、来源、语音计数和输入法新增时间存于本机。关闭「自动收集」会停止更新词库。关闭「自动热词」后，识别只使用手动添加的热词。

## 🧠 模型切换与自定义

保存设置后，模型/设备变更会在当前录音或识别结束后自动加载，麦克风变更从下次录音生效。
暂停监听会结束并丢弃当前录音；正在识别时暂停，会取消尚未发出的文字输入。

设置 →「基础」→「识别模型」下拉，内置三个预设：

| 预设 | 适用 | 语言 | 热词 |
|------|------|------|------|
| **Qwen3-ASR 1.7B** | 准确率优先，建议 GPU | 多语种 / 自动检测 | 上下文提示 |
| **SenseVoice Small**（新配置默认）| 中英日韩粤多语种、带情感事件、快 | 可选多语种 | 不传入热词 |
| **Paraformer 中文**（SeACo）| 纯中文、标点干净、热词增强强 | 仅中文 | ✅ 强 |

**模型下载位置**：首次选用某模型时自动联网下载到 `~/.cache/modelscope/hub/models/`。Qwen3-ASR 约 4.1 GB，SenseVoice 约 1 GB；下载完成后可离线识别，录音不上传。

Qwen3-ASR 使用官方原生 Transformers 后端，Python 3.10 环境固定 `transformers==5.20.2`。本机短句实测峰值张量显存约 3.85 GiB，长录音需要更多显存，建议 8 GB 显卡。超过 25 秒的录音会均分成不超过 25 秒的片段，段落边界可能影响连续词识别。热词是提示，不能保证每次命中。详见 [本次升级和实测记录](docs/model-ui-upgrade-2026-11-02.md)。

**用自己的模型**：下拉选「自定义 FunASR 模型」，在输入框填其一：
- **ModelScope 模型 ID**（如 `iic/xxx`）—— 自动从 [modelscope.cn](https://modelscope.cn) 下载
- **本地模型目录绝对路径** —— 用已下载好的 FunASR 兼容模型（点「浏览…」选目录）

> FunASR 兼容模型可在 [ModelScope](https://modelscope.cn/models) 或 [HuggingFace](https://huggingface.co/models) 搜索下载。自定义模型按通用方式调用，多语种/热词参数可能不生效。

**GPU 加速**：原生安装包内置 CPU 版 PyTorch（`cuda:0` 自动回退 cpu）。有 N 卡时设置页会出现「⚡ 启用 GPU 加速」按钮：一键下载 CUDA 运行时（约 3GB，国内镜像 + 断点续传 + sha256 校验），下载完成**重启应用**即走 GPU——底栏显示 `· CUDA` 即生效。不要了点「删除运行时」可释放约 6GB 磁盘。

**中文热词输入**：打包版直接键盘输入中文受输入法插件限制，请从别处**复制后 Ctrl+V 粘贴**到热词框。

## 开机自启

打开 GUI 设置 → 基础 → 勾选「开机自启」→ 保存。

或者命令行：

```bash
# 启用自启 + 立即启动
bash install_autostart.sh

# 禁用
bash install_autostart.sh disable

# 完全卸载
bash install_autostart.sh remove

# 查状态
systemctl --user status voice-input.service

# 看日志
journalctl --user -u voice-input.service -f
```

## CLI 模式（不要 GUI 时用）

```bash
bash run.sh                          # 默认 F4 + cuda:0 + zh
bash run.sh --hotkey f9 --device cpu --language auto
bash run.sh --list-devices           # 列麦克风
bash run.sh --input-device 5         # 用 5 号麦克风
```

## 期望性能

| 模式 | RTF | 说 5 秒识别耗时 |
|---|---|---|
| RTX 5060 GPU | ~0.02 | ~0.1s |
| CPU (Ryzen H350) | ~0.1 | ~0.5s |

## ⚠️ 已知限制与说明

- **平台支持**：🐧 Linux/X11 是一等公民（功能完整、已真机验证）；🪟 Windows / 🍎 macOS 为跨平台支持，目前**实验性**，欢迎反馈。
- **中文键盘输入**：原生安装包（打包版）里，设置窗口文本框**直接用键盘打中文受输入法插件限制**（fcitx5/ibus 的 Qt6 插件难随包分发），请**复制后 Ctrl+V 粘贴**。⚠️ 这**只影响设置框输入**，不影响核心功能——语音识别出的中文照常输出到任意应用。
- **GPU 加速**：原生包内置 **CPU 版 PyTorch**（`cuda:0` 会自动回退 cpu）；N 卡用户在设置页「⚡ 启用 GPU 加速」一键下载 CUDA 运行时即可，无需源码安装。
- **模型下载**：首次运行/切换模型会联网从 ModelScope 下载（SenseVoice 约 1 GB，Qwen3-ASR 约 4.1 GB）到 `~/.cache/modelscope`。

## 常见坑

**1. GUI 启动看不到托盘图标？**
GNOME 默认不显示传统托盘，要装扩展：
```bash
sudo apt install gnome-shell-extension-appindicator
# 然后到 https://extensions.gnome.org/ 启用 AppIndicator 扩展，注销重登
```

**2. systemd 服务起来但没界面？**
service 文件里默认 `DISPLAY=:1`，如果你的 X server 不是 `:1`，改 service 或 GUI 设置里的环境。
```bash
echo $DISPLAY        # 看实际值
# 编辑 ~/.config/systemd/user/voice-input.service 的 Environment=DISPLAY=...
systemctl --user daemon-reload && systemctl --user restart voice-input.service
```

**3. 录音爆音 / 削顶**
设置 → 基础 → 测试 5 秒看音量条。如果一直撞红，命令行调音量：
```bash
pactl set-source-volume @DEFAULT_SOURCE@ 25%
```

**4. PyTorch CUDA: False**
RTX 5060 Blackwell sm_120，必须 CUDA 12.8 + PyTorch ≥2.7。重跑 `setup_env.sh`。

**5. 模型下载失败**
ModelScope 国内很快，关掉代理重试即可。

**6. 终端粘贴不出字**
默认对 Tabby/GNOME Terminal/Alacritty 等都做了识别。冷门终端可在设置 → 快捷键 → 「终端粘贴键」改成 `shift+Insert`。

## 数据/配置位置

| 路径 | 内容 |
|---|---|
| `~/.config/voice-input/config.json` | 用户配置 |
| `~/.local/share/voice-input/history.json` | 识别历史 |
| `~/.local/share/voice-input/vocabulary.json` | 本机常用词和语音计数 |
| `~/.local/share/voice-input/logs/voice-input.log` | 日志（滚动 5MB×5） |
| `~/.config/systemd/user/voice-input.service` | 自启 service 文件 |
| `~/.cache/modelscope/hub/models/iic/SenseVoiceSmall` | 模型权重 |

## 卸载

```bash
# 1. 关自启
bash install_autostart.sh remove

# 2. 退 GUI（右键托盘 → 退出）

# 3. 删数据（可选）
rm -rf ~/.config/voice-input ~/.local/share/voice-input

# 4. 删 conda 环境（可选）
conda env remove -n voice_input

# 5. 删项目目录
rm -rf voice-input
```

## ⭐ Star History

<a href="https://star-history.com/#fnidore/voice-input&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=fnidore/voice-input&type=Date&theme=dark" />
    <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=fnidore/voice-input&type=Date" />
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=fnidore/voice-input&type=Date" />
  </picture>
</a>

## 致谢

- [SenseVoice](https://github.com/FunAudioLLM/SenseVoice) / [FunASR](https://github.com/modelscope/FunASR) —— 语音识别模型
- [PySide6](https://doc.qt.io/qtforpython/) —— GUI 框架

## License

[MIT](./LICENSE) © 2026 fnidore

## 本地维护检查

2026-11-02 的问题修复、测试结果和未验证边界见 [项目检查记录](docs/maintenance-audit-2026-11-02.md)。

离线回归测试（不下载模型、不连接真实麦克风或桌面键盘）：

```bash
python -m pytest tests
```

测试环境需要 `pytest` 以及项目的 GUI/音频依赖；`tests/conftest.py` 会启用 Qt 离屏平台、pynput dummy 后端并隔离配置与缓存目录。
