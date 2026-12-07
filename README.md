# CAM_REC

A local Linux screen recorder with pause/resume, a save dialog, and optional
phone-camera input.

## Supported Systems

Linux recording supports desktops running an X11 session. It works with XFCE
and can record the full screen on other X11 desktop environments. Wayland and
macOS are not currently supported. Native Windows has a separate video-only
backend with a reduced feature set.

## Install

Clone this repository, then run:

```bash
bash install.sh
```

This installs the commands `record-toggle` and `record-toggleclear` in
`~/.local/bin` and the helper scripts in
`${XDG_DATA_HOME:-~/.local/share}/cam-rec`. If `~/.local/bin` is not on your
`PATH`, the installer prints the line to add to your shell startup file.

On native Windows, install Python 3 and FFmpeg with `gdigrab` and `libx264`
support, then run `powershell -ExecutionPolicy Bypass -File .\install-windows.ps1`.
Open a new terminal and run `record-toggle start`, `record-toggle pause`, or
`record-toggle stop`. Windows mode records screen video only; it does not
include audio, phone-camera input, or Linux desktop hotkeys.

For WSL, install a Linux distribution with WSLg, then inside that distribution
install the Linux dependencies and this repository:

```bash
sudo apt update
sudo apt install ffmpeg python3-tk x11-xserver-utils
git clone https://github.com/al-nar/ADB_CAM.git
cd CAM_REC
bash install.sh
```

WSL mode captures the Linux/X11 desktop surface, not the Windows desktop. Use
the native Windows install above to capture Windows screens.

Start a recording with `record-toggle start`. Use `record-toggle pause` to
pause or resume, and `record-toggle stop` to finish. Recordings default to
`~/Videos`; set `REC_OUT_DIR` to choose another output directory.

In XFCE, `Ctrl+Shift+R` starts recording whenever the app is installed. While
recording, `Ctrl+Shift+P` pauses/resumes, `Ctrl+Shift+S` stops, `Ctrl+Shift+O`
rotates the camera, `Ctrl+Shift+F` switches circle/fullscreen layout, and
`Ctrl+Shift+X` switches cameras. The application menu also provides Start,
Pause/Resume, Stop, Rotate Camera, and Switch Camera Layout actions.

The recorder depends on `bash`, `python3` with Tkinter, `ffmpeg`, and a Linux
desktop session. FFmpeg must include its `x11grab` input and `libx264` encoder.
The circle and fullscreen camera windows also require PyGObject, GTK 3, and
GStreamer with V4L2 support. The installer checks these requirements and reports
common package names when something is missing. Phone-camera features additionally use Android Debug Bridge
(`adb`) and `scrcpy`, or a camera stream URL. Camera capture can use
`/dev/video0`; phone-camera streaming to a virtual camera may require
`v4l2loopback`. Some optional dialogs and desktop shortcuts use `zenity`,
`yad`, `xfconf-query`, and `xdotool`.

## Behavior and Disclaimer

This project records the screen and audio on the local computer. It contains
no Git or GitHub integration and does not read Git credentials or push
repository contents. Optional phone-camera features connect to a phone using
ADB or to a user-provided stream address.

Camera takeover is enabled by default (`CAM_TAKEOVER=1`): when needed, the
recorder may close local applications using the selected camera, and may
force-stop camera-using apps on a connected phone. Set `CAM_TAKEOVER=0` to
disable takeover. Phone auto-rotation can be changed during recording and is
restored when recording stops; set `PHONE_AUTOROTATE=0` to disable that
behavior. Review the scripts before use and only record people or content
with appropriate permission.

This description is informational, not a guarantee about GitHub or any other
platform's automated review or account decisions. A README disclaimer cannot
prevent an account restriction; follow the platform's rules and review the
contents of anything before pushing it.