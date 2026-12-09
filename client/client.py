import sys
import os
import subprocess

def check_dependencies():
    if getattr(sys, 'frozen', False):
        return

    required = {
        "pywebview": "webview"
    }
    
    missing = []
    for pkg, mod_name in required.items():
        try:
            __import__(mod_name)
        except ImportError:
            missing.append(pkg)

    if missing:
        print(f"检测到缺失依赖: {', '.join(missing)}，正在自动安装...")
        print("这可能需要几分钟，请耐心等待...")
        try:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "--only-binary", ":all:", *missing]
            )
            print("\n依赖安装完成！请手动重新运行程序。")
            input("按回车键退出...")
            sys.exit(0)
        except Exception as e:
            print(f"\n自动安装失败: {e}")
            print(f"请手动在终端执行: pip install {' '.join(missing)}")
            input("按回车键退出...")
            sys.exit(1)

check_dependencies()

from pathlib import Path
import webview

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
    _ROOT = getattr(sys, "_MEIPASS", BASE_DIR)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    _ROOT = BASE_DIR

CLIENT_WEB = os.path.join(_ROOT, "web")

def main():
    index = os.path.join(CLIENT_WEB, "index.html")
    if not os.path.isfile(index):
        sys.exit(f"找不到 {index}，请确保 web 目录完整。")
    
    webview.create_window(
        "聊天室客户端", Path(index).as_uri(),
        width=900, height=620, resizable=True)
    webview.start()

if __name__ == "__main__":
    main()