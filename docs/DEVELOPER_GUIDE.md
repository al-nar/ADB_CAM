# AL-LINK Developer Guide

This guide describes the current implementation: the main components, how
they communicate, the user-visible flows, and where to make changes. It is
intended to be read alongside the source; it is not a protocol specification
for third-party clients.

## 1. Product at a glance

AL-LINK consists of:

1. **Android companion app** — pairs with a computer, shares its screen when
   explicitly started, and exposes controls for the phone and PC.
2. **Linux desktop receiver and recorder** — receives a direct Android screen
   stream, opens a GTK/GStreamer mirror window, optionally streams phone media
   to desktop recording, and serves PC-control endpoints.
3. **Windows desktop companion** — provides a direct phone mirror, a pinned-TLS
   PC remote API, and a separate PC recording worker. Its recorder and remote
   implementations are distinct from the Linux shell/FFmpeg and X11 services.
4. **Optional integrations** — ADB/scrcpy camera capture, standalone phone
   microphone capture, and an administrator-installed LightDM login service.

The Android direct-mirror connection does **not** require ADB. ADB is an
optional, separate path used by desktop phone tools and scrcpy camera capture.
The Windows mirror shares the direct-mirror and standby entry ports, but its
Tk-based viewer and recording worker are separate implementations from the
Linux GTK/GStreamer receiver and X11 recorder.

## 2. System architecture

```mermaid
flowchart LR
    subgraph Android["Android companion"]
        UI["MainActivity\nHome · Screen · Camera · Files · Apps · Power"]
        Store["ConnectionStore\nAndroid Keystore + preferences"]
        Presence["PhonePresenceService\nstandby + heartbeat"]
        Mirror["MirrorService\nMediaProjection + AVC encoder"]
        Camera["CameraStreamService\nexplicit phone camera stream"]
        Audio["PhoneAudioService\nexplicit phone microphone stream"]
        Files["PhoneFileAccess\nselected shared folder"]
        Controls["PhoneControlService\nAccessibility actions"]
        Tools["AndroidToolsActivity\nAPK/app/device tools"]
        UI --> Store
        UI --> Presence
        UI --> Mirror
        UI --> Audio
        Presence --> Camera
        Presence --> Files
        UI --> Controls
        UI --> Tools
    end

    subgraph PC["Linux receiver"]
        Receiver["phone-mirror.py\npairing · presence · APK · file requests"]
        Viewer["mirror_viewer.py\nGTK + GStreamer"]
        Remote["pc_remote.py\npinned-TLS API :28748"]
        CamBridge["phone-camera-bridge.py\nV4L2 bridge :28746"]
        Recorder["record-toggle.sh\nX11 + FFmpeg + optional audio"]
        Login["pc_login_service.py\noptional root LightDM service :28749"]
        Receiver --> Viewer
        Receiver --> Remote
        Receiver --> CamBridge
        CamBridge --> Recorder
        Recorder -->|loopback control socket| Receiver
        Login -. shares pinned certificate and PIN .-> Remote
    end

    subgraph Windows["Windows desktop"]
        WinMirror["windows-phone-mirror.py\nTk mirror + standby"]
        WinRecorder["record-toggle-win.py\nlocal recorder worker"]
        WinMirror --> WinRecorder
    end

    Mirror -->|"TCP :28743 · paired AVC stream"| Receiver
    Mirror -->|"TCP :28743 · paired AVC stream"| WinMirror
    Presence <-->|"TCP :28745 · paired heartbeat/control"| Receiver
    Presence <-->|"TCP :28745 · paired heartbeat"| WinMirror
    Camera -->|"TCP :28746 · video while requested"| CamBridge
    Audio -->|"TCP :28750 · PCM while recording"| Recorder
    UI <-->|"HTTPS :28748 · PC controls and data"| Remote
    Login <-->|"HTTPS :28749 · startup login only"| UI
```

### Component responsibilities

| Component | Responsibility | Main source |
|---|---|---|
| Android UI and tab construction | Builds the six-tab app, validates input, starts/stops services, renders connection and operation status | `MainActivity.java` |
| Pairing persistence | Stores PC address/port and encrypted PINs; uses Android Keystore-backed encryption | `ConnectionStore.java` |
| Standby presence | Keeps a paired phone discoverable while screen mirroring is off; handles heartbeat, camera requests, recorder commands, and phone-file requests | `PhonePresenceService.java` |
| Screen capture | Requests Android MediaProjection approval, encodes AVC, maintains the mirror socket, and reconnects after an established connection drops | `MirrorService.java` |
| Mirror window | Displays the encoded phone stream in a movable/resizable desktop GTK window and routes supported input/navigation | `mirror_viewer.py` |
| PC remote API | Provides authenticated, TLS-protected PC operations and streams screen/camera frames | `pc_remote.py` |
| Phone file access | Restricts file operations to the user-selected Android shared tree | `PhoneFileAccess.java` |
| PC app discovery and removal | Searches desktop entries; uninstall dispatches only to recognized Flatpak, Snap, or Debian package managers | `pc_remote.py`, `MainActivity.java`, `PcRemoteClient.java` |
| PC file operations | Lists, searches, downloads, uploads, creates folders, and deletes files/folders under the PC home directory | `pc_remote.py`, `MainActivity.java`, `PcRemoteClient.java` |
| Phone camera | Captures only after explicit app opt-in, permission, and a desktop camera request | `PhonePresenceService.java`, `CameraStreamService.java` |
| Standalone phone mic | Captures only after the user starts it; streams PCM to the running PC recorder | `PhoneAudioService.java`, `phone-audio.py` |
| Phone navigation and typing | Converts viewer input into accessibility actions on the phone | `PhoneControlService.java` |
| Startup-login service | Optional restricted privileged service for the LightDM greeter | `pc_login_service.py` |
| Linux recording UI and worker | Coordinates camera/audio/layout choices and launches FFmpeg capture | `record-toggle.sh`, `rec-*.py`, `circle-cam.py` |
| Windows recording | Starts and controls its own worker over a local token-authenticated socket | `record-toggle-win.py` |

`MainActivity` currently owns most Android tab layout and interaction wiring.
Prefer its established UI helpers and existing service/client boundaries when
adding app controls; move logic into a focused class when it has its own
lifecycle, transport, or permission requirements.

## 3. Android UI map and wireframes

The app is a native Android activity. Six tabs share the same activity shell;
each page scrolls independently inside the central page area.

```text
┌─────────────────────────────────────┐
│ AL-LINK                    ● status │
├─────────────────────────────────────┤
│ [Home] [Screen] [Camera] [Files]    │
│ [Apps] [Power]                      │
├─────────────────────────────────────┤
│                                     │
│       Selected tab content          │
│       Cards, actions, status         │
│       (vertically scrollable)        │
│                                     │
├─────────────────────────────────────┤
│   ⌂      ▣      ◉      ▱    ▦    ⏻  │
│  Home  Screen Camera Files Apps Power│
└─────────────────────────────────────┘
```

The navigation is an edge-to-edge full-width bottom bar with no horizontal
outer margin. Each of the six equally sized
targets stacks a thin outlined icon above its label; the active target uses a
rounded teal-to-blue pill with a dark icon and label, while inactive targets
remain muted on the dark bar.

### Home — pair and connect

```text
┌─ 01 · CONNECT ─────────────────────┐
│ PC address                         │
│ [ 192.168.x.x                    ] │
│ Port [28743]       PIN [______]    │
│ [Connect]       [Disconnect]       │
│ Connected in standby / reconnecting│
│ [Forget saved PC]                  │
└────────────────────────────────────┘
```

The main mirror port defaults to `28743`. Successful pairing is remembered
securely. Disconnect retains the pairing; **Forget saved PC** clears it.
Standby presence continues separately so the PC can see an opted-in phone while
screen sharing is stopped.

### Screen — mirror, navigate, and operate the PC

```text
┌─ PHONE MIRROR ─────────────────────┐
│ [Start mirroring] [Stop mirroring]  │
│ [phone screen / session status]    │
│                                    │
├─ PC SCREEN & CONTROLS ─────────────┤
│ [Start live PC screen] [Full screen]│
│ [image / reconnect status]          │
│ [Back] [Home] [Recents] [Type]      │
├─ PC LOCATION ──────────────────────┤
│ [Find PC location]                 │
│ Coordinates, accuracy, place       │
│ [Open in Google Maps]              │
└────────────────────────────────────┘
```

Screen sharing is an explicit action and Android's MediaProjection prompt is
required. PC remote-control fields use the separate PC remote PIN and
fingerprint. The location feature requests one fix; it is not background
tracking.

### Camera, Files, Apps, and Power

```text
Camera: [Start PC camera] [Full screen] [Zoom]
        [live preview / status]
        [desktop camera requests: enabled/disabled]

Files:  [PC home / breadcrumb]                    [item count]
        [Search PC files…] [Up] [+] [Refresh]
        [folder/file cards: icon, name, details, ⋮]
        [Send from phone]

Apps:   [Windows] [Installed] [Search Linux apps…] [Refresh]
        [app rows: icon, name, type, Open, ⋮]
        [PC diagnostics] [Android device tools]
        Search is performed against the full PC app catalog; initial results
        are bounded and searching retrieves matches beyond that first page.

Power:  [Wake] [Lock] [Suspend] [Reboot] [Power off]
        [Unlock / startup-login credentials]
        [status and confirmation]
```

The actual app may show additional controls based on connection state and
platform. File deletion and PC-app uninstall are available from each item's
overflow menu without an extra AL-LINK confirmation, as requested. OS package
authorization prompts may still appear on the PC.

### Desktop mirror and recording choice flow

The Linux mirror window has a compact toolbar above the phone image:

```text
┌ Back  Home  Recents  Fit  Fullscreen  −  +  DIRECT MIRROR  Tools ─┐
│                                                                   │
│                        phone image                                │
│                                                                   │
└───────────────────────────────────────────────────────────────────┘
```

Starting a Linux recording follows this decision sequence:

```text
Start recording
      │
      ▼
Choose camera source/device
  ├─ Phone source → choose phone camera if needed
  ├─ PC camera
  ├─ Network camera
  └─ No camera
      │
      ▼
Choose microphone
  ├─ PC microphone (default)
  └─ AL-LINK phone microphone
      │
      ▼
Choose camera presentation, when a camera is active
  ├─ Circle overlay
  └─ Fullscreen window
      │
      ▼
Countdown → capture → Stop / Save / Discard
```

The phone microphone choice starts the PC receiver first. The user must then
explicitly start phone microphone sharing in AL-LINK; Android permission and a
persistent foreground notification are required.

## 4. Important runtime flows

### 4.1 Pair and keep the phone in standby

1. Launch the Linux receiver with `adb-cam mirror` (or its installed shortcut).
2. `phone-mirror.py` loads or creates a six-digit pairing PIN and starts its
   mirror listener, standby listener, file transfer server, PC remote server,
   optional APK server, and local camera-control socket.
3. The receiver prints setup QR codes for available same-network and Tailscale
   addresses. Scanning one with the in-app scanner or the phone camera opens
   AL-LINK, fills in the address, mirror port, pairing PIN, remote PIN, and full
   TLS fingerprint, then starts the standby connection. In-app scanning uses Google
   Play services; manual entry remains supported on devices without it,
   including the five-letter fingerprint code.
4. The user can also run `cam credentials` to print recovery details and
   same-network/Tailscale QR codes. QR contents include both PINs and are
   sensitive; scan only a code shown by a trusted PC and keep it private.
5. `PhonePresenceService` connects to port `28745` with a separate
   `CAMREC-PRESENCE/1` handshake, then exchanges `PING`/`PONG` heartbeats.
6. On reconnection, the service uses bounded retry delays. It does not begin
   screen sharing just because standby is connected.

### 4.2 Start direct phone screen mirroring

1. The user taps **Start mirroring** and grants Android screen-capture
   permission.
2. `MirrorService` creates a virtual display and encodes AVC video (maximum
   dimension 1280).
3. The phone connects to the configured mirror port and sends the
   `CAMREC/1 <PIN>` pairing line.
4. The receiver validates the pairing, then forwards the encoded stream to
   `mirror_viewer.py`.
5. The viewer presents the phone image and routes supported navigation/touch
   and text input to the phone. The stream reconnects after an established
   connection drops; initial invalid pairing or unreachable receiver is shown
   as an error.
6. Stopping mirroring releases MediaProjection and notifies the receiver.

### 4.3 Use phone features while screen sharing is off

The standby connection is the control channel for features that do not need
the phone's display stream:

- The PC can issue an explicitly enabled camera request. `PhonePresenceService`
  checks the app's camera-request setting and camera permission before starting
  `CameraStreamService`.
- Phone shared-folder operations are requested over standby. Android asks the
  Storage Access Framework for user-selected access; `PhoneFileAccess`
  performs the operation within that granted tree.
- Recorder actions can be sent to a connected phone. The PC validates the
  action and starts the desktop recorder with a constrained source/layout
  choice.

### 4.4 PC screen, PC camera, files, apps, and power from Android

1. `PcRemoteClient` sends requests to `pc_remote.py` over HTTPS on port `28748`
   with the PC remote PIN.
2. The Android client pins the PC certificate fingerprint. A five-letter
   fingerprint alias can be resolved once using the remote PIN, after which
   the full certificate fingerprint is used for trust verification.
3. PC screen and PC camera streams are read as bounded frame records and
   decoded for display. Repeated polling is kept off the Android UI thread and
   retried with bounded backoff.
4. Other authenticated endpoints serve PC home file operations, app/window
   lists and actions, one-time location lookup, wake information, and
   explicitly confirmed power/login actions.
5. `pc_remote.py` validates paths and operation inputs before dispatching to
   the host. File browsing is constrained to the PC user's home directory;
   hidden paths and symlink escapes are excluded. Folder creation and deletion
   use the same path boundary; deleting a folder removes its contents, while
   the home directory itself cannot be deleted.
6. PC app removal accepts a discovered desktop-entry ID, resolves it back to
   the installed entry, and invokes a supported package manager without a
   shell. System-level removal uses `pkexec` and can require authorization on
   the PC; unmanaged applications are not removed by deleting arbitrary files.

### 4.5 Optional LightDM startup login

This is a distinct, administrator-installed service, not part of the ordinary
user-owned desktop receiver:

1. Admin installation provisions root-owned credential material and a
   restricted system service.
2. The phone connects to HTTPS port `28749` with the shared PC remote PIN and
   pinned certificate.
3. The service accepts login only while the local display manager is at the
   LightDM greeter, checks the session state, and submits credentials through
   the normal login flow.
4. Login attempts are rate-limited. Entered credentials are not persisted by
   AL-LINK. This path does not support Wayland greeters or other display
   managers.

## 5. Network and trust boundaries

| Port | Listener / role | Security notes |
|---:|---|---|
| `28743` | Direct mirror video and pairing | PIN-authenticated TCP; not TLS by itself |
| `28744` | Optional APK download HTTP server | APK distribution only; not a control endpoint |
| `28745` | Standby presence, heartbeat, camera/file/recorder messages | PIN-authenticated TCP; not TLS by itself |
| `28746` | Phone camera video stream | Opened by the Linux recorder while a phone-camera stream is active |
| `28747` | Shared-file data transfer | Separate transfer listener associated with the paired phone |
| `28748` | PC remote API and PC screen/camera streams | TLS 1.2+, remote PIN, certificate fingerprint pinning |
| `28749` | Optional LightDM startup-login service | TLS 1.2+, privileged service, rate-limited login |
| `28750` | Standalone phone microphone PCM stream | Pairing-PIN handshake; not separately encrypted |

Do not treat the PIN handshake on `28743`, `28745`, or `28750` as encryption.
Use a trusted LAN or Tailscale where transport confidentiality is required.
`28748` and `28749` use TLS with a pinned certificate. Firewall rules should
allow only the networks/devices that need access.

PC pairing PINs, remote PINs, certificate, and alias are stored under the
user's `cam-rec-mirror/remote` configuration directory with restrictive file
permissions. Android connection secrets are encrypted through the Android
Keystore-backed `ConnectionStore`. The LightDM service has separate root-owned
credentials and validates their ownership and permissions before serving.

## 6. Source map

```text
android/
  app/src/main/java/org/camrec/directmirror/
    MainActivity.java             app shell, tabs, user workflows
    ConnectionStore.java          encrypted connection and remote credentials
    PcRemoteClient.java           TLS client, API calls, frame/file transfers
    MirrorService.java            Android screen capture and direct mirror
    PhonePresenceService.java     standby heartbeat and phone requests
    PhoneFileAccess.java          Storage Access Framework operations
    CameraStreamService.java      explicitly requested phone camera stream
    PhoneAudioService.java        explicitly started phone microphone stream
    PhoneControlService.java      accessibility-based phone actions
    AndroidToolsActivity.java     APK/app/device tools
    ConnectionBootReceiver.java   persisted connection boot handling

phone-mirror.py                   Linux listener/service orchestration
mirror_viewer.py                  GTK/GStreamer direct-mirror window
pc_remote.py                      pinned-TLS PC API and screen/camera streams
pc_location.py                    GeoClue one-shot location integration
pc_login_service.py               optional root LightDM HTTPS service
phone-camera-bridge.py            standby phone camera -> V4L2 bridge
phone-audio.py                    authenticated phone PCM -> recorder FIFO
record-toggle.sh                  Linux X11/FFmpeg recording workflow
rec-*.py                           Linux recorder UI/helpers
circle-cam.py                     Linux camera overlay renderer
record-toggle-win.py              Windows recorder controller/worker
windows-phone-mirror.py           Windows phone mirror implementation
windows_pc_remote.py              Windows pinned-TLS PC remote API
install.sh                        Linux user-local source installation
install-windows.ps1               Windows installation
packaging/                         Linux/Windows package definitions
tests/                             focused Python behavior tests
```

``phone-mirror.py` imports `show_mirror` from the underscore-named
`mirror_viewer.py`. The hyphenated `mirror-viewer.py` is a compatibility
loader for older installations; add viewer behavior to the imported module,
not the loader.

## 7. Build, run, and test

### Android

```bash
cd android
./gradlew :app:assembleProductionDebug
```

To also refresh the repository APK and the user-local receiver APK when
installed:

```bash
./android/build-apk.sh
```

### Linux source install and receiver

```bash
bash install.sh
adb-cam mirror
```

The source installer places commands under `~/.local/bin` and receiver files
under `~/.local/share/cam-rec`. The receiver prints reachable addresses,
ports, and pairing information at startup; keep that output private.

### Focused tests

```bash
python3 tests/test_phone_audio_stream.py
python3 -m unittest discover -s tests -p 'test_pc_remote_apps.py'
python3 -m unittest discover -s tests -p 'test_pc_remote_files.py'
python3 -m unittest discover -s tests -p 'test_pc_login_service.py'
```

The tests cover phone-audio authentication/stream handling, PC file path and
listing/search behavior, and startup-login service validation. Keep tests
focused on externally observable behavior and include rejection cases for
invalid inputs and paths.

## 8. Change guide

### Add or change an Android tab control

1. Find the tab's construction in `MainActivity.onCreate`.
2. Reuse existing card, field, button, status, and layout helpers.
3. Keep network, blocking file work, and potentially slow geocoding off the UI
   thread; use the existing executor/client patterns.
4. Put operations with an independent Android permission or foreground
   lifecycle in the corresponding service instead of coupling their lifetime
   to a tab view.
5. Update the relevant status/error path and user-facing documentation.

### Add a PC remote operation

1. Add a narrowly scoped endpoint/handler in `pc_remote.py`.
2. Call it from `PcRemoteClient`; retain TLS fingerprint verification and the
   remote PIN header.
3. Validate request size, types, paths, and operation-specific bounds on the
   PC, even when the Android UI already validates them.
4. Return explicit error responses; do not convert failures into successful
   empty results.
5. Add focused tests, including malformed and unauthorized/path-escape cases.

### Add a phone standby operation

1. Define a bounded message in `PhonePresenceService` and validate its shape
   and identifiers before acting.
2. Keep the PC counterpart in `phone-mirror.py`'s presence handler and route
   requests to the associated phone/device.
3. Use request IDs for concurrent/asynchronous responses; keep file payloads
   on the separate transfer connection where the current protocol requires it.
4. For camera, microphone, MediaProjection, and other sensitive operations,
   require an explicit user choice, Android permission, visible foreground
   notification where applicable, and a clear stop path.

### Update generated or packaged deliverables

Build from source first, then update the package inputs using the existing
scripts in `packaging/`. Avoid editing generated content under `build/` as the
source of truth. The Linux user-local source install and the system-wide Debian
package are separate installation paths.

## 9. UI and implementation principles

- Keep standby pairing separate from screen sharing: connection status must
  not imply that screen capture is active.
- Preserve the user's explicit control over camera, microphone, screen capture,
  location, file access, and privileged login.
- Display actionable status and errors at the point where the user initiated
  the operation.
- Keep interaction sequences ordered: select the device/source first, then
  dependent camera or audio choices, then presentation/layout.
- Keep long-running networking, file transfer, encoding, and location work off
  UI threads; bound retries, input sizes, and searches.
- Preserve platform boundaries: Linux recording depends on X11; the Windows
  recorder is implemented separately; Android direct mirroring does not imply
  ADB availability.
- Update this guide and the user README when a protocol, permission, user flow,
  port, or installation path changes.
