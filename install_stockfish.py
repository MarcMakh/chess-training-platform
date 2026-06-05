"""
install_stockfish.py — Downloads Stockfish automatically and saves the path to config.json.
Run once from your ChessTraining folder:  python install_stockfish.py
"""
import urllib.request
import zipfile
import json
import os
import sys
from pathlib import Path

STOCKFISH_URL = "https://github.com/official-stockfish/Stockfish/releases/latest/download/stockfish-windows-x86-64-avx2.zip"
INSTALL_DIR   = Path(os.environ.get("LOCALAPPDATA", "C:/engines")) / "ChessTraining" / "stockfish"
CONFIG_FILE   = Path(__file__).parent / "config.json"

def load_config():
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text())
        except Exception:
            pass
    return {}

def save_config(cfg):
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2))

def download_stockfish():
    print()
    print("=" * 55)
    print("  Stockfish Auto-Installer")
    print("=" * 55)

    INSTALL_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = INSTALL_DIR / "stockfish.zip"

    print(f"\n  Downloading Stockfish from GitHub...")
    print(f"  URL : {STOCKFISH_URL}")
    print(f"  Dest: {zip_path}")
    print()

    def progress(count, block_size, total_size):
        if total_size > 0:
            pct = min(100, int(count * block_size * 100 / total_size))
            bar = "█" * (pct // 2) + "░" * (50 - pct // 2)
            print(f"\r  [{bar}] {pct}%", end="", flush=True)

    try:
        urllib.request.urlretrieve(STOCKFISH_URL, zip_path, reporthook=progress)
    except Exception as e:
        print(f"\n\n  [ERROR] Download failed: {e}")
        print("  Please check your internet connection and try again.")
        sys.exit(1)

    print("\n\n  Extracting...")
    with zipfile.ZipFile(zip_path, "r") as z:
        # Find the .exe inside the zip
        exe_names = [n for n in z.namelist() if n.endswith(".exe") and "stockfish" in n.lower()]
        if not exe_names:
            print("  [ERROR] Could not find stockfish.exe inside the zip.")
            sys.exit(1)
        exe_name = exe_names[0]
        z.extract(exe_name, INSTALL_DIR)

    # Move exe to root of install dir
    extracted = INSTALL_DIR / exe_name
    final_exe  = INSTALL_DIR / "stockfish.exe"
    if not final_exe.exists():
        extracted.rename(final_exe)
    # Clean up nested folders and zip
    zip_path.unlink(missing_ok=True)
    for item in INSTALL_DIR.rglob("*"):
        if item.is_dir() and item != INSTALL_DIR:
            try:
                item.rmdir()
            except Exception:
                pass

    if not final_exe.exists():
        final_exe = INSTALL_DIR / exe_name  # use whatever path it extracted to

    print(f"  Installed to: {final_exe}")

    # Save to config.json
    cfg = load_config()
    cfg["stockfish_path"] = str(final_exe)
    save_config(cfg)
    print(f"  Saved to config.json ✓")

    print()
    print("=" * 55)
    print("  Done! You can now run: python ui_desktop.py")
    print("  or double-click run_desktop.bat")
    print("=" * 55)
    print()

if __name__ == "__main__":
    download_stockfish()
    input("  Press Enter to close...")
