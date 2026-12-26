# AL-LINK

A cross-platform desktop suite for recording your screen and mirroring or
controlling an Android phone.

For component architecture, communication flows, UI wireframes, and a
developer-oriented change guide, see [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md).

## Supported Systems

Linux recording supports desktops running an X11 session. It works with XFCE
and can record the full screen on other X11 desktop environments. Wayland and
macOS are not currently supported. Windows includes PC recording, the direct
phone mirror, keyboard/touch controls, cutout mode, and ADB/scrcpy phone tools.

## Install

On Debian/Ubuntu Linux, install the dependencies, clone the repository, enter
the cloned directory, and run the installer:

```bash
sudo apt update
sudo apt install git ffmpeg xdotool openssl python3 python3-tk python3-qrcode python3-gi python3-cairo \
  gir1.2-gtk-3.0 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
  gstreamer1.0-libav x11-xserver-utils
git clone https://github.com/al-nar/ADB_CAM.git
cd ADB_CAM
bash install.sh
```

On Linux, this source installer is run from the cloned project. The standalone
Linux mirror archive also includes an `install.sh`: extract the archive, open a
terminal in the extracted folder, and run `bash install.sh`.

For optional Android phone-camera streaming, install `adb` and `scrcpy` too
(`sudo apt install adb scrcpy` on Debian/Ubuntu).

### Direct Screen Mirroring (Android 10+)

This optional path does not use ADB. The Android companion APK is included in
the checkout; run `bash install.sh` to install the receiver and APK. Rebuild
the APK with `android/build-apk.sh` only when changing Android app source. Run
`alink mirror`; it prints setup QR codes for same-network and Tailscale
addresses, plus manual connection details and an APK download URL. Install
**AL-LINK**, scan a QR from Home and confirm, or enter the printed IP, port, and
PIN manually, then tap **Connect in standby**.
Use the mirror port (`28743`) in the app; standby pairing automatically uses
port `28745`.

To build a separate test install without updating the regular AL-LINK app, run
`bash android/build-test-apk.sh`. It creates `testapk.apk` with package ID
`org.camrec.directmirror.testapk` and app name **AL-LINK Test**. Install it
with `adb install testapk.apk` or open the APK on the phone. Android treats
this as a separate app; it does not replace or update **AL-LINK**.

The phone remains connected without sharing its display; tap **Start mirroring**
when you want to share, then approve Android's screen-capture prompt. On the
same Wi-Fi, use the local IP. For different networks,
install Tailscale on both devices and sign into the same private tailnet; use
the computer's printed `100.x` Tailscale IP. Traffic is encrypted by Tailscale,
which can relay through its DERP network if a direct path is unavailable. The
computer stays online; no phone hotspot is required. Keep `alink mirror`
running during the session.

On Linux, to browse and transfer shared phone files without ADB, tap **Choose
shared files folder** in the Android app and select a folder, then connect in
standby. Open **AL-LINK** and use its **Files & capture** tab, or run
`alink files`. The file browser
supports listing, download/upload, rename, delete, new folders, copy, and move.
The Linux command-line entry point is `alink`; existing `adb-cam` remains
available as a compatibility alias. Source installs also retain the old `cam`
alias.
Allow inbound TCP ports `28745` and `28747` from the phone; port `28747` is used
for file data. Android grants access only to the selected folder and its
contents. Android private app data and protected system files are not
accessible.
To send an APK from the computer without ADB, run `alink install /path/to/app.apk`
while the receiver is running and the
phone is connected in standby. Tap the install notification on the phone, or
open **Android Device Tools** and choose **Review APK sent from computer**.
Android still requires its per-app unknown-source permission and explicit
confirmation in the system installer; this command does not silently install
apps.

The Android app's **Apps** tab includes **Android device tools** for installing
an APK selected through Android's document picker, downloading the latest PC
build over the pinned TLS connection, launching visible apps, requesting
ordinary app uninstall through Android's confirmation screen, granting a shared
folder, opening the existing screen-sharing controls, and viewing basic device
diagnostics. App launch and uninstall lists are searchable; hide apps from the
AL-LINK list and restore them later with **Show hidden apps**. Hiding only
affects AL-LINK's list and does not change the phone launcher. APK installation
and uninstall remain subject to Android's
per-app install permission and system confirmation; protected/system apps
cannot be removed this way. Screen sharing uses Android's MediaProjection
approval. These app-level tools do not provide a shell, unrestricted system
logs, or Canta/Shizuku privileges.

Android Studio's built-in device selector and debugger still require an
authorized ADB connection (USB debugging or Wireless debugging). AL-LINK's
no-ADB connection cannot register as an Android Studio device. The optional
desktop ADB mode remains available for IDE discovery and debugging.

The Android app validates the PC address, port, and PIN. It remembers the
connection with Android Keystore encryption and reconnects after network drops,
app restarts, or phone reboots. Enter the PC PIN once; it is reused until you
choose **Forget saved PC**, which clears the saved pairing. **Disconnect**
only ends the current session; the saved address and PIN remain available for
the next **Connect**. Screen sharing is separate and Android may require
approval whenever sharing is started.

The Android app groups its controls into Home, Screen, Camera, Files, Apps, and
Power tabs. Existing phone-to-PC mirroring, phone-camera sharing, and shared
phone-file access remain available in their respective tabs. On Linux X11, Screen offers secure live
view, landscape full-screen, touch, navigation, and typing. Files can browse,
search, download, and upload within the PC home directory, create folders, and
delete PC files or folders (including their contents). Apps lists and launches
installed desktop apps, can request graceful closure of open windows, and can
uninstall supported package-managed Linux apps. Removing Debian packages,
system Flatpaks, or Snaps can prompt for authorization on the PC; manually
installed apps that are not package-managed cannot be uninstalled through this
control. PC file deletion and app uninstallation do not add an extra
confirmation dialog in AL-LINK. Power can lock, wake, or request a one-time phone unlock of a locked
Linux X11 session; Linux verifies the password. The password is sent only over
the pinned TLS connection, never saved by AL-LINK, and failed attempts are
rate-limited. Screen unlock requires the normal Linux authentication prompt.
For signing in after startup, AL-LINK can submit a username and password to
the normal LightDM X11 login screen from the phone. This requires an administrator
to install the separate, restricted boot service with
`sudo alink login-service install` after starting the desktop receiver once.
The phone must use the existing PC fingerprint and remote PIN, and the PC
firewall must allow inbound TCP port `28749` from the phone's network. The
service works only at the LightDM greeter, checks credentials through the normal
login screen, limits attempts, and does not store or log the entered credentials.
It does not show the greeter on the phone or support Wayland greeters or other
display managers.
Rerun the install command after updating AL-LINK. Check it with
`sudo alink login-service status`; remove it with
`sudo alink login-service uninstall`.
Power can also suspend, reboot, power off, and open a PC terminal running `passwd`; enter
the current and new password in that terminal if using an older phone app. The
phone's **Change password** flow asks for the current password, new password,
and confirmation in sequence, like `passwd`; it sends them over the pinned TLS
connection, and the PC runs `passwd` to verify the current password and apply
Linux password policy. The entries are cleared after submission and are not
saved. Unlock wakes the display and opens the lock-screen password prompt
before sending the password once.
Apps provides fixed system,
disk, network, and AL-LINK diagnostics; it does not accept arbitrary commands.
**Wake PC** wakes the display while the PC is running and sends a same-LAN
Wake-on-LAN magic packet if the PC remote service cannot be reached. AL-LINK
caches the PC's Wi-Fi wake details before **Sleep**, **Hibernate**, and
**Power off PC**, so you can try to power it on again from a full shutdown.
This only works if the PC firmware and Wi-Fi adapter support wake from that
power state, magic-packet wake is enabled for the active NetworkManager profile,
and the phone is on the same local network. Firmware may disable Wi-Fi wake
after full shutdown; some computers support wake from shutdown only over
Ethernet or a dedicated remote-management feature. Hibernation wake is also
firmware-dependent and is not guaranteed.
Wake packets do not travel over Tailscale by themselves; remote wake requires
an always-on device on the PC's LAN to relay them.

On Linux X11, the Screen tab provides a view-only live PC desktop monitor. Start the
AL-LINK mirror receiver, copy its printed SHA-256 TLS certificate fingerprint
into Screen, verify the SHA-256 fingerprint, and enter the PC remote PIN.
Both PC PINs persist across receiver restarts in owner-only config files.
Android encrypts saved PINs with Keystore. The PC screen is monitoring-only:
taps, keyboard input, and typing controls are not provided. Open **Full screen**
and use **Zoom in** to magnify the view; use **Fit screen** to reset. Switching
app tabs does not stop the PC live stream. Full-screen controls fade after a
few seconds; tap the image to show or hide them. Pinch to zoom and drag to pan
the image locally. These gestures never send input to the PC.
The Screen tab also provides PC volume increase/decrease controls through
PulseAudio/PipeWire (`pactl`) and PC screen brightness controls through X11
(`xrandr`). Brightness adjusts the display output in software; these controls
do not change a monitor's physical hardware brightness.
Uninstalling the Android app clears its saved connection and Keystore data.
On the PC, run `cam credentials` to print the existing PC addresses, standby
pairing PIN, remote PIN, and TLS fingerprint locally; no PINs are reset. Keep
that terminal output private. Scan the same-network or Tailscale setup QR from
Home with **Scan PC QR code** or use the phone camera to open AL-LINK and fill
the connection and remote-control details, or enter them manually:
the address, port, and pairing PIN on Home, then the remote PIN and short
five-letter PC code under Screen. You do not
need to enter the long SHA-256 hash for normal setup. The
five-letter code is a lookup label, not a cryptographic fingerprint. Its first
lookup uses the remote PIN over TLS before the full certificate fingerprint is
pinned for later requests during that app session. For stronger first-connection
verification, enter the full SHA-256 fingerprint instead. The QR includes both
PINs and the full TLS fingerprint; scan only a QR displayed by a PC you trust,
and keep it private. QR scanning uses Google Play services; if it is unavailable
on the phone, enter the details manually and continue using the five-letter
code.
The Home address field accepts a DNS name as well as an IPv4 address. With
Tailscale connected on both devices, `cam credentials` also prints the PC's
short Tailscale name and full MagicDNS name; use the short name first.
The Screen tab also has a one-time **Find PC location** action. It requests a
fix from the Linux GeoClue service only when tapped, displays coordinates and
reported accuracy, and does not track the PC in the background. Location
services, providers, and any required permission must be configured on the PC.
AL-LINK then asks Android's system geocoder to resolve the coordinates to an
address on the phone; the system geocoder may use its configured network provider.
The location result provides an **Open in Google Maps** button. It opens the
Google Maps app when installed, or the Google Maps website otherwise. Opening
the location sends its coordinates to Google. The address shows neighborhood,
district/county, locality, region, and country as separate fields when Android's
geocoder provides them; the PC coordinates and reported accuracy remain the
most direct location data.
The Files tab can browse and download regular files from the PC user's home folder
over the authenticated, pinned-TLS connection. It excludes hidden entries and
symbolic links and limits individual transfers to 2 GB. Search matches file and
folder names throughout the PC home folder (from one character), with
results limited to the first 1,000 matches and a bounded directory scan.
**Download** saves into the phone's `Downloads/CAM_REC` folder and verifies the
published file size.
**Send from phone** opens Android's file picker, then a separate PC folder picker
to choose the upload destination. Existing PC files are never overwritten;
refresh the folder listing after an upload.
The Camera tab can also show the PC webcam as a live, view-only preview. It uses
`/dev/video0` by default; set `CAMREC_PC_CAMERA_DEVICE` on the receiver to select
another V4L2 device. The stream shares the secure pinned-TLS connection on port
`28748`. Use **Full screen** for the same immersive, auto-hiding controls, pinch
zoom, drag-to-pan, and orientation behavior as the PC screen view. Use
**Zoom in** to crop the preview or **Fit to screen** to restore it.
This preview is separate from the phone-camera feed used by the PC recorder.
The Apps tab's Linux application list can be searched by app name or ID across
the PC's complete desktop-app catalog, including apps beyond the initial
500-entry display. Hide individual entries from the list and use **Show hidden
apps** to restore them; this only changes AL-LINK's list on this phone.
Password changes run `passwd` on the PC and require the current Linux password.
Lock, sleep, and reboot require confirmation.
Desktop GUI windows and the Android app show the small `@al-bert` brand mark at
the bottom-right corner.

For the Linux desktop recorder to use the phone camera without ADB, grant
Camera permission in the phone app and enable **desktop camera requests** before
connecting in standby. With `CAM_TAKEOVER=1`, the recorder automatically
selects the only available phone camera source; when both ADB and AL-LINK
connections are available, choose the source in the recorder dialog. The
phone opens a back camera stream only after the desktop requests it. Android
shows its camera privacy indicator and a persistent **Stop camera**
notification while streaming. The desktop receiver requires inbound TCP
`28746` for that stream. Stopping the recording also stops camera streaming.
The secure PC screen-control service uses TCP port `28748`; configure the
firewall to allow that port from the phone's network.
The recorder shows the device chooser on each start, even when only one phone
is connected. Set `AUTO_SELECT_SINGLE=1` to skip the chooser in that case.
The phone sends the largest supported camera preview up to 1280x720. Fullscreen
uses high-quality scaling, but scaling cannot restore detail that the phone
camera did not capture. Streaming keeps only the newest waiting frame and
bounds network buffering to reduce lag when the connection slows. The receiver
waits until FFmpeg has written a live frame to the virtual camera before
starting the preview; the recorder also verifies that the preview receives a
frame and retries startup if it does not.

#### Network and firewall setup

The phone must be able to reach the computer running the mirror receiver.
On the same LAN, use the computer's LAN address, not a VirtualBox NAT address
such as `10.0.2.15`. For a VM, configure a bridged or host-only adapter that
the phone can reach, then use that adapter's IPv4 address. The mirror uses
inbound TCP port `28743`, standby presence uses `28745`, the optional camera
stream uses `28746`, shared-file transfers use `28747`, secure PC screen control
uses `28748`, phone-microphone audio uses `28750`, and TCP port `28744` serves
the companion APK for download.

On Kali or another Debian-based Linux receiver, inspect the addresses and
routes with:

```bash
ip -4 addr
ip route
```

If UFW is active, allow the phone's LAN subnet to reach the receiver. Replace
`192.168.12.0/23` with your actual LAN subnet:

```bash
sudo ufw status verbose
sudo ufw allow from 192.168.12.0/23 to any port 28743 proto tcp
sudo ufw allow from 192.168.12.0/23 to any port 28745 proto tcp
sudo ufw allow from 192.168.12.0/23 to any port 28746 proto tcp
sudo ufw allow from 192.168.12.0/23 to any port 28747 proto tcp
sudo ufw allow from 192.168.12.0/23 to any port 28748 proto tcp
# Optional: permit phone-controlled LightDM startup login
sudo ufw allow from 192.168.12.0/23 to any port 28749 proto tcp
# Optional: permit phone-microphone recording
sudo ufw allow from 192.168.12.0/23 to any port 28750 proto tcp
# Optional: permit downloading the APK from the receiver
sudo ufw allow from 192.168.12.0/23 to any port 28744 proto tcp
```

Do not enable UFW remotely unless its rules allow your current SSH connection.
With the receiver running, confirm that it is listening and test reachability
from Kali with:

```bash
ss -lntp | grep -E ':(28743|28745|28747|28748|28749|28750)'
nc -vz PHONE_REACHABLE_COMPUTER_IP 28743
nc -vz PHONE_REACHABLE_COMPUTER_IP 28745
nc -vz PHONE_REACHABLE_COMPUTER_IP 28748
# Only if the startup-login service is installed
nc -vz PHONE_REACHABLE_COMPUTER_IP 28749
```

Port `28746` is opened by the Linux recorder only while an AL-LINK phone camera
stream is active; it will not appear in the listener check above beforehand.
Ports `28747` and `28748` are used for phone file transfers and secure PC
screen control, respectively. Port `28749` is used by the optional LightDM
startup-login service.

On Windows, run PowerShell as Administrator. Find the LAN interface name with
`Get-NetConnectionProfile`, then allow the mirror port only from the local
subnet on that interface. For a VM whose reachable adapter is named `Ethernet
3`, use:

```powershell
Get-NetConnectionProfile | Format-Table InterfaceAlias,NetworkCategory,IPv4Connectivity
New-NetFirewallRule -DisplayName "CAM_REC Phone Mirror TCP 28743" `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort 28743 `
  -RemoteAddress LocalSubnet -InterfaceAlias "Ethernet 3" -Profile Any
New-NetFirewallRule -DisplayName "CAM_REC Phone Standby TCP 28745" `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort 28745 `
  -RemoteAddress LocalSubnet -InterfaceAlias "Ethernet 3" -Profile Any
```

To allow the optional APK download endpoint too:

```powershell
New-NetFirewallRule -DisplayName "CAM_REC Phone Mirror APK TCP 28744" `
  -Direction Inbound -Action Allow -Protocol TCP -LocalPort 28744 `
  -RemoteAddress LocalSubnet -InterfaceAlias "Ethernet 3" -Profile Any
```

Change `Ethernet 3` to the reachable adapter name shown on your computer. Test
the Windows listeners from Kali with `nc -vz WINDOWS_LAN_IP 28743` and
`nc -vz WINDOWS_LAN_IP 28745`. If either fails, check that the receiver is
running, both devices use a reachable network, and the firewall rule is
enabled on the correct interface.

On Linux, if Tailscale is installed but not running, start and sign it in with:

```bash
sudo systemctl enable --now tailscaled
sudo tailscale up
```

Install the Tailscale app on Android and sign into that same tailnet. The
receiver prints the Tailscale IP once the daemon is active.

For IDE/device discovery, check `alink devices`. Android Studio uses the
machine's ADB server, so an authorized device listed there is available to it.
For a remote device, enable Android Wireless debugging, pair it while reachable
on the tailnet, then use `alink connect PHONE_TAILNET_IP:PORT`. The device may
need re-pairing when Android changes its debug port. PyCharm can run ADB
commands in its terminal, but does not provide Android Studio's device manager.

The mirror itself does not use ADB. Keep `alink mirror` running during the
session; press Ctrl+C to stop the receiver.

### Starting and stopping AL-LINK services

The mirror receiver can run as a desktop user service instead of staying tied
to a terminal. On Linux, run `alink service install` once from a desktop
terminal. It starts the receiver now and again at desktop login after reboot;
you can close the terminal. The phone's saved pairing reconnects automatically
using the persistent PIN. The PC must be logged into its desktop session for
the screen and mirror receiver to start. Use `alink service status` or
`alink service logs` to check it, `alink service stop` to stop it for this
session, and `alink service uninstall` to remove autostart. The saved PIN is
kept if the service is uninstalled. For temporary use, `alink mirror` still
runs in the terminal until Ctrl+C.

After updating the PC package, run `alink service restart`. The receiver
restarts without changing either saved PIN; the Android connection and live
PC screen retry automatically. No re-pairing is needed.

The Android connected-mode service reconnects after network drops, app restarts,
and phone reboots. Tap **Disconnect** to pause the connection while keeping its
saved pairing; tap **Connect** to resume it. Choose **Forget saved PC** to stop
the connection and erase the saved pairing.
Android force-stop and battery restrictions can still interrupt it. Screen
sharing starts only after **Start mirroring** and Android approval; the saved
pairing PIN is reused automatically for mirror connections and retries.

The Android **Camera** tab's PC recorder asks before starting. Choose the
connected phone camera, PC camera, or no camera overlay, then choose circle or
fullscreen layout. When stopping, choose **Stop and save**, **Discard**, or
**Keep recording**. Saving opens the file picker on the PC to choose the
destination.

Phone navigation and keyboard control use a separate Android Accessibility
service. Enable or disable **AL-LINK phone controls** in Android **Settings >
Accessibility** (the app's **Enable/Manage phone controls** button opens those
settings). This service is independent of screen sharing; disabling it does
not stop the video session.

For cross-network mirroring, the optional Tailscale daemon on Linux can be
managed with:

```bash
sudo systemctl status tailscaled
sudo systemctl start tailscaled
sudo systemctl stop tailscaled
```

`sudo systemctl enable --now tailscaled` also enables it at boot; use
`sudo systemctl disable --now tailscaled` to disable autostart and stop it.
Tailscale must also be running and signed in on the Android phone for a
tailnet connection.

The Android Debug Bridge server is separate and is not required for direct
screen mirroring. When needed, manage it with `adb start-server`,
`adb devices -l`, and `adb kill-server`. Do not stop it if Android Studio or
another ADB client is using it.

The desktop screen recorder runs its capture worker only while recording.
Control it with `record-toggle start`, `record-toggle pause`, and
`record-toggle stop`; the stop command saves the recording and exits the
worker. On Windows, use the same commands with `record-toggle.exe`. To install
the Android companion APK from a computer with an authorized USB/ADB
connection, run `adb install -r direct-mirror.apk`; open **AL-LINK** from the
phone's app launcher afterward.

On Linux, `record-toggle start` first asks which camera device/source to use,
then asks which phone camera when a choice is needed, then which microphone to
record, and finally whether the camera should appear as a circle or fullscreen.
The PC microphone remains the default. To use the paired Android phone's
microphone, select **AL-LINK phone microphone**, then open AL-LINK on the phone
and tap **Start phone microphone**. Grant Android microphone and notification
permissions when asked. The phone microphone works without screen mirroring
and only streams after you explicitly start it; its ongoing notification has a
**Stop sharing** control. The phone service waits for a PC recording before
opening the microphone, and returns to waiting when the recording ends. Stop
sharing from the phone notification when finished. Phone audio uses the paired
PC's network address and pairing PIN over TCP port `28750`; allow that inbound
port on the PC firewall. On a LAN, audio is not separately encrypted by
AL-LINK; use a trusted network or Tailscale for encrypted transport.

The companion supports Android 10 (API 29) and newer. It mirrors screen video
in a movable, resizable desktop window that fits the full phone display. Click
or drag on the video to tap or swipe; use Back, Home, and Recents in the viewer
toolbar. Click the phone display to open apps and interact as if using the
phone itself. To type, tap a text field in the mirrored display, then type
normally on the computer keyboard while the mirror window is focused;
characters, editing keys, Shift+Enter, and input-method composition go to
that field. Screenshot, MP4
recording, low/balanced/high bitrate, and confirmed clipboard copy are also
available. **Record mirror** saves the mirrored video without requiring ADB;
the real-time phone audio stream is not currently muxed into that recording.
Phone microphone and eligible app/media audio can also be streamed
to the computer's selected audio output; use **Tools > Audio sources** to mute
each source independently. Android
requires microphone permission for audio capture. Protected apps and apps that
opt out of playback capture are not captured, and cellular/VoIP call audio is
generally restricted by Android. The **DIRECT MIRROR** badge identifies this connection method;
**ADB tools** opens the ADB-oriented Controls panel for app launch, folder
browsing, and file transfer. Launching scrcpy from that panel uses scrcpy’s own
viewer and controls. Zoom with the toolbar buttons or Ctrl+plus/minus; Fit
restores the full screen. Backspace/Escape sends Back, Home sends Home, F11
toggles fullscreen, and the mouse wheel scrolls the phone at the pointer
position. A slim scrollbar on the right edge of the phone image also scrolls:
drag its thumb or click the track to move a page. It works in the normal
viewer, fullscreen, and cutout modes. The viewer reports frame rate,
resolution, orientation, battery, and whether phone controls are ready. It
confirms control delivery and explains when controls are disabled or no phone
text field is focused.
The mirror can pair and stream over Wi-Fi or Tailscale without ADB. **Tools >
Phone keys** adds phone Volume up, Volume down, and Lock screen actions;
Back, Home, and Recents remain in the toolbar.
For presenting, choose **Tools > Phone cutout overlay** or press F10. The
borderless, rounded phone display floats above other windows. Click to tap;
hold briefly, then drag to move the overlay. A quick left-drag or a right-drag
swipes the phone. Use the mouse wheel or slim scrollbar to scroll at the
pointer. Press F10 to restore the normal viewer. This keeps only the phone
image visible instead of the desktop viewer frame.

The Android app's **First-time setup** guide explains pairing, privacy, and
recovery. Enable **Phone controls** in Android Accessibility settings for taps,
swipes, navigation, and keyboard typing. This service can perform those
gestures and inspect the active window to locate a focused text field for
typing; the viewer receives control status and results, not the accessibility
tree. Screen video is shared separately after Android's explicit approval.
Android still requires the separate,
per-session screen-sharing approval. The persistent Android notification has
a Stop action. Closing or swiping away the setup Activity does not stop the
foreground mirror service. While mirroring, AL-LINK holds CPU and Wi-Fi wake
locks so streaming can continue with the display locked; this uses battery.
For long sessions, allow AL-LINK background activity/autostart and set its
battery use to Unrestricted if your phone provides those settings. The optional
**Keep phone screen awake** keeps the display on and uses more power. Android
encrypts saved pairing PINs with Keystore. If network drops, it retries with
the same PIN; the PC receiver must be running. Reboot restores standby, but
screen sharing always needs fresh Android approval.
The mirror captures the primary Android display. Audio capture is off by
default; enable **Stream phone microphone and app audio** before sharing to
send the phone microphone and eligible app/media playback to the computer.
Android may exclude protected content, apps that opt out, and cellular/VoIP
call audio. Audio is played through the computer's selected output device,
including a connected Bluetooth headset.

For ADB-based camera selection and file transfer over the tailnet, pair Android
Wireless debugging first, then run `alink connect PHONE_TAILNET_IP:PORT`.
`alink devices` lists authorized devices; Android Studio uses the same ADB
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

It removes AL-LINK's installed commands, scripts, desktop entry, and matching
XFCE shortcuts. It does not remove recordings, dependencies, or unrelated
shortcuts. You can then remove the cloned `ADB_CAM` directory if you no longer
need the source checkout.

On native Windows, install Python 3 and FFmpeg with `gdigrab` and `libx264`
support, then run `powershell -ExecutionPolicy Bypass -File .\install-windows.ps1`.
The source install adds the command-line controls; run `py
record-toggle-win.py` to open the recorder GUI or use `record-toggle start`,
`record-toggle pause`, and `record-toggle stop` in a terminal. This source
install provides PC screen recording only. For the complete Windows desktop
suite, including phone mirroring and ADB tools, use the installer below.

### Sharing desktop builds without the source checkout

The **Desktop builds** GitHub Actions workflow creates installable desktop
packages. In the repository's **Actions** tab, run **Desktop builds** and
download the `linux-installable` Debian package and `windows-installable`
setup executable from the completed workflow. Actions artifacts are available
to repository collaborators; download the installers yourself and share only
the installers with testers using a private file-sharing method. Do not grant
testers source-repository access to deliver an app. Keep the repository
private if its source must remain private.

On Debian/Ubuntu, install the Linux desktop suite `.deb`:

```bash
sudo apt install ./cam-rec-mirror_1.1.28_amd64.deb
```

This package includes one **AL-LINK** applications-menu icon for the combined
phone controls, file browser, recorder, and mirror receiver tools.
On XFCE, installation configures `Ctrl+Shift+R` to start recording when
installed from an XFCE terminal. If the shortcut could not be configured
during installation, open an XFCE terminal and run
`cam-rec-setup-shortcut`. You can always start recording with
`record-toggle start`. Open **AL-LINK** from the applications menu; use
**Open Phone Mirror receiver** to start the receiver and show its pairing QR.
The package does not install Tailscale or install the companion app onto a
connected phone.

On Windows, run `AL-LINK-Windows-Setup-x64.exe` and open the single **AL-LINK**
Start menu/desktop icon. Its home window opens the phone mirror, phone tools,
and desktop recorder. The installer includes FFmpeg with `gdigrab` and
`libx264` support for PC screen capture, camera capture, and MP4 recording.
The installer includes ADB and scrcpy; authorize the phone before using
ADB-based actions. The **Phone Mirror** window displays a setup QR code. In
AL-LINK on Android, choose
**Scan QR** to connect using the selected PC address and automatically save
both phone-pairing and secure PC-remote details. Use the address selector in
the receiver window if the phone is on a different network interface. The QR
contains pairing credentials; keep it private. The window also displays all
detected IPv4 addresses, the mirror port (`28743`), standby port (`28745`),
pairing PIN, and secure PC-control connection details (port `28748`, remote
PIN, and fingerprint code). On computers
with multiple adapters, choose an APK download URL whose IP is reachable from
the phone, and enter that same reachable address; for VirtualBox, do not use
the NAT-only address.

For an offline connection with no router or internet, use the PC's Windows
Mobile Hotspot. In the Phone Mirror window, choose **Open Mobile Hotspot
settings** and turn on the hotspot; connect the phone to that Wi-Fi network in
Android Settings. Internet sharing is not required. Return to Phone Mirror,
choose **Refresh network addresses**, select the hotspot-side PC address, and
scan the displayed AL-LINK QR once. The phone remembers the PC pairing; after
the PC and phone are back on the hotspot, it reconnects without pairing again.
Windows may require the hotspot to be enabled again after a reboot. If the
address changes, refresh the receiver address and update the saved PC in AL-LINK.

The installer can start the **Phone Mirror receiver** minimized whenever your
Windows account signs in. This is a per-user startup option; Windows must
first sign in, and closing the mirror window stops the receiver. It does not
run before sign-in as a Windows service.

The installer selects a Windows Firewall task by default; accept its UAC
prompt to allow inbound TCP ports `28743`, `28745`, `28747`, and `28748` from
the local subnet and Tailscale range. Uncheck the task to skip the rule. The
installer removes its rule when AL-LINK is uninstalled. The Windows mirror also
starts the pinned-TLS PC remote receiver on port `28748` for PC screen/camera,
files, apps, windows, media, diagnostics, password changes, location,
Wake-on-LAN information, and supported power controls. Wake depends on adapter
and firmware support. Windows Location must be enabled for location lookup.
Password changes use Windows to verify the current account password; app
uninstallers and UAC prompts may need confirmation on
the PC. Windows protects sign-in with its secure desktop, so AL-LINK does not
submit passwords to unlock or sign in to Windows; those actions remain local.

The desktop installers package executables rather than readable `.py` files,
but compiled Python can still be inspected or decompiled. This is not a
guarantee of source confidentiality; use a private repository and share only
with trusted testers.

To uninstall on Windows, open **Settings > Apps > Installed apps**, select
**AL-LINK**, and choose **Uninstall**. This does not delete recordings or
FFmpeg.

For WSL, install a Linux distribution with WSLg, then inside that distribution
install the Linux dependencies and this repository:

```bash
sudo apt update
sudo apt install git ffmpeg python3 python3-tk python3-qrcode python3-gi python3-cairo \
  gir1.2-gtk-3.0 gir1.2-gstreamer-1.0 gstreamer1.0-plugins-base \
  gstreamer1.0-plugins-good gstreamer1.0-plugins-bad x11-xserver-utils
git clone https://github.com/al-nar/ADB_CAM.git
cd ADB_CAM
bash install.sh
```

WSL mode captures the Linux/X11 desktop surface, not the Windows desktop. Use
the native Windows install above to capture Windows screens.

Start a recording with `record-toggle start`. Use `record-toggle pause` to
pause or resume, and `record-toggle stop` to finish. Run `alink update` to
fetch the latest GitHub release; it prints `AL-LINK is up to date` when no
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
lock. AL-LINK does not ask for or send phone lock-screen credentials.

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
common package names when something is missing. Phone-camera features can use
Android Debug Bridge (`adb`) and `scrcpy`, an AL-LINK standby connection, or a
camera stream URL. The AL-LINK stream source
is supported by the Linux recorder and requires the Linux mirror receiver to
be running. In the phone app, grant Camera permission and enable **desktop
camera requests** before connecting in standby. With one available phone and
`CAM_TAKEOVER=1`, the recorder selects it automatically when recording starts.
Android displays its camera privacy indicator and an ongoing notification with
a **Stop camera** action while the stream is active; stopping the recording
also stops the stream. Camera capture can use `/dev/video0`; phone-camera
streaming to a virtual camera may require `v4l2loopback`. Some optional dialogs and desktop shortcuts use `zenity`,
`yad`, `xfconf-query`, and `xdotool`.

## Behavior and Disclaimer

AL-LINK is provided for educational, development, and other lawful purposes.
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
device, destination, and intended effect before confirming. AL-LINK does not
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

AL-LINK records the screen and audio on the local computer. It contains no Git
or GitHub integration and does not read Git credentials or push repository
contents. Optional phone-camera features use ADB, the explicitly enabled
AL-LINK phone stream, or a user-provided stream address.

Camera takeover is enabled by default (`CAM_TAKEOVER=1`): when needed, the
recorder may close local applications using the selected camera, force-stop
camera-using apps on an ADB-connected phone, and automatically start a
previously enabled AL-LINK phone camera stream. Android still requires the
phone user's Camera permission and explicit AL-LINK opt-in. Set
`CAM_TAKEOVER=0` to disable automatic takeover. Phone auto-rotation can be changed during recording and is
restored when recording stops; set `PHONE_AUTOROTATE=0` to disable that
behavior. Review the scripts before use and only record people or content
with appropriate permission.

This description is informational, not a guarantee about GitHub or any other
platform's automated review or account decisions. A README disclaimer cannot
make otherwise unlawful conduct lawful, eliminate liability, or prevent an
account restriction. Follow the platform's rules and review the contents of
anything before pushing it.