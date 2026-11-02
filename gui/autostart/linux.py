"""Linux 开机自启后端：systemd user service。"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

SERVICE_NAME = "voice-input.service"


def _service_dir() -> Path:
    return Path.home() / ".config" / "systemd" / "user"


def _service_file() -> Path:
    return _service_dir() / SERVICE_NAME


def _service_unit_content() -> str:
    """生成 service 文件内容。打包版直接跑可执行自身，源码版跑 run_gui.sh。"""
    if getattr(sys, "frozen", False):
        # PyInstaller 打包：sys.executable 即 /opt/voice-input/voice-input
        exec_start = f'"{sys.executable}"'
    else:
        # 源码版：gui/autostart/linux.py -> 项目根 run_gui.sh
        project_dir = Path(__file__).resolve().parent.parent.parent
        exec_start = f'/bin/bash "{project_dir / "run_gui.sh"}"'
    return f"""[Unit]
Description=Voice Input (SenseVoice global voice dictation)
After=graphical-session.target sound.target
PartOf=graphical-session.target

[Service]
Type=simple
ExecStart={exec_start}
Restart=on-failure
RestartSec=5
# 让 GUI 能连上 X server
Environment=DISPLAY=:1
# 不限制 stdout/stderr，方便 journalctl 查看
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=default.target
"""


def _systemctl_user(*args) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["systemctl", "--user", *args],
        capture_output=True, text=True,
    )


def install_service() -> None:
    service_dir = _service_dir()
    service_dir.mkdir(parents=True, exist_ok=True)
    _service_file().write_text(_service_unit_content(), encoding="utf-8")
    r = _systemctl_user("daemon-reload")
    if r.returncode != 0:
        raise RuntimeError(f"daemon-reload failed: {r.stderr.strip()}")
    logger.info("service unit written: %s", _service_file())


def enable_service() -> None:
    install_service()
    # GUI 只改变下次登录的启动策略，不启动第二个实例。
    r = _systemctl_user("enable", SERVICE_NAME)
    if r.returncode != 0:
        raise RuntimeError(f"enable failed: {r.stderr.strip()}")
    logger.info("service enabled for next login")


def disable_service() -> None:
    # 当前应用可能就是该服务，禁用自启不能把自己停止。
    r = _systemctl_user("disable", SERVICE_NAME)
    if r.returncode != 0:
        # 服务没装也不算错
        if "does not exist" in r.stderr.lower() or "not loaded" in r.stderr.lower():
            return
        raise RuntimeError(f"disable failed: {r.stderr.strip()}")
    logger.info("service disabled")


def set_autostart(enabled: bool) -> None:
    if enabled:
        enable_service()
    else:
        disable_service()


def is_enabled() -> bool:
    r = _systemctl_user("is-enabled", SERVICE_NAME)
    return r.stdout.strip() == "enabled"
