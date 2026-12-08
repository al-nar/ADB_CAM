# CAM_REC

A local Linux screen recorder with pause/resume, a save dialog, and optional
phone-camera input.

## Supported Systems

Linux recording supports desktops running an X11 session. It works with XFCE
and can record the full screen on other X11 desktop environments. Wayland and
macOS are not currently supported. Native Windows has a separate video-only
backend with a reduced feature set.

## Install

On Debian/Ubuntu Linux, install the dependencies, clone the repository, enter
the cloned directory, and run the installer:

```bash
sudo apt update
sudo apt install git ffmpeg python3 python3-tk python3-gi python3-cairo \
  gir1.2-gtk-3.0 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good gstreamer1.0-libav x11-xserver-utils
git clone https://github.com/al-nar/ADB_CAM.git
cd ADB_CAM
bash install.sh
```

For optional Android phone-camera streaming, install `adb` and `scrcpy` too
(`sudo apt install adb scrcpy` on Debian/Ubuntu).

### Direct Screen Mirroring (Android 10+)

This optional path does not use ADB. The Android companion APK is included in
the checkout; run `bash install.sh` to install the receiver and APK. Rebuild
the APK with `android/build-apk.sh` only when changing Android app source. Turn
Run `adb-cam mirror`; it prints the computer IP address, receiver port, a
one-time six-digit PIN, and an APK download URL. Install **CAM_REC Direct
Mirror**, enter the printed IP, port, and PIN, then approve Android's screen
capture prompt. On the same Wi-Fi, use the local IP. For different networks,
install Tailscale on both devices and sign into the same private tailnet; use
the computer's printed `100.x` Tailscale IP. Traffic is encrypted by Tailscale,
which can relay through its DERP network if a direct path is unavailable. The
computer stays online; no phone hotspot is required. Keep `adb-cam mirror`
running during the session.

On Linux, if Tailscale is installed but not running, start and sign it in with:

```bash
sudo systemctl enable --now tailscaled
sudo tailscale up
```

Install the Tailscale app on Android and sign into that same tailnet. The
receiver prints the Tailscale IP once the daemon is active.

For IDE/device discovery, check `adb-cam devices`. Android Studio uses the
machine's ADB server, so an authorized device listed there is available to it.
For a remote device, enable Android Wireless debugging, pair it while reachable
on the tailnet, then use `adb-cam connect PHONE_TAILNET_IP:PORT`. The device may
need re-pairing when Android changes its debug port. PyCharm can run ADB
commands in its terminal, but does not provide Android Studio's device manager.

The mirror itself does not use ADB. Keep `adb-cam mirror` running during the
session; press Ctrl+C to stop the receiver.
press Ctrl+C to stop the receiver.

The companion supports Android 10 (API 29) and newer. It mirrors screen video
in a movable, resizable desktop window that fits the full phone display. Click
or drag on the video to tap or swipe; use Back, Home, and Recents in the viewer
toolbar. Click the phone display to open apps and interact as if using the
phone itself. To type, tap a text field in the mirrored display, then type
normally on the computer keyboard while the mirror window is focused;
characters, editing keys, Shift+Enter, and input-method composition go to
that field. Screenshot, MP4
recording, low/balanced/high bitrate, and confirmed clipboard copy are also
available. The **DIRECT MIRROR** badge identifies this connection method;
**ADB tools** opens the ADB-oriented Controls panel for app launch, folder
browsing, and file transfer. Launching scrcpy from that panel uses scrcpy’s own
viewer and controls. Zoom with the toolbar buttons or Ctrl+plus/minus; Fit
restores the full screen. Backspace/Escape sends Back, Home sends Home, F11
toggles fullscreen, and the mouse wheel scrolls the phone. The viewer reports
frame rate, resolution, orientation, battery, and whether phone controls are
ready. It confirms control delivery and explains when controls are disabled or
no phone text field is focused.

The Android app's **First-time setup** guide explains pairing, privacy, and
recovery. Enable **Phone controls** in Android Accessibility settings for taps,
swipes, navigation, and keyboard typing. This service can perform those
gestures and inspect the active window to locate a focused text field for
typing; the viewer receives control status and results, not the accessibility
tree. Screen video is shared separately after Android's explicit approval.
Android still requires the separate,
per-session screen-sharing approval. The persistent Android notification has
a Stop action. Closing or swiping away the setup Activity does not stop the
foreground mirror service. While mirroring, CAM_REC holds CPU and Wi-Fi wake
locks so streaming can continue with the display locked; this uses battery.
For long sessions, allow CAM_REC background activity/autostart and set its
battery use to Unrestricted if your phone provides those settings. The optional
**Keep phone screen awake** setting keeps the display on and uses significantly
more power. The phone app remembers the last computer address and port, but
does not save the temporary pairing PIN. If network connectivity drops, the
app retries the same receiver and pairing PIN; keep the receiver running to
resume with the same window and setup. Close the desktop mirror window or tap
**Stop** in Android's persistent notification to disconnect deliberately.
Android force-stop, reboot, explicit
screen-share revocation, or vendor battery management can end the session;
Android then requires a new user-approved screen-share session.
The mirror captures the primary Android display and video only. Audio capture
and secondary displays are not supported yet.

For ADB-based camera selection and file transfer over the tailnet, pair Android
Wireless debugging first, then run `adb-cam connect PHONE_TAILNET_IP:PORT`.
`adb-cam devices` lists authorized devices; Android Studio uses the same ADB
server. If remote ADB cannot reach the phone, mirroring still works through
Tailscale, but the ADB-dependent camera and file tools will not.

This installs the commands `record-toggle` and `record-toggleclear` in
`~/.local/bin` and the helper scripts in
`${XDG_DATA_HOME:-~/.local/share}/cam-rec`. If `~/.local/bin` is not on your
`PATH`, the installer prints the line to add to your shell startup file.

### Uninstall on Linux

Stop any active recording, then run the installed uninstaller:

```bash
"${XDG_DATA_HOME:-$HOME/.local/share}/cam-rec/uninstall.sh"
```

It removes CAM_REC's installed commands, scripts, desktop entry, and matching
XFCE shortcuts. It does not remove recordings, dependencies, or unrelated
shortcuts. You can then remove the cloned `ADB_CAM` directory if you no longer
need the source checkout.

On native Windows, install Python 3 and FFmpeg with `gdigrab` and `libx264`
support, then run `powershell -ExecutionPolicy Bypass -File .\install-windows.ps1`.
Open a new terminal and run `record-toggle start`, `record-toggle pause`, or
`record-toggle stop`. Windows mode records screen video only; it does not
include audio, phone-camera input, or Linux desktop hotkeys.

To uninstall on Windows, open **Settings > System > About > Advanced system
settings > Environment Variables**, remove `%LOCALAPPDATA%\CAM_REC` from your
user `Path`, then remove that folder. This does not delete recordings or
Python/FFmpeg.

For WSL, install a Linux distribution with WSLg, then inside that distribution
install the Linux dependencies and this repository:

```bash
sudo apt update
sudo apt install git ffmpeg python3 python3-tk python3-gi python3-cairo \
  gir1.2-gtk-3.0 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good x11-xserver-utils
git clone https://github.com/al-nar/ADB_CAM.git
cd ADB_CAM
bash install.sh
```

WSL mode captures the Linux/X11 desktop surface, not the Windows desktop. Use
the native Windows install above to capture Windows screens.

Start a recording with `record-toggle start`. Use `record-toggle pause` to
pause or resume, and `record-toggle stop` to finish. Run `adb-cam update` to
fetch the latest GitHub release; it prints `adb cam is up to date` when no
changes are available. Recordings default to
`~/Videos`; set `REC_OUT_DIR` to choose another output directory.

In XFCE, `Ctrl+Shift+R` starts recording whenever the app is installed. While
recording, `Ctrl+Shift+P` pauses/resumes, `Ctrl+Shift+S` stops, `Ctrl+Shift+O`
rotates the camera, `Ctrl+Shift+F` switches circle/fullscreen layout, and
`Ctrl+Shift+X` switches cameras. The application menu also provides Start,
Pause/Resume, Stop, Rotate Camera, and Switch Camera Layout actions.
Press `Ctrl+Shift+D` to open the visible controls panel. It provides buttons for
the recording and phone-camera preview actions, with a short description and
shortcut beside each one. The panel opens centered, uses 8 or 10 columns for
phone keys on wider displays, and keeps standard window controls for moving,
resizing, minimizing, and maximizing. On narrow displays it uses fewer columns
and scrolls vertically; use the scrollbar or mouse wheel to reach every
control. Phone controls are grouped into Dashboard, Keys & scrolling, Apps,
Files & capture, and Phone settings tabs. Choose the authorized phone from the
Selected phone menu; status and action results appear below the tabs.
To send individual Android key events, install `adb`, connect the phone over
USB, enable USB debugging, and approve the computer on the phone. Open the
panel and choose the authorized phone; each button sends one event only when
you click it. Available keys include Home (3), Back (4), Up (19), Down (20),
Power/lock (26), L (40), Menu (82), Notifications (83), Enter (66), volume
buttons, and other navigation keys. Scroll buttons send one visible swipe.
Power asks for confirmation because it can lock or wake the screen.
If the phone is locked, unlock it directly on the phone with its normal
PIN/password or biometrics, then press **Refresh phones**. The **Wake screen
(unlock on phone)** button can wake a sleeping display but does not bypass its
lock. CAM_REC does not ask for or send lock-screen credentials.

Phone actions include refreshing the phone-screen preview and tapping or
dragging on it to send a tap/swipe, scrolling, browsing phone and computer
folders in selectable lists, pulling or sending individual files or complete
folders, installing a selected local APK, opening apps, force-stopping or
uninstalling apps, taking a screenshot, and recording the phone screen (up to
180 seconds). In either file browser, double-click folders to navigate, or
select a file/folder and click **Select file or folder**. Pulling a phone folder
copies it into the chosen computer folder; sending a computer folder copies it
into the selected phone folder, including its contents.
Open, force-stop, and
uninstall use searchable app lists with friendly names rather than package
IDs. Open app includes system/preinstalled apps as well as user-installed
apps, and lists only apps Android reports as having a launcher screen. It
starts the selected launcher activity directly, avoiding background services
and packages that cannot be opened as apps. Use **Load name & icon** in an app
picker to read the installed app's label and launcher icon from its APK; this
requires the optional `aapt` utility and temporarily pulls that APK to the PC
while extracting metadata; the temporary APK is deleted immediately afterward.
Force-stop and uninstall remain limited to user-installed apps. App names are
inferred from Android package identifiers until their installed metadata is
loaded, so some may initially be approximate. Pin apps from the app picker;
favorites persist on this computer and can be launched from the Dashboard.
APK installation uses a local file picker and shows the app label when the
optional `aapt` utility is installed. In the file picker, open folders or type
a path in the Directory field to browse anywhere on the computer; choose **All
files** if the APK is not shown by the APK-only filter.

The Dashboard shows the selected phone's model, Android version, battery,
storage, and connection status. Phone settings include media-volume and
manual-brightness sliders; brightness may ask to turn off automatic
brightness. Quick Settings and the notification shade can be opened from the
PC, and **Launch scrcpy screen mirror** starts the installed `scrcpy` app for
live interactive mirroring. Other actions open Settings, a URL, a bare domain
(for example `google.com`), or a Google search for ordinary text; lock or wake
the screen; rotate the display; type text into the focused phone field; send
PC clipboard text after confirmation; reboot normally or into recovery after
confirmation; or show basic device information. Recovery mode leaves Android;
use the phone's hardware controls to return to normal startup, and do not choose
a factory reset or data wipe unless you intend to erase the phone. Rotation can
turn off automatic rotation, and brightness controls may switch the phone to
manual brightness after confirmation. Transfer progress, transfers,
screenshots, and recordings appear in the recent-files list, which can reopen
saved local files. Favorites and recent-file history are stored in
`~/.config/cam-rec/control-state.json`. Closing the panel asks before stopping
and saving a recording. File transfers and device actions run only when
clicked. These controls do not capture or log computer keystrokes.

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

CAM_REC is provided for educational, development, and other lawful purposes.
Use it only on computers, phones, accounts, networks, and recordings that you
own or are explicitly authorized to access and control. Obtain informed
permission from everyone whose voice, image, screen, or other personal
information may be captured, and follow applicable notice and consent
requirements. Do not use the software for covert surveillance, unauthorized
access, harassment, or to bypass another person's security or privacy choices.

The visible Android controls send selected ADB commands only after a user
chooses a connected, authorized device and clicks an action. Installing,
uninstalling, force-stopping, or opening apps; sending text or clipboard
contents; transferring or opening files; changing device settings; rebooting;
and capturing the phone screen can alter or expose data. Check the selected
device, destination, and intended effect before confirming. CAM_REC does not
capture or log computer keystrokes.

You are responsible for complying with the laws and rules that apply where
you and affected people are located, including laws concerning computer
access, privacy, recording, personal data, and intellectual property.
Unauthorized access or recording may result in criminal or civil liability,
including fines, imprisonment, damages, or other penalties. The applicable
offenses, thresholds, and penalties vary by jurisdiction and circumstances;
this notice does not identify a particular statute or predict a penalty.
Consult a qualified local lawyer for advice about a specific use.

The software is provided "as is," without warranties to the extent permitted
by law. To the extent permitted by applicable law, the authors and
contributors are not responsible for misuse, unauthorized access or
recording, data loss, device changes, or other consequences arising from use
of the software. Nothing in this notice excludes or limits liability where
such exclusion or limitation is prohibited by law. This disclaimer is not
legal advice and does not grant permission to access or record anything.

CAM_REC records the screen and audio on the local computer. It contains no Git
or GitHub integration and does not read Git credentials or push repository
contents. Optional phone-camera features connect to a phone using ADB or to a
user-provided stream address.

Camera takeover is enabled by default (`CAM_TAKEOVER=1`): when needed, the
recorder may close local applications using the selected camera, and may
force-stop camera-using apps on a connected phone. Set `CAM_TAKEOVER=0` to
disable takeover. Phone auto-rotation can be changed during recording and is
restored when recording stops; set `PHONE_AUTOROTATE=0` to disable that
behavior. Review the scripts before use and only record people or content
with appropriate permission.

This description is informational, not a guarantee about GitHub or any other
platform's automated review or account decisions. A README disclaimer cannot
make otherwise unlawful conduct lawful, eliminate liability, or prevent an
account restriction. Follow the platform's rules and review the contents of
anything before pushing it.