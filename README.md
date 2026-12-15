# KOORUI MK104 Mastermind

Windows app for live RGB lighting on the KOORUI MK104 (USB 320F:505B, revision 1.04). It offers solid colors, breathing, directional waves, per-key reactions, and a Knight Rider effect with a numpad snake.

![KOORUI MK104 Mastermind showing the lighting modes and RGB color controls](docs/mastermind-screenshot.png)

## Windows download

[Download KOORUI MK104 Mastermind v1.0.1](https://github.com/b4shx0r/koorui_mk104_mastermind/releases/tag/v1.0.1)

SHA-256 for `KOORUI-MK104-Mastermind.exe` (v1.0.1):

```text
52086f75aa5948c88bd3949010c4d664993404b918e3c8b2d5a43999cc909178
```

To verify the download from PowerShell, run this in the folder containing the EXE and compare the result with the value above.

```powershell
Get-FileHash .\KOORUI-MK104-Mastermind.exe -Algorithm SHA256
```

## Setup

Install 64-bit Python 3.10 or later on Windows and make sure `python` and `pythonw` are on PATH. In this directory, install the dependencies locally.

```powershell
python -m pip install --target vendor -r requirements.txt
```

Connect the keyboard over USB and run **KOORUI MK104 Mastermind.cmd**. Closing or minimizing the window keeps the app in the system tray. Use the tray menu to quit, or **Settings** to choose a language and configure Windows startup.

Live effects run while the app is running and leave the keyboard's stored lighting intact. Local preferences are saved in `%LOCALAPPDATA%\MK104 RGB\settings.json`.

The live lighting protocol is documented in [OpenEVision's protocol notes](https://raw.githubusercontent.com/iefedev/OpenEVision/main/docs/PROTOCOL.md).
