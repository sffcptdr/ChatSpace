#!/usr/bin/env python3

import sys
import os
import subprocess

# ========== 依赖自动检查与安装 ==========
def check_dependencies():
    # 如果是打包后的 exe，直接跳过检查
    if getattr(sys, 'frozen', False):
        return

    required = ["webview"]
    missing = []
    for pkg in required:
        try:
            __import__(pkg)
        except ImportError:
            missing.append(pkg)

    if missing:
        print(f"检测到缺失依赖: {', '.join(missing)}，正在自动安装...")
        try:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", *missing],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            print("依赖安装完成，正在重新启动程序...")
            os.execv(sys.executable, [sys.executable] + sys.argv)
        except Exception as e:
            sys.exit(f"自动安装依赖失败，请手动执行: pip install {' '.join(missing)}\n错误信息: {e}")

check_dependencies()
# =======================================

from pathlib import Path
import webview

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
    _ROOT = getattr(sys, "_MEIPASS", BASE_DIR)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    _ROOT = BASE_DIR

# 指向 client/web
CLIENT_WEB = os.path.join(_ROOT, "web")

def main():
    index = os.path.join(CLIENT_WEB, "index.html")
    if not os.path.isfile(index):
        sys.exit(f"找不到 {index}")
    
    webview.create_window(
        "聊天室客户端", Path(index).as_uri(),
        width=900, height=620, resizable=True)
    webview.start()

if __name__ == "__main__":
    main()