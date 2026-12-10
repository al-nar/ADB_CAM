package org.camrec.directmirror;

import android.accessibilityservice.AccessibilityServiceInfo;
import android.Manifest;
import android.app.Activity;
import android.app.Dialog;
import android.content.ComponentName;
import android.content.Context;
import android.content.BroadcastReceiver;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.projection.MediaProjectionManager;
import android.net.Uri;
import android.os.Bundle;
import android.provider.Settings;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.TextView;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;

import java.util.ArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

import org.json.JSONObject;

public final class MainActivity extends Activity {
    private static final int REQUEST_CAPTURE = 4101;
    private static final int REQUEST_AUDIO_PERMISSION = 4102;
    private static final int REQUEST_CAMERA_PERMISSION = 4103;
    private static final int REQUEST_FILES_TREE = 4104;
    private static final int DEFAULT_MIRROR_PORT = 28743;
    static final String CAMERA_PREFERENCES = "camrec_camera";
    static final String CAMERA_REQUESTS_ENABLED = "camera_requests_enabled";
    private static final int BACKGROUND = Color.rgb(11, 17, 24);
    private static final int CARD = Color.rgb(18, 29, 39);
    private static final int FIELD = Color.rgb(10, 17, 23);
    private static final int TEXT = Color.rgb(237, 244, 246);
    private static final int MUTED = Color.rgb(158, 178, 188);
    private static final int ACCENT = Color.rgb(91, 224, 195);
    private static final int WARNING = Color.rgb(246, 190, 113);
    private static final long SESSION_REFRESH_MS = 500;
    private static final String[] TAB_LABELS = {
            "Home", "Screen", "Camera", "Files", "Apps", "Power"
    };

    private EditText hostInput;
    private EditText portInput;
    private EditText pinInput;
    private TextView status;
    private TextView statusIndicator;
    private TextView controlsStatus;
    private TextView sessionStatus;
    private Button enableControls;
    private Button connectButton;
    private Button disconnectButton;
    private Button cameraAccessButton;
    private Button phoneFilesButton;
    private TextView phoneFilesStatus;
    private final ArrayList<Button> recorderControlButtons = new ArrayList<>();
    private final ArrayList<View> tabPages = new ArrayList<>();
    private final ArrayList<TextView> tabButtons = new ArrayList<>();
    private FrameLayout pageHost;
    private int selectedTab;
    private TextView recorderControlStatus;
    private EditText pcFingerprintInput;
    private EditText pcRemotePinInput;
    private EditText pcTextInput;
    private ImageView pcScreenImage;
    private ImageView pcFullscreenImage;
    private float pcFullscreenZoom = 1.15f;
    private TextView pcScreenStatus;
    private TextView pcFullscreenStatus;
    private Button pcScreenButton;
    private Button pcFullscreenButton;
    private TextView pcPowerStatus;
    private EditText pcUnlockPasswordInput;
    private Button pcUnlockButton;
    private Button pcChangePasswordButton;
    private TextView pcAppsStatus;
    private LinearLayout pcAppsList;
    private Button pcAppsRefreshButton;
    private boolean pcAppsLoading;
    private TextView pcWindowsStatus;
    private LinearLayout pcWindowsList;
    private Button pcWindowsRefreshButton;
    private boolean pcWindowsLoading;
    private TextView pcDiagnosticsStatus;
    private volatile boolean pcScreenActive;
    private String pcRemoteSessionPin;
    private long pcScreenRetryDelayMs = 1200;
    private final AtomicBoolean pcScreenRequestActive = new AtomicBoolean();
    private final AtomicBoolean pcScreenHasFrame = new AtomicBoolean();
    private final ExecutorService pcRemoteExecutor = Executors.newFixedThreadPool(2);
    private final Runnable pcScreenRefresh = new Runnable() {
        @Override
        public void run() {
            if (!pcScreenActive || isFinishing() || isDestroyed()
                    || !pcScreenRequestActive.compareAndSet(false, true)) {
                return;
            }
            String host = hostInput.getText().toString().trim();
            String fingerprint = pcFingerprintInput.getText().toString().trim();
            String pin = currentPcSessionPin();
            pcRemoteExecutor.execute(() -> {
                Exception failure = null;
                try {
                    PcRemoteClient.streamScreen(
                            host, fingerprint, pin,
                            () -> pcScreenActive && !isFinishing(),
                            frame -> runOnUiThread(() -> {
                                if (pcScreenActive && !isFinishing()) {
                                    pcScreenImage.setImageBitmap(frame);
                                    if (pcFullscreenImage != null) {
                                        pcFullscreenImage.setImageBitmap(frame);
                                        applyPcFullscreenZoom(pcFullscreenImage);
                                    }
                                    pcScreenRetryDelayMs = 1200;
                                    pcFullscreenButton.setEnabled(true);
                                    if (pcScreenHasFrame.compareAndSet(false, true)) {
                                        setPcScreenMessage(
                                                "Secure live view · tap the screen to click",
                                                ACCENT
                                        );
                                        try {
                                            ConnectionStore.saveRemotePin(
                                                    MainActivity.this, pin
                                            );
                                        } catch (RuntimeException error) {
                                            setPcScreenMessage(
                                                    "Session works, but could not be saved.",
                                                    WARNING
                                            );
                                        }
                                        setStatus("Secure remote PC screen connected.", true);
                                        pcPowerStatus.setText(
                                                "Secure session ready for confirmed PC actions."
                                        );
                                        pcPowerStatus.setTextColor(ACCENT);
                                    }
                                    if (pcScreenStatus.getText().toString()
                                            .startsWith("Connection interrupted")) {
                                        setPcScreenMessage(
                                                "Secure live view reconnected · tap to click",
                                                ACCENT
                                        );
                                    }
                                }
                            })
                    );
                } catch (Exception error) {
                    failure = error;
                }
                Exception error = failure;
                runOnUiThread(() -> {
                    pcScreenRequestActive.set(false);
                    if (!pcScreenActive || isFinishing()) {
                        return;
                    }
                    if (error != null && PcRemoteClient.isRetryable(error)) {
                        long retryDelay = pcScreenRetryDelayMs;
                        pcScreenRetryDelayMs = Math.min(15000, pcScreenRetryDelayMs * 2);
                        setPcScreenMessage(
                                "Connection interrupted. Reconnecting automatically…",
                                WARNING
                        );
                        uiHandler.postDelayed(pcScreenRefresh, retryDelay);
                        return;
                    }
                    setPcScreenMessage(error == null
                            ? "PC screen stream ended. Tap Start to reconnect."
                            : PcRemoteClient.userMessage(error), WARNING);
                    pcScreenActive = false;
                    pcScreenButton.setText("Start live PC screen");
                    if (pcFullscreenButton != null) {
                        pcFullscreenButton.setEnabled(false);
                    }
                    if (error != null) {
                        setStatus(PcRemoteClient.userMessage(error), false);
                    }
                });
            });
        }
    };
    private Button startButton;
    private Button stopButton;
    private Button forgetConnectionButton;
    private TextView presenceStatus;
    private CheckBox keepAwake;
    private boolean capturePending;
    private int orientationBeforeFullscreen = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED;
    private final BroadcastReceiver manualDisconnectReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            stopPcScreen();
            boolean forgetRequested = intent.getBooleanExtra("forget_requested", false);
            boolean cleared = intent.getBooleanExtra("saved_data_cleared", false);
            if (forgetRequested) {
                pcRemoteSessionPin = null;
                if (pcRemotePinInput != null) {
                    pcRemotePinInput.setText("");
                }
            }
            setStatus(!forgetRequested
                    ? "Disconnected. Saved PC pairing is kept; tap Connect to reconnect."
                    : cleared
                            ? "Disconnected. Saved PC pairing forgotten."
                            : "Disconnected, but saved PC pairing could not be forgotten.",
                    !forgetRequested || cleared);
        }
    };
    private String pendingHost;
    private String pendingPin;
    private int pendingPort;
    private String displayedSessionState;
    private String displayedSessionMessage;
    private final Handler uiHandler = new Handler(Looper.getMainLooper());
    private final Runnable sessionRefresh = new Runnable() {
        @Override
        public void run() {
            if (!isFinishing()) {
                refreshSessionState();
                uiHandler.postDelayed(this, SESSION_REFRESH_MS);
            }
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(BACKGROUND);
        getWindow().setNavigationBarColor(BACKGROUND);
        getWindow().setStatusBarContrastEnforced(false);
        getWindow().setNavigationBarContrastEnforced(false);
        SharedPreferences saved = getPreferences(MODE_PRIVATE);
        ConnectionStore.Credentials remembered = null;
        ConnectionStore.Draft draft = null;
        ConnectionStore.RemoteDraft remoteDraft = new ConnectionStore.RemoteDraft("", "");
        String restoreError = null;
        try {
            remembered = ConnectionStore.load(this);
            draft = ConnectionStore.loadDraft(this);
        } catch (RuntimeException error) {
            restoreError = error.getMessage();
        }
        String initialHost = draft != null && !draft.host.isEmpty()
                ? draft.host : remembered == null ? "" : remembered.host;
        String initialPort = draft != null && !draft.port.isEmpty()
                ? draft.port
                : remembered == null
                        ? Integer.toString(DEFAULT_MIRROR_PORT)
                        : Integer.toString(remembered.port);
        String initialPin = draft != null && !draft.pin.isEmpty()
                ? draft.pin
                : remembered != null && initialHost.equals(remembered.host)
                        ? remembered.pin : "";
        try {
            pcRemoteSessionPin = ConnectionStore.loadRemotePin(this);
            remoteDraft = ConnectionStore.loadRemoteDraft(this);
        } catch (RuntimeException error) {
            restoreError = error.getMessage();
        }

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(BACKGROUND);
        addHeader(root);

        LinearLayout tabBar = new LinearLayout(this);
        tabBar.setOrientation(LinearLayout.HORIZONTAL);
        tabBar.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams tabBarParams = matchWrap();
        tabBarParams.topMargin = dp(8);
        tabBarParams.bottomMargin = dp(8);
        root.addView(tabBar, tabBarParams);

        pageHost = new FrameLayout(this);
        root.addView(pageHost, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ));
        LinearLayout homeContent = addTabPage();
        LinearLayout screenContent = addTabPage();
        LinearLayout cameraContent = addTabPage();
        LinearLayout filesContent = addTabPage();
        LinearLayout appsContent = addTabPage();
        LinearLayout powerContent = addTabPage();

        for (int i = 0; i < TAB_LABELS.length; i++) {
            final int tabIndex = i;
            TextView tab = text(TAB_LABELS[i], 10, MUTED, true);
            tab.setGravity(Gravity.CENTER);
            tab.setPadding(dp(2), dp(10), dp(2), dp(10));
            tab.setBackground(rounded(Color.TRANSPARENT, dp(14), Color.TRANSPARENT));
            tab.setOnClickListener(view -> selectTab(tabIndex));
            tabBar.addView(tab, new LinearLayout.LayoutParams(
                    0, dp(36), 1f
            ));
            tabButtons.add(tab);
        }
        selectTab(savedInstanceState == null
                ? saved.getInt("selected_tab", 0)
                : savedInstanceState.getInt("selected_tab", saved.getInt("selected_tab", 0)));

        LinearLayout content = homeContent;
        TextView heading = text("Your phone on desktop", 25, TEXT, true);
        heading.setPadding(0, dp(22), 0, dp(6));
        content.addView(heading, matchWrap());
        TextView intro = text("Phone, PC, and camera controls.", 14, MUTED, false);
        intro.setLineSpacing(dp(3), 1f);
        intro.setPadding(0, 0, 0, dp(18));
        content.addView(intro, matchWrap());

        LinearLayout connectionCard = addCard(content, "01  ·  CONNECT",
                "Enter the PIN once. Disconnect to pause; reconnect anytime without re-entering it.");
        hostInput = addField(connectionCard, "PC address",
                initialHost,
                android.text.InputType.TYPE_CLASS_TEXT
                        | android.text.InputType.TYPE_TEXT_VARIATION_URI);

        LinearLayout connectionRow = new LinearLayout(this);
        connectionRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams rowParams = matchWrap();
        rowParams.topMargin = dp(12);
        connectionCard.addView(connectionRow, rowParams);
        portInput = addField(connectionRow, "Port",
                initialPort,
                android.text.InputType.TYPE_CLASS_NUMBER, 1f);
        pinInput = addField(connectionRow, "PIN",
                initialPin,
                android.text.InputType.TYPE_CLASS_NUMBER, 1f);
        portInput.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_NEXT);
        pinInput.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_DONE);
        pinInput.setFilters(new android.text.InputFilter[]{
                new android.text.InputFilter.LengthFilter(6)
        });
        TextView pairingNote = text(
                "Enter the 6-digit PC PIN. Screen mirroring uses port 28743; standby pairing uses port 28745 automatically.",
                11, MUTED, false
        );
        pairingNote.setPadding(0, dp(5), 0, 0);
        connectionCard.addView(pairingNote, matchWrap());
        android.text.TextWatcher connectionDraftWatcher = new android.text.TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence value, int start, int count, int after) {}
            @Override
            public void onTextChanged(CharSequence value, int start, int before, int count) {
                saveConnectionDraft();
            }
            @Override
            public void afterTextChanged(android.text.Editable value) {}
        };
        hostInput.addTextChangedListener(connectionDraftWatcher);
        portInput.addTextChangedListener(connectionDraftWatcher);
        pinInput.addTextChangedListener(connectionDraftWatcher);
        LinearLayout presenceActions = new LinearLayout(this);
        presenceActions.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams presenceActionsParams = matchWrap();
        presenceActionsParams.topMargin = dp(12);
        connectionCard.addView(presenceActions, presenceActionsParams);
        connectButton = makeButton("Connect / reconnect", ACCENT, Color.rgb(7, 29, 32));
        presenceActions.addView(connectButton, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));
        disconnectButton = makeButton("Disconnect", Color.rgb(37, 49, 58), TEXT);
        LinearLayout.LayoutParams disconnectParams = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        );
        disconnectParams.leftMargin = dp(8);
        presenceActions.addView(disconnectButton, disconnectParams);
        connectButton.setOnClickListener(view -> connectInStandby());
        disconnectButton.setOnClickListener(view -> disconnectFromComputer());
        forgetConnectionButton = makeButton(
                "Forget saved PC", Color.rgb(37, 49, 58), WARNING
        );
        LinearLayout.LayoutParams forgetConnectionParams = matchWrap();
        forgetConnectionParams.topMargin = dp(8);
        connectionCard.addView(forgetConnectionButton, forgetConnectionParams);
        forgetConnectionButton.setOnClickListener(view -> confirmForgetComputer());
        presenceStatus = text(restoreError == null
                ? PhonePresenceService.getStatus()
                : "Saved connection unavailable: " + restoreError, 12, MUTED, false);
        presenceStatus.setPadding(0, dp(10), 0, 0);
        connectionCard.addView(presenceStatus, matchWrap());

        LinearLayout phoneCameraCard = addCard(cameraContent, "PHONE CAMERA",
                "Let the PC use your phone camera.");
        cameraAccessButton = makeButton("", Color.rgb(37, 49, 58), TEXT);
        cameraAccessButton.setOnClickListener(view -> toggleCameraRequests());
        phoneCameraCard.addView(cameraAccessButton, matchWrap());

        addCard(cameraContent, "PC CAMERA",
                "PC camera streaming is not available yet.");

        LinearLayout recorderCard = addCard(cameraContent, "PC RECORDER",
                "Choose a camera source and layout; confirm before recording or saving.");
        LinearLayout recordingActions = addActionRow(recorderCard);
        addRecorderActionButton(recordingActions, "Start", "start");
        addRecorderActionButton(recordingActions, "Pause / Resume", "pause");
        addRecorderActionButton(recordingActions, "Stop", "stop");
        LinearLayout cameraActions = addActionRow(recorderCard);
        addRecorderActionButton(cameraActions, "Rotate", "rotate");
        addRecorderActionButton(cameraActions, "Layout", "layout");
        addRecorderActionButton(cameraActions, "Switch camera", "switch");
        LinearLayout zoomActions = addActionRow(recorderCard);
        addRecorderActionButton(zoomActions, "Zoom −", "zoom_out");
        addRecorderActionButton(zoomActions, "Zoom +", "zoom_in");
        addRecorderActionButton(zoomActions, "Reset zoom", "zoom_reset");
        recorderControlStatus = text("Connect in standby to use remote PC controls.",
                12, MUTED, false);
        recorderControlStatus.setPadding(0, dp(9), 0, 0);
        recorderCard.addView(recorderControlStatus, matchWrap());

        LinearLayout controlsCard = addCard(screenContent, "PHONE CONTROLS",
                "Use your PC to tap, navigate, and type.");
        controlsStatus = text("", 13, MUTED, false);
        controlsStatus.setPadding(0, dp(14), 0, dp(10));
        controlsCard.addView(controlsStatus, matchWrap());
        enableControls = makeButton("", CARD, TEXT);
        enableControls.setOnClickListener(view ->
                startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        controlsCard.addView(enableControls, matchWrap());

        LinearLayout sessionCard = addCard(screenContent, "PHONE SCREEN SHARING",
                "Approve screen sharing when you want to mirror.");
        TextView pairingPersistenceNote = text(
                "Enter the PC PIN once. CAM_REC saves it securely and reuses it until you choose Forget saved PC. "
                        + "Android may still ask you to approve screen sharing.",
                12, MUTED, false
        );
        pairingPersistenceNote.setPadding(0, 0, 0, dp(12));
        sessionCard.addView(pairingPersistenceNote, matchWrap());
        keepAwake = new CheckBox(this);
        keepAwake.setText("Keep screen awake");
        keepAwake.setTextColor(TEXT);
        keepAwake.setTextSize(14);
        keepAwake.setButtonTintList(new ColorStateList(
                new int[][]{new int[]{android.R.attr.state_checked}, new int[]{}},
                new int[]{ACCENT, MUTED}
        ));
        keepAwake.setChecked(saved.getBoolean("keep_awake", false));
        keepAwake.setOnCheckedChangeListener((button, checked) ->
                saved.edit().putBoolean("keep_awake", checked).apply());
        sessionCard.addView(keepAwake, matchWrap());
        TextView batteryNote = text(
                "Standby keeps a small background connection active. Screen sharing uses more battery.",
                12, MUTED, false
        );
        batteryNote.setPadding(dp(34), 0, 0, dp(14));
        sessionCard.addView(batteryNote, matchWrap());

        Button connectForMirroringButton = makeButton(
                "Connect / reconnect to PC", CARD, TEXT
        );
        LinearLayout.LayoutParams connectForMirroringParams = matchWrap();
        connectForMirroringParams.bottomMargin = dp(8);
        sessionCard.addView(connectForMirroringButton, connectForMirroringParams);
        connectForMirroringButton.setOnClickListener(view -> connectInStandby());
        startButton = makeButton("Start mirroring", ACCENT, Color.rgb(7, 29, 32));
        startButton.setOnClickListener(view -> requestScreenCapture());
        sessionCard.addView(startButton, matchWrap());
        stopButton = makeButton("Stop mirroring", Color.rgb(37, 49, 58), TEXT);
        LinearLayout.LayoutParams stopParams = matchWrap();
        stopParams.topMargin = dp(9);
        sessionCard.addView(stopButton, stopParams);
        stopButton.setOnClickListener(view -> stopMirroring());
        sessionStatus = text("", 12, MUTED, false);
        sessionStatus.setGravity(Gravity.CENTER);
        sessionStatus.setPadding(0, dp(12), 0, 0);
        sessionCard.addView(sessionStatus, matchWrap());

        LinearLayout pcScreenCard = addCard(screenContent, "REMOTE PC SCREEN",
                "Enter the PC session PIN once; CAM_REC remembers it securely for remote control.");
        pcFingerprintInput = addField(
                pcScreenCard, "PC TLS certificate fingerprint", "",
                android.text.InputType.TYPE_CLASS_TEXT
                        | android.text.InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
        );
        String savedFingerprint = getPreferences(MODE_PRIVATE)
                .getString("pc_tls_fingerprint", "");
        pcFingerprintInput.setText(remoteDraft.fingerprint.isEmpty()
                ? savedFingerprint : remoteDraft.fingerprint);
        pcRemotePinInput = addField(
                pcScreenCard, "PC remote PIN",
                remoteDraft.pin.isEmpty() && pcRemoteSessionPin != null
                        ? pcRemoteSessionPin : remoteDraft.pin,
                android.text.InputType.TYPE_CLASS_NUMBER
        );
        pcRemotePinInput.setFilters(new android.text.InputFilter[]{
                new android.text.InputFilter.LengthFilter(6)
        });
        android.text.TextWatcher remoteDraftWatcher = new android.text.TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence value, int start, int count, int after) {}
            @Override
            public void onTextChanged(CharSequence value, int start, int before, int count) {
                saveRemoteDraft();
            }
            @Override
            public void afterTextChanged(android.text.Editable value) {}
        };
        pcFingerprintInput.addTextChangedListener(remoteDraftWatcher);
        pcRemotePinInput.addTextChangedListener(remoteDraftWatcher);
        pcScreenStatus = text(
                pcRemoteSessionPin == null
                        ? "Verify the PC fingerprint and enter its session PIN once."
                        : "PC session PIN saved securely. Verify the fingerprint to connect.",
                12, MUTED, false
        );
        pcScreenStatus.setPadding(0, dp(8), 0, dp(8));
        pcScreenCard.addView(pcScreenStatus, matchWrap());
        pcScreenButton = makeButton("Start live PC screen", ACCENT, Color.rgb(7, 29, 32));
        pcScreenCard.addView(pcScreenButton, matchWrap());
        pcScreenButton.setOnClickListener(view -> togglePcScreen());
        pcFullscreenButton = makeButton("Full screen · landscape", CARD, TEXT);
        pcFullscreenButton.setEnabled(false);
        LinearLayout.LayoutParams fullscreenParams = matchWrap();
        fullscreenParams.topMargin = dp(8);
        pcScreenCard.addView(pcFullscreenButton, fullscreenParams);
        pcFullscreenButton.setOnClickListener(view -> showPcScreenFullscreen());
        pcScreenImage = new ImageView(this);
        pcScreenImage.setContentDescription("Live view of the paired PC screen");
        pcScreenImage.setAdjustViewBounds(true);
        pcScreenImage.setScaleType(ImageView.ScaleType.FIT_CENTER);
        pcScreenImage.setBackground(rounded(FIELD, dp(12), Color.rgb(43, 62, 73)));
        LinearLayout.LayoutParams screenImageParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(240)
        );
        screenImageParams.topMargin = dp(10);
        pcScreenCard.addView(pcScreenImage, screenImageParams);
        pcScreenImage.setOnTouchListener((view, event) -> {
            if (event.getAction() == android.view.MotionEvent.ACTION_UP) {
                sendPcScreenClick(event.getX(), event.getY());
            }
            return true;
        });
        LinearLayout keyboardRow = addActionRow(pcScreenCard);
        addPcKeyButton(keyboardRow, "Enter", "ENTER");
        addPcKeyButton(keyboardRow, "Tab", "TAB");
        addPcKeyButton(keyboardRow, "Esc", "ESCAPE");
        LinearLayout arrowRow = addActionRow(pcScreenCard);
        addPcKeyButton(arrowRow, "↑", "UP");
        addPcKeyButton(arrowRow, "↓", "DOWN");
        addPcKeyButton(arrowRow, "←", "LEFT");
        addPcKeyButton(arrowRow, "→", "RIGHT");
        pcTextInput = addField(
                pcScreenCard, "Type text on the PC (not saved)", "",
                android.text.InputType.TYPE_CLASS_TEXT
        );
        pcTextInput.setFilters(new android.text.InputFilter[]{
                new android.text.InputFilter.LengthFilter(500)
        });
        pcTextInput.setImeOptions(EditorInfo.IME_ACTION_SEND);
        pcTextInput.setOnEditorActionListener((field, actionId, event) -> {
            if (actionId == EditorInfo.IME_ACTION_SEND
                    || (event != null && event.getKeyCode() == android.view.KeyEvent.KEYCODE_ENTER
                    && event.getAction() == android.view.KeyEvent.ACTION_UP)) {
                sendPcText(pcTextInput);
                return true;
            }
            return false;
        });
        Button typeTextButton = makeButton("Send text", CARD, TEXT);
        pcScreenCard.addView(typeTextButton, matchWrap());
        typeTextButton.setOnClickListener(view -> sendPcText());
        Button openKeyboardButton = makeButton("Open keyboard", CARD, TEXT);
        LinearLayout.LayoutParams keyboardParams = matchWrap();
        keyboardParams.topMargin = dp(7);
        pcScreenCard.addView(openKeyboardButton, keyboardParams);
        openKeyboardButton.setOnClickListener(view -> {
            pcTextInput.requestFocus();
            InputMethodManager keyboard =
                    (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
            if (keyboard != null) {
                keyboard.showSoftInput(pcTextInput, InputMethodManager.SHOW_IMPLICIT);
            }
        });
        LinearLayout powerCard = addCard(powerContent, "PC POWER & ACCOUNT",
                "Lock, wake, or request a one-time phone unlock.");
        TextView powerSetupNote = text(
                "Password is sent only to a locked X11 screen; Linux verifies it. Never saved.",
                12, MUTED, false
        );
        powerSetupNote.setPadding(0, 0, 0, dp(5));
        powerCard.addView(powerSetupNote, matchWrap());
        pcUnlockPasswordInput = addField(
                powerCard,
                "Linux password (used once)",
                "",
                android.text.InputType.TYPE_CLASS_TEXT
                        | android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
        );
        pcUnlockPasswordInput.setSaveEnabled(false);
        pcUnlockPasswordInput.setImportantForAutofill(
                View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
        );
        pcUnlockPasswordInput.setFilters(new android.text.InputFilter[]{
                new android.text.InputFilter.LengthFilter(256)
        });
        pcUnlockButton = makeButton("Unlock PC once", CARD, ACCENT);
        powerCard.addView(pcUnlockButton, matchWrap());
        pcUnlockButton.setOnClickListener(view -> confirmPcUnlock());
        TextView passwordChangeNote = text(
                "Follow the Linux passwd sequence: current password, new password, then "
                        + "confirmation. Entries are sent once, then cleared.",
                11, MUTED, false
        );
        passwordChangeNote.setPadding(0, dp(4), 0, dp(5));
        powerCard.addView(passwordChangeNote, matchWrap());
        pcChangePasswordButton = makeButton("Change password", CARD, ACCENT);
        powerCard.addView(pcChangePasswordButton, matchWrap());
        pcChangePasswordButton.setOnClickListener(view -> beginPcPasswordChange());
        LinearLayout powerRowOne = addActionRow(powerCard);
        addPcPowerButton(powerRowOne, "Lock PC", "lock", true);
        addPcPowerButton(powerRowOne, "Sleep", "suspend", true);
        LinearLayout powerRowTwo = addActionRow(powerCard);
        addPcPowerButton(powerRowTwo, "Reboot", "reboot", true);
        pcPowerStatus = text("Connect the PC screen first.", 12, MUTED, false);
        pcPowerStatus.setPadding(0, dp(9), 0, 0);
        powerCard.addView(pcPowerStatus, matchWrap());
        LinearLayout wakeRow = addActionRow(powerCard);
        addPcPowerButton(wakeRow, "Wake / show sign-in", "wake", false);
        LinearLayout phoneFilesCard = addCard(filesContent, "PHONE FILE ACCESS",
                "Grant access to a shared phone folder so the PC can manage its files.");
        phoneFilesButton = makeButton("Choose shared files folder", CARD, TEXT);
        phoneFilesCard.addView(phoneFilesButton, matchWrap());
        phoneFilesButton.setOnClickListener(view -> chooseSharedFilesFolder());
        phoneFilesStatus = text("", 12, MUTED, false);
        phoneFilesStatus.setPadding(0, dp(7), 0, 0);
        phoneFilesStatus.setText(PhoneFileAccess.hasFolderAccess(this)
                ? "Shared folder access is ready for the PC."
                : "Choose a shared folder to grant access.");
        phoneFilesCard.addView(phoneFilesStatus, matchWrap());
        LinearLayout appCard = addCard(appsContent, "PC APPS & WINDOWS",
                "Open installed apps or close an open window.");
        TextView openWindowsHeading = text("OPEN WINDOWS", 11, ACCENT, true);
        openWindowsHeading.setPadding(0, dp(4), 0, dp(5));
        appCard.addView(openWindowsHeading, matchWrap());
        pcWindowsRefreshButton = makeButton("Refresh open windows", CARD, TEXT);
        appCard.addView(pcWindowsRefreshButton, matchWrap());
        pcWindowsRefreshButton.setOnClickListener(view -> refreshPcWindows());
        pcWindowsStatus = text("Connect to the PC to view open windows.", 12, MUTED, false);
        pcWindowsStatus.setPadding(0, dp(6), 0, dp(4));
        appCard.addView(pcWindowsStatus, matchWrap());
        pcWindowsList = new LinearLayout(this);
        pcWindowsList.setOrientation(LinearLayout.VERTICAL);
        appCard.addView(pcWindowsList, matchWrap());
        TextView installedAppsHeading = text("INSTALLED APPS", 11, ACCENT, true);
        installedAppsHeading.setPadding(0, dp(8), 0, dp(5));
        appCard.addView(installedAppsHeading, matchWrap());
        pcAppsRefreshButton = makeButton("Load installed apps", CARD, TEXT);
        appCard.addView(pcAppsRefreshButton, matchWrap());
        pcAppsRefreshButton.setOnClickListener(view -> refreshPcApps());
        pcAppsStatus = text("Connect the live PC screen to continue.", 12, MUTED, false);
        pcAppsStatus.setPadding(0, dp(8), 0, dp(5));
        appCard.addView(pcAppsStatus, matchWrap());
        pcAppsList = new LinearLayout(this);
        pcAppsList.setOrientation(LinearLayout.VERTICAL);
        appCard.addView(pcAppsList, matchWrap());
        TextView diagnosticsHeading = text("PC DIAGNOSTICS", 11, ACCENT, true);
        diagnosticsHeading.setPadding(0, dp(9), 0, dp(5));
        appCard.addView(diagnosticsHeading, matchWrap());
        LinearLayout diagnosticsRowOne = addActionRow(appCard);
        addPcDiagnosticButton(diagnosticsRowOne, "System info", "system_info");
        addPcDiagnosticButton(diagnosticsRowOne, "Disk space", "disk_space");
        LinearLayout diagnosticsRowTwo = addActionRow(appCard);
        addPcDiagnosticButton(diagnosticsRowTwo, "Network status", "network_status");
        addPcDiagnosticButton(diagnosticsRowTwo, "CAM_REC status", "camrec_status");
        pcDiagnosticsStatus = text("", 12, MUTED, false);
        pcDiagnosticsStatus.setTextIsSelectable(true);
        pcDiagnosticsStatus.setPadding(0, dp(7), 0, dp(3));
        appCard.addView(pcDiagnosticsStatus, matchWrap());
        addCard(filesContent, "PC FILES", "PC file access is not available yet.");
        addCard(homeContent, "PC PROMPTS",
                "PC prompts will appear here in a future update.");

        LinearLayout statusCard = new LinearLayout(this);
        statusCard.setGravity(Gravity.CENTER_VERTICAL);
        statusCard.setPadding(dp(8), dp(6), dp(8), dp(6));
        LinearLayout.LayoutParams statusParams = matchWrap();
        statusParams.leftMargin = dp(8);
        statusParams.rightMargin = dp(8);
        statusParams.topMargin = dp(3);
        statusParams.bottomMargin = dp(3);
        root.addView(statusCard, statusParams);
        statusIndicator = text("●", 13, MUTED, true);
        statusCard.addView(statusIndicator, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        status = text("Ready. This phone can remember your PC.", 13, MUTED, false);
        status.setPadding(dp(10), 0, 0, 0);
        statusCard.addView(status, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));

        Button setupGuide = makeButton("Setup & privacy guide", Color.TRANSPARENT, ACCENT);
        setupGuide.setOnClickListener(view -> showSetupGuide());
        LinearLayout.LayoutParams guideParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
        guideParams.topMargin = dp(8);
        homeContent.addView(setupGuide, guideParams);

        setContentView(root);
        IntentFilter disconnectFilter =
                new IntentFilter(PhonePresenceService.ACTION_MANUAL_DISCONNECT);
        if (android.os.Build.VERSION.SDK_INT >= 33) {
            registerReceiver(
                    manualDisconnectReceiver, disconnectFilter, Context.RECEIVER_NOT_EXPORTED
            );
        } else {
            registerReceiver(manualDisconnectReceiver, disconnectFilter);
        }
        if (savedInstanceState != null) {
            hostInput.setText(savedInstanceState.getString(
                    "home_host", hostInput.getText().toString()
            ));
            portInput.setText(savedInstanceState.getString(
                    "home_port", portInput.getText().toString()
            ));
            pcFingerprintInput.setText(savedInstanceState.getString(
                    "pc_fingerprint", pcFingerprintInput.getText().toString()
            ));
            capturePending = savedInstanceState.getBoolean("capture_pending", false);
            pendingHost = savedInstanceState.getString("pending_host");
            pendingPort = savedInstanceState.getInt("pending_port");
            pendingPin = savedInstanceState.getString("pending_pin");
            selectedTab = savedInstanceState.getInt("selected_tab", 0);
        }
        selectTab(selectedTab);
        refreshControlsState();
        refreshSessionState();
    }

    private void addHeader(LinearLayout parent) {
        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);
        parent.addView(header, matchWrap());

        TextView mark = text("CR", 15, Color.rgb(7, 29, 32), true);
        mark.setGravity(Gravity.CENTER);
        mark.setBackground(rounded(ACCENT, dp(13), Color.TRANSPARENT));
        header.addView(mark, new LinearLayout.LayoutParams(dp(42), dp(42)));

        LinearLayout brand = new LinearLayout(this);
        brand.setOrientation(LinearLayout.VERTICAL);
        brand.setPadding(dp(11), 0, 0, 0);
        header.addView(brand, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));
        brand.addView(text("CAM_REC", 15, TEXT, true), matchWrap());
        brand.addView(text("DIRECT MIRROR", 10, MUTED, true), matchWrap());

    }

    private LinearLayout addTabPage() {
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setClipToPadding(false);
        scroll.setVisibility(View.GONE);
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(10), dp(4), dp(10), dp(12));
        scroll.addView(content, new ScrollView.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        pageHost.addView(scroll, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ));
        tabPages.add(scroll);
        return content;
    }

    private void selectTab(int index) {
        if (index < 0 || index >= tabPages.size()) {
            index = 0;
        }
        selectedTab = index;
        getPreferences(MODE_PRIVATE).edit().putInt("selected_tab", index).apply();
        for (int i = 0; i < tabPages.size(); i++) {
            tabPages.get(i).setVisibility(i == index ? View.VISIBLE : View.GONE);
            TextView tab = tabButtons.get(i);
            boolean selected = i == index;
            tab.setTextColor(selected ? ACCENT : MUTED);
            tab.setBackground(rounded(
                    selected ? Color.rgb(27, 48, 53) : Color.TRANSPARENT,
                    dp(14), selected ? ACCENT : Color.TRANSPARENT
            ));
            tab.setSelected(selected);
        }
        if (index == 4 && !currentPcSessionPin().isEmpty()) {
            if (pcAppsList != null && pcAppsList.getChildCount() == 0 && !pcAppsLoading) {
                refreshPcApps();
            }
            if (pcWindowsList != null && pcWindowsList.getChildCount() == 0
                    && !pcWindowsLoading) {
                refreshPcWindows();
            }
        }
    }

    private LinearLayout addCard(LinearLayout parent, String title, String description) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(4), dp(5), dp(4), dp(5));
        LinearLayout.LayoutParams cardParams = matchWrap();
        cardParams.bottomMargin = dp(7);
        parent.addView(card, cardParams);

        TextView heading = text(title, 11, ACCENT, true);
        card.addView(heading, matchWrap());
        TextView supporting = text(description, 13, MUTED, false);
        supporting.setLineSpacing(dp(2), 1f);
        supporting.setPadding(0, dp(4), 0, dp(4));
        card.addView(supporting, matchWrap());
        return card;
    }

    private LinearLayout addActionRow(LinearLayout parent) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams params = matchWrap();
        params.topMargin = dp(8);
        parent.addView(row, params);
        return row;
    }

    private void addRecorderActionButton(LinearLayout row, String label, String action) {
        Button button = makeButton(label, CARD, TEXT);
        button.setTextSize(12);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        );
        if (row.getChildCount() > 0) {
            params.leftMargin = dp(6);
        }
        row.addView(button, params);
        recorderControlButtons.add(button);
        button.setOnClickListener(view -> {
            if ("start".equals(action)) {
                confirmRecorderStart();
            } else if ("stop".equals(action)) {
                confirmRecorderStop();
            } else {
                sendRecorderAction(label, action);
            }
        });
    }

    private void confirmRecorderStart() {
        new android.app.AlertDialog.Builder(this)
                .setTitle("Start PC recording?")
                .setMessage("Choose the camera source and preview layout before recording.")
                .setNegativeButton("No", null)
                .setPositiveButton("Choose options", (dialog, which) ->
                        showRecorderStartOptions())
                .show();
    }

    private void showRecorderStartOptions() {
        SharedPreferences preferences = getPreferences(MODE_PRIVATE);
        LinearLayout options = new LinearLayout(this);
        options.setOrientation(LinearLayout.VERTICAL);
        options.setPadding(dp(20), dp(8), dp(20), dp(4));

        TextView sourceTitle = text("CAMERA SOURCE", 12, ACCENT, true);
        options.addView(sourceTitle, matchWrap());
        RadioGroup sourceGroup = new RadioGroup(this);
        sourceGroup.setOrientation(LinearLayout.VERTICAL);
        options.addView(sourceGroup, matchWrap());
        addRecorderOption(sourceGroup, 1, "This connected phone's camera");
        addRecorderOption(sourceGroup, 2, "PC camera");
        addRecorderOption(sourceGroup, 3, "No camera overlay");
        boolean phoneCameraEnabled = getSharedPreferences(
                CAMERA_PREFERENCES, MODE_PRIVATE
        ).getBoolean(CAMERA_REQUESTS_ENABLED, false);
        sourceGroup.getChildAt(0).setEnabled(phoneCameraEnabled);
        sourceGroup.getChildAt(0).setAlpha(phoneCameraEnabled ? 1f : 0.55f);
        TextView sourceNote = text(
                "The phone camera needs desktop camera requests enabled in this tab.",
                11, MUTED, false
        );
        sourceNote.setPadding(0, 0, 0, dp(4));
        options.addView(sourceNote, matchWrap());
        String savedSource = preferences.getString("recorder_camera_source", "none");
        sourceGroup.check("pc".equals(savedSource) ? 2
                : "phone".equals(savedSource) && phoneCameraEnabled ? 1 : 3);

        TextView layoutTitle = text("CAMERA PREVIEW", 12, ACCENT, true);
        layoutTitle.setPadding(0, dp(12), 0, 0);
        options.addView(layoutTitle, matchWrap());
        RadioGroup layoutGroup = new RadioGroup(this);
        layoutGroup.setOrientation(LinearLayout.VERTICAL);
        options.addView(layoutGroup, matchWrap());
        addRecorderOption(layoutGroup, 1, "Circle overlay");
        addRecorderOption(layoutGroup, 2, "Fullscreen window");
        layoutGroup.check("fullscreen".equals(
                preferences.getString("recorder_camera_layout", "circle")) ? 2 : 1);

        new android.app.AlertDialog.Builder(this)
                .setTitle("Recording options")
                .setView(options)
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Start recording", (dialog, which) -> {
                    int sourceId = sourceGroup.getCheckedRadioButtonId();
                    int layoutId = layoutGroup.getCheckedRadioButtonId();
                    String source = sourceId == 2 ? "pc"
                            : sourceId == 3 ? "none" : "phone";
                    String layout = layoutId == 2 ? "fullscreen" : "circle";
                    if ("phone".equals(source)
                            && !getSharedPreferences(CAMERA_PREFERENCES, MODE_PRIVATE)
                                    .getBoolean(CAMERA_REQUESTS_ENABLED, false)) {
                        recorderControlStatus.setText(
                                "Enable desktop camera requests before recording with the phone camera."
                        );
                        recorderControlStatus.setTextColor(WARNING);
                        setStatus("Enable desktop camera requests in the Camera tab, then try again.", false);
                        return;
                    }
                    preferences.edit()
                            .putString("recorder_camera_source", source)
                            .putString("recorder_camera_layout", layout)
                            .apply();
                    String command = "start_" + source
                            + ("none".equals(source) ? "" : "_" + layout);
                    sendRecorderAction("Start recording", command);
                })
                .show();
    }

    private void addRecorderOption(RadioGroup group, int id, String label) {
        RadioButton option = new RadioButton(this);
        option.setId(id);
        option.setText(label);
        option.setTextColor(TEXT);
        option.setButtonTintList(new ColorStateList(
                new int[][]{new int[]{android.R.attr.state_checked}, new int[]{}},
                new int[]{ACCENT, MUTED}
        ));
        group.addView(option, matchWrap());
    }

    private void confirmRecorderStop() {
        new android.app.AlertDialog.Builder(this)
                .setTitle("Stop PC recording?")
                .setMessage(
                        "Save the recording, discard it, or keep recording? "
                                + "Saving opens the destination picker on the PC."
                )
                .setPositiveButton("Stop and save", (dialog, which) ->
                        sendRecorderAction("Stop and save", "stop_save"))
                .setNeutralButton("Discard", (dialog, which) ->
                        sendRecorderAction("Stop and discard", "stop_discard"))
                .setNegativeButton("Keep recording", null)
                .show();
    }

    private void sendRecorderAction(String label, String action) {
        if (PhonePresenceService.sendRecorderAction(action)) {
            recorderControlStatus.setText(label + " command queued for the PC.");
            recorderControlStatus.setTextColor(ACCENT);
        } else {
            recorderControlStatus.setText("PC control command could not be sent.");
            recorderControlStatus.setTextColor(WARNING);
        }
    }

    private void addPcKeyButton(LinearLayout row, String label, String key) {
        addPcKeyButton(row, label, key, false);
    }

    private void addPcKeyButton(
            LinearLayout row, String label, String key, boolean compact
    ) {
        Button button = makeButton(label, CARD, TEXT);
        if (compact) {
            compactFullscreenButton(button);
        } else {
            button.setTextSize(12);
        }
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                0, compact ? dp(36) : ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        );
        if (row.getChildCount() > 0) {
            params.leftMargin = dp(6);
        }
        row.addView(button, params);
        button.setOnClickListener(view -> {
            JSONObject request = new JSONObject();
            try {
                request.put("action", "key");
                request.put("key", key);
                sendPcInput(request);
            } catch (org.json.JSONException error) {
                setStatus("Could not prepare the PC key action.", false);
            }
        });
    }

    private void compactFullscreenButton(Button button) {
        button.setTextSize(10);
        button.setPadding(dp(3), 0, dp(3), 0);
        button.setMinHeight(dp(32));
    }

    private void togglePcScreen() {
        if (pcScreenActive) {
            stopPcScreen();
            return;
        }
        if (!isValidIpv4Address(hostInput.getText().toString().trim())) {
            setStatus("Enter the PC address on the Home tab first.", false);
            return;
        }
        String pin = currentPcSessionPin();
        if (!pin.matches("[0-9]{6}")) {
            setStatus("Enter the six-digit PC session PIN shown in its terminal.", false);
            return;
        }
        String fingerprint = PcRemoteClient.normalizeFingerprint(
                pcFingerprintInput.getText().toString()
        );
        if (!fingerprint.matches("[0-9a-f]{64}")) {
            setStatus("Copy and verify the PC TLS fingerprint before connecting.", false);
            return;
        }
        getPreferences(MODE_PRIVATE).edit()
                .putString("pc_tls_fingerprint", fingerprint)
                .apply();
        pcRemoteSessionPin = pin;
        pcScreenActive = true;
        pcScreenRetryDelayMs = 1200;
        pcScreenHasFrame.set(false);
        pcScreenButton.setText("Stop live PC screen");
        setPcScreenMessage("Connecting securely to the PC…", WARNING);
        uiHandler.removeCallbacks(pcScreenRefresh);
        uiHandler.post(pcScreenRefresh);
    }

    private void stopPcScreen() {
        pcScreenActive = false;
        uiHandler.removeCallbacks(pcScreenRefresh);
        if (pcScreenButton != null) {
            pcScreenButton.setText("Start live PC screen");
        }
        if (pcFullscreenButton != null) {
            pcFullscreenButton.setEnabled(false);
        }
        if (pcScreenStatus != null) {
            setPcScreenMessage("Live PC screen stopped.", MUTED);
        }
    }

    private void sendPcScreenClick(float viewX, float viewY) {
        sendPcScreenClick(pcScreenImage, viewX, viewY);
    }

    private void sendPcScreenClick(ImageView image, float viewX, float viewY) {
        if (!pcScreenActive) {
            return;
        }
        Bitmap frame = image.getDrawable() instanceof android.graphics.drawable.BitmapDrawable
                ? ((android.graphics.drawable.BitmapDrawable) image.getDrawable()).getBitmap()
                : null;
        if (frame == null || image.getWidth() == 0 || image.getHeight() == 0) {
            return;
        }
        float x;
        float y;
        if (image.getScaleType() == ImageView.ScaleType.MATRIX) {
            android.graphics.Matrix inverse = new android.graphics.Matrix();
            if (!image.getImageMatrix().invert(inverse)) {
                return;
            }
            float[] sourcePoint = {viewX, viewY};
            inverse.mapPoints(sourcePoint);
            x = sourcePoint[0] / frame.getWidth();
            y = sourcePoint[1] / frame.getHeight();
        } else {
            float scale = Math.min(
                    image.getWidth() / (float) frame.getWidth(),
                    image.getHeight() / (float) frame.getHeight()
            );
            float shownWidth = frame.getWidth() * scale;
            float shownHeight = frame.getHeight() * scale;
            float left = (image.getWidth() - shownWidth) / 2f;
            float top = (image.getHeight() - shownHeight) / 2f;
            x = (viewX - left) / shownWidth;
            y = (viewY - top) / shownHeight;
        }
        if (x < 0f || x > 1f || y < 0f || y > 1f) {
            return;
        }
        JSONObject request = new JSONObject();
        try {
            request.put("action", "click");
            request.put("x", x);
            request.put("y", y);
            sendPcInput(request);
        } catch (org.json.JSONException error) {
            setStatus("Could not prepare the PC click.", false);
        }
    }

    private void sendPcText() {
        sendPcText(pcTextInput);
    }

    private void sendPcText(EditText input) {
        String text = input.getText().toString();
        if (text.isEmpty()) {
            input.setError("Enter text to send");
            return;
        }
        JSONObject request = new JSONObject();
        try {
            request.put("action", "text");
            request.put("text", text);
        } catch (org.json.JSONException error) {
            setStatus("Could not prepare the PC text input.", false);
            return;
        }
        input.setText("");
        sendPcInput(request, input, text);
        input.requestFocus();
        input.postDelayed(() -> {
            InputMethodManager keyboard =
                    (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
            if (keyboard != null && !isFinishing() && !isDestroyed()) {
                keyboard.showSoftInput(input, InputMethodManager.SHOW_IMPLICIT);
            }
        }, 150);
    }

    private void sendPcInput(JSONObject request) {
        sendPcInput(request, null, null);
    }

    private void sendPcInput(JSONObject request, EditText retryInput, String originalText) {
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            restorePcTextInput(retryInput, originalText);
            showPcScreenError("Connect the live PC screen first to authorize remote input.");
            return;
        }
        try {
            pcRemoteExecutor.execute(() -> {
            Exception failure = null;
            try {
                PcRemoteClient.sendInput(host, fingerprint, pin, request);
            } catch (Exception error) {
                failure = error;
            }
            Exception error = failure;
            runOnUiThread(() -> {
                if (isFinishing() || isDestroyed()) {
                    return;
                }
                if (error == null) {
                    setPcScreenMessage("PC input sent securely.", ACCENT);
                } else {
                    String message = PcRemoteClient.userMessage(error);
                    setPcScreenMessage(message, WARNING);
                    setStatus(message, false);
                    if (retryInput != null) {
                        retryInput.setText(originalText);
                        retryInput.setSelection(originalText.length());
                    }
                }
            });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            restorePcTextInput(retryInput, originalText);
            showPcScreenError("PC control is unavailable because the app is closing.");
        }
    }

    private void restorePcTextInput(EditText input, String text) {
        if (input != null && text != null) {
            input.setText(text);
            input.setSelection(text.length());
        }
    }

    private String currentPcSessionPin() {
        String entered = pcRemotePinInput == null
                ? "" : pcRemotePinInput.getText().toString().trim();
        if (entered.matches("[0-9]{6}")) {
            return entered;
        }
        return pcRemoteSessionPin == null ? "" : pcRemoteSessionPin;
    }

    private void showPcScreenFullscreen() {
        if (pcScreenImage.getDrawable() == null) {
            showPcScreenError("Start the live PC screen before opening full screen.");
            return;
        }
        orientationBeforeFullscreen = getRequestedOrientation();
        pcFullscreenZoom = 1f;
        setRequestedOrientation(
                android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        );
        Dialog dialog = new Dialog(this);
        FrameLayout layout = new FrameLayout(this);
        layout.setBackgroundColor(BACKGROUND);

        LinearLayout chrome = new LinearLayout(this);
        chrome.setOrientation(LinearLayout.VERTICAL);
        chrome.setPadding(dp(6), dp(3), dp(6), dp(3));
        chrome.setBackgroundColor(Color.argb(220, 11, 17, 24));
        LinearLayout toolbar = new LinearLayout(this);
        toolbar.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = text("LIVE PC SCREEN", 12, ACCENT, true);
        toolbar.addView(title, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));
        Button close = makeButton("Done", CARD, TEXT);
        Button zoom = makeButton("Zoom in", CARD, TEXT);
        Button hideControls = makeButton("Hide controls", CARD, TEXT);
        compactFullscreenButton(close);
        compactFullscreenButton(zoom);
        compactFullscreenButton(hideControls);
        toolbar.addView(zoom, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        toolbar.addView(hideControls, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        toolbar.addView(close, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        chrome.addView(toolbar, matchWrap());
        pcFullscreenStatus = text("Secure PC session", 11, MUTED, false);
        pcFullscreenStatus.setPadding(dp(2), 0, dp(2), dp(3));
        chrome.addView(pcFullscreenStatus, matchWrap());

        ImageView image = new ImageView(this);
        pcFullscreenImage = image;
        image.setImageDrawable(pcScreenImage.getDrawable());
        image.setContentDescription("Full-screen live view of the paired PC");
        image.setScaleType(ImageView.ScaleType.MATRIX);
        layout.addView(image, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ));
        zoom.setOnClickListener(view -> {
            pcFullscreenZoom = pcFullscreenZoom > 1f ? 1f : 1.15f;
            zoom.setText(pcFullscreenZoom > 1f ? "Zoom 1.15×" : "Zoom in");
            applyPcFullscreenZoom(image);
        });
        image.setOnTouchListener((view, event) -> {
            if (event.getAction() == android.view.MotionEvent.ACTION_UP) {
                sendPcScreenClick(image, event.getX(), event.getY());
            }
            return true;
        });

        LinearLayout controls = new LinearLayout(this);
        controls.setOrientation(LinearLayout.VERTICAL);
        controls.setPadding(dp(6), dp(3), dp(6), dp(4));
        controls.setBackgroundColor(Color.argb(220, 11, 17, 24));
        LinearLayout navigation = addActionRow(controls);
        ((LinearLayout.LayoutParams) navigation.getLayoutParams()).topMargin = dp(2);
        navigation.setClipChildren(false);
        navigation.setClipToPadding(false);
        addPcKeyButton(navigation, "↑", "UP", true);
        addPcKeyButton(navigation, "↓", "DOWN", true);
        addPcKeyButton(navigation, "←", "LEFT", true);
        addPcKeyButton(navigation, "→", "RIGHT", true);
        addPcKeyButton(navigation, "Enter", "ENTER", true);
        addPcKeyButton(navigation, "Tab", "TAB", true);
        addPcKeyButton(navigation, "Esc", "ESCAPE", true);
        addPcKeyButton(navigation, "⌫", "BACKSPACE", true);

        LinearLayout typing = new LinearLayout(this);
        LinearLayout.LayoutParams typingParams = matchWrap();
        typingParams.topMargin = dp(2);
        controls.addView(typing, typingParams);
        typing.setGravity(Gravity.CENTER_VERTICAL);
        typing.setOrientation(LinearLayout.HORIZONTAL);
        EditText textInput = new EditText(this);
        textInput.setSingleLine(true);
        textInput.setHint("Type on PC (not saved)");
        textInput.setTextColor(TEXT);
        textInput.setHintTextColor(MUTED);
        textInput.setTextSize(13);
        textInput.setInputType(android.text.InputType.TYPE_CLASS_TEXT);
        textInput.setImeOptions(
                EditorInfo.IME_ACTION_SEND | EditorInfo.IME_FLAG_NO_EXTRACT_UI
        );
        textInput.setFilters(new android.text.InputFilter[]{
                new android.text.InputFilter.LengthFilter(500)
        });
        textInput.setPadding(dp(9), dp(5), dp(9), dp(5));
        textInput.setBackground(rounded(FIELD, dp(12), Color.rgb(43, 62, 73)));
        typing.addView(textInput, new LinearLayout.LayoutParams(
                0, dp(36), 1f
        ));
        Button keyboardButton = makeButton("Keyboard", CARD, TEXT);
        compactFullscreenButton(keyboardButton);
        typing.addView(keyboardButton, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(34)
        ));
        Button send = makeButton("Send", ACCENT, Color.rgb(7, 29, 32));
        compactFullscreenButton(send);
        LinearLayout.LayoutParams sendParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(34)
        );
        sendParams.leftMargin = dp(5);
        typing.addView(send, sendParams);
        textInput.setOnEditorActionListener((field, actionId, event) -> {
            if (actionId == EditorInfo.IME_ACTION_SEND
                    || (event != null && event.getKeyCode() == android.view.KeyEvent.KEYCODE_ENTER
                    && event.getAction() == android.view.KeyEvent.ACTION_UP)) {
                sendPcText(textInput);
                InputMethodManager keyboard =
                        (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
                if (keyboard != null) {
                    keyboard.hideSoftInputFromWindow(textInput.getWindowToken(), 0);
                }
                textInput.clearFocus();
                return true;
            }
            return false;
        });
        FrameLayout.LayoutParams chromeParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP
        );
        layout.addView(chrome, chromeParams);
        FrameLayout.LayoutParams controlsParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM
        );
        layout.addView(controls, controlsParams);
        Button controlsToggle = makeButton("Show controls", ACCENT, Color.rgb(7, 29, 32));
        compactFullscreenButton(controlsToggle);
        controlsToggle.setContentDescription(
                "Show live view controls: navigation, typing, and Done"
        );
        FrameLayout.LayoutParams toggleParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(36),
                Gravity.BOTTOM | Gravity.END
        );
        toggleParams.setMargins(0, 0, dp(8), dp(8));
        layout.addView(controlsToggle, toggleParams);
        controlsToggle.setVisibility(View.GONE);
        Handler fullscreenHandler = new Handler(Looper.getMainLooper());
        Runnable hideFullscreenControls = () -> {
            if (!textInput.hasFocus()) {
                chrome.setVisibility(View.GONE);
                controls.setVisibility(View.GONE);
                controlsToggle.setVisibility(View.VISIBLE);
            }
        };
        Runnable scheduleFullscreenControlsHide = () -> {
            fullscreenHandler.removeCallbacks(hideFullscreenControls);
            fullscreenHandler.postDelayed(hideFullscreenControls, 5000);
        };
        Runnable showFullscreenControls = () -> {
            fullscreenHandler.removeCallbacks(hideFullscreenControls);
            chrome.setVisibility(View.VISIBLE);
            controls.setVisibility(View.VISIBLE);
            controlsToggle.setVisibility(View.GONE);
            scheduleFullscreenControlsHide.run();
        };
        boolean[] typingMode = {false};
        boolean[] keyboardWasVisible = {false};
        Runnable restoreLandscapeAfterTyping = () -> {
            if (!typingMode[0]) {
                return;
            }
            typingMode[0] = false;
            keyboardWasVisible[0] = false;
            chrome.setVisibility(View.VISIBLE);
            navigation.setVisibility(View.VISIBLE);
            controlsToggle.setVisibility(View.GONE);
            setRequestedOrientation(
                    android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
            );
            scheduleFullscreenControlsHide.run();
        };
        android.view.ViewTreeObserver.OnGlobalLayoutListener keyboardVisibilityListener =
                () -> {
                    if (!typingMode[0]) {
                        return;
                    }
                    android.graphics.Rect visibleFrame = new android.graphics.Rect();
                    layout.getWindowVisibleDisplayFrame(visibleFrame);
                    boolean keyboardVisible =
                            layout.getRootView().getHeight() - visibleFrame.bottom > dp(120);
                    if (keyboardVisible) {
                        keyboardWasVisible[0] = true;
                    } else if (keyboardWasVisible[0]) {
                        restoreLandscapeAfterTyping.run();
                    }
                };
        send.setOnClickListener(view -> {
            sendPcText(textInput);
            textInput.clearFocus();
            InputMethodManager keyboard =
                    (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
            if (keyboard != null) {
                keyboard.hideSoftInputFromWindow(textInput.getWindowToken(), 0);
            }
        });
        keyboardButton.setOnClickListener(view -> {
            fullscreenHandler.removeCallbacks(hideFullscreenControls);
            typingMode[0] = true;
            keyboardWasVisible[0] = false;
            chrome.setVisibility(View.GONE);
            navigation.setVisibility(View.GONE);
            controlsToggle.setVisibility(View.GONE);
            setRequestedOrientation(
                    android.content.pm.ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
            );
            textInput.requestFocus();
            layout.postDelayed(() -> {
                InputMethodManager keyboard =
                        (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
                if (keyboard != null) {
                    keyboard.showSoftInput(textInput, InputMethodManager.SHOW_IMPLICIT);
                }
            }, 300);
        });
        controlsToggle.setOnClickListener(view -> {
            showFullscreenControls.run();
        });
        hideControls.setOnClickListener(view -> {
            fullscreenHandler.removeCallbacks(hideFullscreenControls);
            chrome.setVisibility(View.GONE);
            controls.setVisibility(View.GONE);
            controlsToggle.setVisibility(View.VISIBLE);
        });
        close.setOnClickListener(view -> dialog.dismiss());
        dialog.setContentView(layout);
        dialog.setOnDismissListener(view -> {
            fullscreenHandler.removeCallbacks(hideFullscreenControls);
            layout.getViewTreeObserver().removeOnGlobalLayoutListener(
                    keyboardVisibilityListener
            );
            layout.setOnApplyWindowInsetsListener(null);
            typingMode[0] = false;
            pcFullscreenImage = null;
            pcFullscreenStatus = null;
            setRequestedOrientation(orientationBeforeFullscreen);
        });
        dialog.show();
        layout.getViewTreeObserver().addOnGlobalLayoutListener(keyboardVisibilityListener);
        image.post(() -> applyPcFullscreenZoom(image));
        Window window = dialog.getWindow();
        if (window != null) {
            window.setBackgroundDrawableResource(android.R.color.transparent);
            window.setLayout(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT
            );
            window.setSoftInputMode(
                    WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE
                            | WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN
            );
            window.addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN);
            View decor = window.getDecorView();
            layout.setOnApplyWindowInsetsListener((view, insets) -> {
                boolean keyboardVisible;
                if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
                    keyboardVisible = insets.isVisible(
                            android.view.WindowInsets.Type.ime()
                    );
                } else {
                    keyboardVisible = insets.getSystemWindowInsetBottom() > dp(120);
                }
                if (keyboardVisible) {
                    keyboardWasVisible[0] = true;
                } else if (keyboardWasVisible[0]) {
                    restoreLandscapeAfterTyping.run();
                }
                return insets;
            });
            layout.requestApplyInsets();
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
                android.view.WindowInsetsController controller = window.getInsetsController();
                if (controller != null) {
                    controller.setSystemBarsBehavior(
                            android.view.WindowInsetsController
                                    .BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
                    );
                    controller.hide(
                            android.view.WindowInsets.Type.statusBars()
                                    | android.view.WindowInsets.Type.navigationBars()
                    );
                }
            } else {
                decor.setSystemUiVisibility(
                        View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                                | View.SYSTEM_UI_FLAG_FULLSCREEN
                                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                );
            }
        }
        scheduleFullscreenControlsHide.run();
    }

    private void applyPcFullscreenZoom(ImageView image) {
        if (image == null || image.getDrawable() == null
                || image.getWidth() == 0 || image.getHeight() == 0) {
            return;
        }
        android.graphics.drawable.Drawable drawable = image.getDrawable();
        float sourceWidth = drawable.getIntrinsicWidth();
        float sourceHeight = drawable.getIntrinsicHeight();
        if (sourceWidth <= 0f || sourceHeight <= 0f) {
            return;
        }
        float scale = Math.min(
                image.getWidth() / sourceWidth,
                image.getHeight() / sourceHeight
        ) * pcFullscreenZoom;
        float left = (image.getWidth() - sourceWidth * scale) / 2f;
        float top = (image.getHeight() - sourceHeight * scale) / 2f;
        android.graphics.Matrix matrix = new android.graphics.Matrix();
        matrix.setValues(new float[]{
                scale, 0f, left,
                0f, scale, top,
                0f, 0f, 1f
        });
        image.setImageMatrix(matrix);
    }

    private void addPcPowerButton(
            LinearLayout row, String label, String action, boolean confirm
    ) {
        Button button = makeButton(label, CARD, TEXT);
        button.setTextSize(12);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        );
        if (row.getChildCount() > 0) {
            params.leftMargin = dp(6);
        }
        row.addView(button, params);
        button.setOnClickListener(view -> {
            if (currentPcSessionPin().isEmpty()) {
                if (pcPowerStatus != null) {
                    pcPowerStatus.setText(
                            "Start the live PC screen and enter its session PIN first."
                    );
                    pcPowerStatus.setTextColor(WARNING);
                }
                return;
            }
            if (confirm) {
                new android.app.AlertDialog.Builder(this)
                        .setTitle(label + "?")
                        .setMessage(action.equals("lock")
                                ? "Lock the PC. Unlock with your Linux password."
                                : "This will " + (action.equals("suspend")
                                        ? "Sleep the PC."
                                        : "Restart the PC."))
                        .setNegativeButton("Cancel", null)
                        .setPositiveButton("Continue",
                                (dialog, which) -> sendPcAction(action))
                        .show();
            } else {
                sendPcAction(action);
            }
        });
    }

    private void confirmPcUnlock() {
        if (currentPcSessionPin().isEmpty()) {
            pcPowerStatus.setText("Connect the secure PC session first.");
            pcPowerStatus.setTextColor(WARNING);
            return;
        }
        new android.app.AlertDialog.Builder(this)
                .setTitle("Unlock the PC once?")
                .setMessage(
                        "The password will be sent over the pinned encrypted connection only "
                                + "when Linux confirms the PC is locked. Linux checks it; CAM_REC "
                                + "does not save it. Five failed attempts pause phone unlock "
                                + "for five minutes."
                )
                .setNegativeButton("Cancel", (dialog, which) ->
                        pcUnlockPasswordInput.getText().clear())
                .setPositiveButton("Send once", (dialog, which) -> submitPcUnlock())
                .setOnCancelListener(dialog -> pcUnlockPasswordInput.getText().clear())
                .show();
    }

    private void beginPcPasswordChange() {
        if (currentPcSessionPin().isEmpty()) {
            pcPowerStatus.setText("Connect the secure PC session first.");
            pcPowerStatus.setTextColor(WARNING);
            return;
        }
        new android.app.AlertDialog.Builder(this)
                .setTitle("Change Linux password")
                .setMessage("CAM_REC will ask for your current password, then your new "
                        + "password, and then ask you to confirm it, like passwd.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Continue", (dialog, which) -> {
                    char[][] passwords = new char[3][];
                    requestPcPasswordInput(
                            "Current Linux password", "Enter your current password.",
                            value -> {
                                passwords[0] = value;
                                requestPcPasswordInput(
                                        "New Linux password", "Enter your new password.",
                                        newValue -> {
                                            passwords[1] = newValue;
                                            requestPcPasswordInput(
                                                    "Confirm new password",
                                                    "Re-enter the new password.",
                                                    confirmation -> {
                                                        passwords[2] = confirmation;
                                                        submitPcPasswordChange(passwords);
                                                    },
                                                    () -> clearPasswordInputs(passwords)
                                            );
                                        },
                                        () -> clearPasswordInputs(passwords)
                                );
                            },
                            () -> clearPasswordInputs(passwords)
                    );
                })
                .show();
    }

    private void requestPcPasswordInput(
            String title,
            String prompt,
            java.util.function.Consumer<char[]> onSubmit,
            Runnable onCancel
    ) {
        EditText input = new EditText(this);
        input.setInputType(android.text.InputType.TYPE_CLASS_TEXT
                | android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD);
        input.setSingleLine(true);
        input.setSaveEnabled(false);
        input.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        input.setFilters(new android.text.InputFilter[]{
                new android.text.InputFilter.LengthFilter(256)
        });
        input.setPadding(dp(18), dp(10), dp(18), dp(10));
        android.app.AlertDialog dialog = new android.app.AlertDialog.Builder(this)
                .setTitle(title)
                .setMessage(prompt)
                .setView(input)
                .setNegativeButton("Cancel", (ignored, which) -> {
                    input.getText().clear();
                    onCancel.run();
                })
                .setPositiveButton("Next", null)
                .create();
        dialog.setOnCancelListener(ignored -> {
            input.getText().clear();
            onCancel.run();
        });
        dialog.setOnShowListener(ignored -> {
            dialog.getWindow().setSoftInputMode(
                    WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE
            );
            dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE)
                    .setOnClickListener(button -> {
                        char[] value = input.getText().toString().toCharArray();
                        if (value.length == 0) {
                            java.util.Arrays.fill(value, '\0');
                            input.setError("Enter a password to continue.");
                            return;
                        }
                        input.getText().clear();
                        dialog.dismiss();
                        onSubmit.accept(value);
                    });
            input.requestFocus();
            InputMethodManager keyboard =
                    (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
            if (keyboard != null) {
                input.post(() -> keyboard.showSoftInput(
                        input, InputMethodManager.SHOW_IMPLICIT
                ));
            }
        });
        dialog.show();
    }

    private void clearPasswordInputs(char[][] passwords) {
        for (char[] password : passwords) {
            if (password != null) {
                java.util.Arrays.fill(password, '\0');
            }
        }
    }

    private void submitPcPasswordChange(char[][] passwords) {
        char[] currentPassword = passwords[0];
        char[] newPassword = passwords[1];
        char[] confirmation = passwords[2];
        if (!java.util.Arrays.equals(newPassword, confirmation)) {
            clearPasswordInputs(passwords);
            pcPowerStatus.setText("The new password entries do not match.");
            pcPowerStatus.setTextColor(WARNING);
            return;
        }
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        String pin = currentPcSessionPin();
        pcChangePasswordButton.setEnabled(false);
        pcPowerStatus.setText("Changing password with Linux…");
        pcPowerStatus.setTextColor(MUTED);
        try {
            pcRemoteExecutor.execute(() -> {
                String result = null;
                Exception failure = null;
                try {
                    result = PcRemoteClient.changePcPassword(
                            host, fingerprint, pin, currentPassword, newPassword, confirmation
                    );
                } catch (Exception error) {
                    failure = error;
                    clearPasswordInputs(passwords);
                }
                String message = result;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcPowerStatus == null) {
                        return;
                    }
                    pcChangePasswordButton.setEnabled(true);
                    pcPowerStatus.setText(error == null
                            ? message : PcRemoteClient.userMessage(error));
                    pcPowerStatus.setTextColor(error == null ? ACCENT : WARNING);
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            clearPasswordInputs(passwords);
            pcChangePasswordButton.setEnabled(true);
            pcPowerStatus.setText("PC control is unavailable because the app is closing.");
            pcPowerStatus.setTextColor(WARNING);
        }
    }

    private void submitPcUnlock() {
        char[] password = pcUnlockPasswordInput.getText().toString().toCharArray();
        pcUnlockPasswordInput.getText().clear();
        if (password.length == 0) {
            pcPowerStatus.setText("Enter the PC password first.");
            pcPowerStatus.setTextColor(WARNING);
            return;
        }
        String pin = currentPcSessionPin();
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        pcUnlockButton.setEnabled(false);
        pcPowerStatus.setText("Sending once to the locked PC screen…");
        pcPowerStatus.setTextColor(MUTED);
        try {
            pcRemoteExecutor.execute(() -> {
                String result = null;
                Exception failure = null;
                try {
                    result = PcRemoteClient.unlockPc(
                            host, fingerprint, pin, password
                    );
                } catch (Exception error) {
                    failure = error;
                    java.util.Arrays.fill(password, '\0');
                }
                String message = result;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcPowerStatus == null) {
                        return;
                    }
                    pcUnlockButton.setEnabled(true);
                    pcPowerStatus.setText(error == null
                            ? message : PcRemoteClient.userMessage(error));
                    pcPowerStatus.setTextColor(error == null ? ACCENT : WARNING);
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            java.util.Arrays.fill(password, '\0');
            pcUnlockButton.setEnabled(true);
            pcPowerStatus.setText("PC control is unavailable because the app is closing.");
            pcPowerStatus.setTextColor(WARNING);
        }
    }

    private void sendPcAction(String action) {
        String pin = currentPcSessionPin();
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        JSONObject request = new JSONObject();
        try {
            request.put("action", action);
            pcRemoteExecutor.execute(() -> {
                String result = null;
                Exception failure = null;
                try {
                    result = PcRemoteClient.sendAction(host, fingerprint, pin, request);
                } catch (Exception error) {
                    failure = error;
                }
                String message = result;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcPowerStatus == null) {
                        return;
                    }
                    if (error == null) {
                        pcPowerStatus.setText(message);
                        pcPowerStatus.setTextColor(ACCENT);
                    } else {
                        pcPowerStatus.setText(PcRemoteClient.userMessage(error));
                        pcPowerStatus.setTextColor(WARNING);
                        setStatus(PcRemoteClient.userMessage(error), false);
                    }
                });
            });
        } catch (org.json.JSONException error) {
            pcPowerStatus.setText("Could not prepare that PC action.");
            pcPowerStatus.setTextColor(WARNING);
        } catch (java.util.concurrent.RejectedExecutionException error) {
            pcPowerStatus.setText("PC control is unavailable because the app is closing.");
            pcPowerStatus.setTextColor(WARNING);
        }
    }

    private void showPcScreenError(String message) {
        setPcScreenMessage(message, WARNING);
        setStatus(message, false);
    }

    private void refreshPcApps() {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcAppsStatus.setText("Open the live PC screen once to authorize apps.");
            pcAppsStatus.setTextColor(WARNING);
            return;
        }
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        pcAppsRefreshButton.setEnabled(false);
        pcAppsLoading = true;
        pcAppsStatus.setText("Loading…");
        pcAppsStatus.setTextColor(MUTED);
        try {
            pcRemoteExecutor.execute(() -> {
                org.json.JSONArray apps = null;
                Exception failure = null;
                try {
                    apps = PcRemoteClient.getApps(host, fingerprint, pin)
                            .getJSONArray("apps");
                } catch (Exception error) {
                    failure = error;
                }
                org.json.JSONArray result = apps;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcAppsList == null) {
                        return;
                    }
                    pcAppsLoading = false;
                    pcAppsRefreshButton.setEnabled(true);
                    if (error != null) {
                        pcAppsStatus.setText(PcRemoteClient.userMessage(error));
                        pcAppsStatus.setTextColor(WARNING);
                        return;
                    }
                    pcAppsList.removeAllViews();
                    for (int i = 0; i < result.length(); i++) {
                        org.json.JSONObject app = result.optJSONObject(i);
                        if (app != null) {
                            addPcAppRow(app.optString("name", "App"),
                                    app.optString("id", ""));
                        }
                    }
                    pcAppsStatus.setText(result.length() == 0
                            ? "No desktop apps found."
                            : result.length() + " apps");
                    pcAppsStatus.setTextColor(ACCENT);
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            pcAppsLoading = false;
            pcAppsRefreshButton.setEnabled(true);
            pcAppsStatus.setText("App controls are unavailable.");
            pcAppsStatus.setTextColor(WARNING);
        }
    }

    private void addPcDiagnosticButton(
            LinearLayout row, String label, String action
    ) {
        Button button = makeButton(label, CARD, TEXT);
        button.setTextSize(11);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        );
        if (row.getChildCount() > 0) {
            params.leftMargin = dp(6);
        }
        row.addView(button, params);
        button.setOnClickListener(view -> runPcDiagnostic(action, button));
    }

    private void runPcDiagnostic(String action, Button button) {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcDiagnosticsStatus.setText("Connect the secure PC session first.");
            pcDiagnosticsStatus.setTextColor(WARNING);
            return;
        }
        button.setEnabled(false);
        pcDiagnosticsStatus.setText("Checking PC…");
        pcDiagnosticsStatus.setTextColor(MUTED);
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        try {
            pcRemoteExecutor.execute(() -> {
                String result = null;
                Exception failure = null;
                try {
                    result = PcRemoteClient.runDiagnostic(
                            host, fingerprint, pin, action
                    );
                } catch (Exception error) {
                    failure = error;
                }
                String output = result;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcDiagnosticsStatus == null) {
                        return;
                    }
                    button.setEnabled(true);
                    pcDiagnosticsStatus.setText(error == null
                            ? output : PcRemoteClient.userMessage(error));
                    pcDiagnosticsStatus.setTextColor(error == null ? ACCENT : WARNING);
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            button.setEnabled(true);
            pcDiagnosticsStatus.setText("PC diagnostics are unavailable.");
            pcDiagnosticsStatus.setTextColor(WARNING);
        }
    }

    private void refreshPcWindows() {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcWindowsStatus.setText("Connect to the PC screen to view open windows.");
            pcWindowsStatus.setTextColor(WARNING);
            return;
        }
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        pcWindowsRefreshButton.setEnabled(false);
        pcWindowsLoading = true;
        pcWindowsStatus.setText("Loading open windows…");
        pcWindowsStatus.setTextColor(MUTED);
        try {
            pcRemoteExecutor.execute(() -> {
                org.json.JSONArray windows = null;
                Exception failure = null;
                try {
                    windows = PcRemoteClient.getWindows(host, fingerprint, pin)
                            .getJSONArray("windows");
                } catch (Exception error) {
                    failure = error;
                }
                org.json.JSONArray result = windows;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcWindowsList == null) {
                        return;
                    }
                    pcWindowsLoading = false;
                    pcWindowsRefreshButton.setEnabled(true);
                    if (error != null) {
                        pcWindowsStatus.setText(PcRemoteClient.userMessage(error));
                        pcWindowsStatus.setTextColor(WARNING);
                        return;
                    }
                    pcWindowsList.removeAllViews();
                    for (int i = 0; i < result.length(); i++) {
                        org.json.JSONObject window = result.optJSONObject(i);
                        if (window != null) {
                            addPcWindowRow(
                                    window.optString("title", "Open window"),
                                    window.optString("id", "")
                            );
                        }
                    }
                    pcWindowsStatus.setText(result.length() == 0
                            ? "No open app windows found."
                            : result.length() + " open windows · Close asks the app to quit.");
                    pcWindowsStatus.setTextColor(ACCENT);
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            pcWindowsLoading = false;
            pcWindowsRefreshButton.setEnabled(true);
            pcWindowsStatus.setText("Window controls are unavailable.");
            pcWindowsStatus.setTextColor(WARNING);
        }
    }

    private void addPcWindowRow(String title, String windowId) {
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, dp(3), 0, dp(3));
        TextView windowTitle = text(title, 13, TEXT, false);
        windowTitle.setSingleLine(true);
        windowTitle.setEllipsize(android.text.TextUtils.TruncateAt.END);
        row.addView(windowTitle, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));
        Button close = makeButton("Close", CARD, WARNING);
        close.setTextSize(12);
        row.addView(close, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(40)
        ));
        pcWindowsList.addView(row, matchWrap());
        close.setOnClickListener(view -> new android.app.AlertDialog.Builder(this)
                .setTitle("Close this PC window?")
                .setMessage("The app may ask on the PC before closing if it has unsaved work.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Close", (dialog, which) -> closePcWindow(windowId, close))
                .show());
    }

    private void closePcWindow(String windowId, Button button) {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcWindowsStatus.setText("Reconnect to the PC screen first.");
            pcWindowsStatus.setTextColor(WARNING);
            return;
        }
        button.setEnabled(false);
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        try {
            pcRemoteExecutor.execute(() -> {
                String result = null;
                Exception failure = null;
                try {
                    result = PcRemoteClient.closeWindow(
                            host, fingerprint, pin, windowId
                    );
                } catch (Exception error) {
                    failure = error;
                }
                String message = result;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) {
                        return;
                    }
                    button.setEnabled(true);
                    pcWindowsStatus.setText(error == null
                            ? message : PcRemoteClient.userMessage(error));
                    pcWindowsStatus.setTextColor(error == null ? ACCENT : WARNING);
                    if (error == null) {
                        uiHandler.postDelayed(this::refreshPcWindows, 700);
                    }
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            button.setEnabled(true);
            pcWindowsStatus.setText("Window controls are unavailable.");
            pcWindowsStatus.setTextColor(WARNING);
        }
    }

    private void addPcAppRow(String name, String appId) {
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(0, dp(4), 0, dp(4));
        TextView appName = text(name, 13, TEXT, false);
        appName.setSingleLine(true);
        appName.setEllipsize(android.text.TextUtils.TruncateAt.END);
        row.addView(appName, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));
        Button launch = makeButton("Open", CARD, ACCENT);
        launch.setTextSize(12);
        row.addView(launch, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(42)
        ));
        pcAppsList.addView(row, matchWrap());
        launch.setOnClickListener(view -> launchPcApp(appId, launch));
    }

    private void launchPcApp(String appId, Button button) {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcAppsStatus.setText("Reconnect the live PC screen first.");
            pcAppsStatus.setTextColor(WARNING);
            return;
        }
        button.setEnabled(false);
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        try {
            pcRemoteExecutor.execute(() -> {
                String result = null;
                Exception failure = null;
                try {
                    result = PcRemoteClient.launchApp(host, fingerprint, pin, appId);
                } catch (Exception error) {
                    failure = error;
                }
                String message = result;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed()) {
                        return;
                    }
                    button.setEnabled(true);
                    pcAppsStatus.setText(error == null
                            ? message : PcRemoteClient.userMessage(error));
                    pcAppsStatus.setTextColor(error == null ? ACCENT : WARNING);
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            button.setEnabled(true);
            pcAppsStatus.setText("App controls are unavailable.");
            pcAppsStatus.setTextColor(WARNING);
        }
    }

    private void setPcScreenMessage(String message, int color) {
        if (pcScreenStatus != null) {
            pcScreenStatus.setText(message);
            pcScreenStatus.setTextColor(color);
        }
        if (pcFullscreenStatus != null) {
            pcFullscreenStatus.setText(message);
            pcFullscreenStatus.setTextColor(color);
        }
    }

    private EditText addField(LinearLayout parent, String label, String value, int inputType) {
        return addField(parent, label, value, inputType, 0f);
    }

    private EditText addField(
            LinearLayout parent, String label, String value, int inputType, float weight
    ) {
        LinearLayout fieldGroup = new LinearLayout(this);
        fieldGroup.setOrientation(LinearLayout.VERTICAL);
        if (weight > 0) {
            LinearLayout.LayoutParams groupParams = new LinearLayout.LayoutParams(
                    0, ViewGroup.LayoutParams.WRAP_CONTENT, weight
            );
            groupParams.leftMargin = dp(4);
            groupParams.rightMargin = dp(4);
            parent.addView(fieldGroup, groupParams);
        } else {
            parent.addView(fieldGroup, matchWrap());
        }

        TextView caption = text(label, 12, MUTED, false);
        caption.setPadding(0, 0, 0, dp(6));
        fieldGroup.addView(caption, matchWrap());

        EditText field = new EditText(this);
        field.setSingleLine(true);
        field.setText(value);
        field.setHint(label);
        field.setTextColor(TEXT);
        field.setHintTextColor(Color.rgb(109, 130, 140));
        field.setTextSize(15);
        field.setInputType(inputType);
        field.setPadding(dp(13), dp(11), dp(13), dp(11));
        field.setBackground(rounded(FIELD, dp(12), Color.rgb(43, 62, 73)));
        field.setSelectAllOnFocus(false);
        fieldGroup.addView(field, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(50)
        ));
        return field;
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (controlsStatus != null) {
            refreshControlsState();
            refreshSessionState();
            uiHandler.removeCallbacks(sessionRefresh);
            uiHandler.post(sessionRefresh);
        }
    }

    @Override
    protected void onPause() {
        uiHandler.removeCallbacks(sessionRefresh);
        if (pcUnlockPasswordInput != null) {
            pcUnlockPasswordInput.getText().clear();
        }
        if (pcScreenActive) {
            stopPcScreen();
        }
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        unregisterReceiver(manualDisconnectReceiver);
        stopPcScreen();
        pcRemoteExecutor.shutdownNow();
        super.onDestroy();
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        if (hostInput != null && portInput != null && pinInput != null) {
            outState.putString("home_host", hostInput.getText().toString());
            outState.putString("home_port", portInput.getText().toString());
            try {
                ConnectionStore.saveDraftImmediately(
                        this,
                        hostInput.getText().toString(),
                        portInput.getText().toString(),
                        pinInput.getText().toString()
                );
            } catch (RuntimeException error) {
                setStatus("Could not save the connection draft.", false);
            }
        }
        if (pcFingerprintInput != null && pcRemotePinInput != null) {
            outState.putString("pc_fingerprint", pcFingerprintInput.getText().toString());
            try {
                ConnectionStore.saveRemoteDraftImmediately(
                        this,
                        pcFingerprintInput.getText().toString(),
                        pcRemotePinInput.getText().toString()
                );
            } catch (RuntimeException error) {
                setPcScreenMessage("Could not save the PC draft.", WARNING);
            }
        }
        outState.putBoolean("capture_pending", capturePending);
        outState.putString("pending_host", pendingHost);
        outState.putInt("pending_port", pendingPort);
        outState.putString("pending_pin", pendingPin);
        outState.putInt("selected_tab", selectedTab);
        super.onSaveInstanceState(outState);
    }

    private void saveConnectionDraft() {
        if (hostInput == null || portInput == null || pinInput == null) {
            return;
        }
        try {
            ConnectionStore.saveDraft(
                    this,
                    hostInput.getText().toString(),
                    portInput.getText().toString(),
                    pinInput.getText().toString()
            );
        } catch (RuntimeException error) {
            setStatus("Could not securely save the connection draft.", false);
        }
    }

    private void saveRemoteDraft() {
        if (pcFingerprintInput == null || pcRemotePinInput == null) {
            return;
        }
        try {
            ConnectionStore.saveRemoteDraft(
                    this,
                    pcFingerprintInput.getText().toString(),
                    pcRemotePinInput.getText().toString()
            );
        } catch (RuntimeException error) {
            setPcScreenMessage("Could not securely save the PC draft.", WARNING);
        }
    }

    private void refreshControlsState() {
        boolean enabled = isPhoneControlsEnabled();
        controlsStatus.setText(enabled
                ? "Ready  ·  controls enabled"
                : "Off  ·  mirroring works without controls.");
        controlsStatus.setTextColor(enabled ? ACCENT : WARNING);
        enableControls.setText(enabled ? "Manage phone controls" : "Enable phone controls");
    }

    private void refreshSessionState() {
        refreshPresenceState();
        String state = MirrorService.getSessionState();
        String message = MirrorService.getSessionMessage();
        boolean sessionStatusChanged = !state.equals(displayedSessionState)
                || !message.equals(displayedSessionMessage);
        displayedSessionState = state;
        displayedSessionMessage = message;
        boolean active = MirrorService.isSessionActive();
        boolean fieldsLocked = active || capturePending || PhonePresenceService.isRunning();
        hostInput.setEnabled(!fieldsLocked);
        portInput.setEnabled(!fieldsLocked);
        pinInput.setEnabled(!fieldsLocked);
        float fieldAlpha = fieldsLocked ? 0.58f : 1f;
        hostInput.setAlpha(fieldAlpha);
        portInput.setAlpha(fieldAlpha);
        pinInput.setAlpha(fieldAlpha);

        boolean canStart = !active && !capturePending && PhonePresenceService.isConnected();
        startButton.setEnabled(canStart);
        startButton.setAlpha(canStart ? 1f : 0.55f);
        boolean stopping = MirrorService.STATE_STOPPING.equals(state);
        stopButton.setEnabled(active && !stopping);
        stopButton.setAlpha(active && !stopping ? 1f : 0.55f);
        if (capturePending) {
            sessionStatus.setText("Waiting for audio/screen-sharing approval…");
            sessionStatus.setTextColor(WARNING);
        } else if (MirrorService.STATE_CONNECTED.equals(state)) {
            sessionStatus.setText("Connected · sharing live.");
            sessionStatus.setTextColor(ACCENT);
        } else if (MirrorService.STATE_CONNECTING.equals(state)
                || MirrorService.STATE_STARTING.equals(state)) {
            sessionStatus.setText("Connecting to your computer…");
            sessionStatus.setTextColor(WARNING);
        } else if (MirrorService.STATE_RECONNECTING.equals(state)) {
            sessionStatus.setText("Connection lost · trying to reconnect…");
            sessionStatus.setTextColor(WARNING);
        } else if (stopping) {
            sessionStatus.setText("Stopping screen sharing…");
            sessionStatus.setTextColor(WARNING);
        } else {
            sessionStatus.setText("Not sharing");
            sessionStatus.setTextColor(MUTED);
        }

        if (!sessionStatusChanged) {
            return;
        }
        if (MirrorService.STATE_ERROR.equals(state)) {
            setStatus(message, false);
        } else if (MirrorService.STATE_CONNECTED.equals(state)) {
            setStatus(message, true);
        } else if (MirrorService.STATE_CONNECTING.equals(state)
                || MirrorService.STATE_STARTING.equals(state)
                || MirrorService.STATE_RECONNECTING.equals(state)
                || stopping) {
            setStatus(message, false);
        } else if (MirrorService.STATE_STOPPED.equals(state)) {
            setStatus(message, true);
        }
    }

    private void refreshPresenceState() {
        boolean connected = PhonePresenceService.isConnected();
        String message = PhonePresenceService.getStatus();
        presenceStatus.setText(message);
        presenceStatus.setTextColor(connected ? ACCENT : MUTED);
        connectButton.setEnabled(!PhonePresenceService.isRunning()
                && !MirrorService.isSessionActive());
        connectButton.setAlpha(connectButton.isEnabled() ? 1f : 0.55f);
        disconnectButton.setEnabled(PhonePresenceService.isRunning()
                || MirrorService.isSessionActive() || ConnectionStore.hasSavedConnection(this));
        disconnectButton.setAlpha(disconnectButton.isEnabled() ? 1f : 0.55f);
        boolean hasSavedConnection = ConnectionStore.hasSavedConnection(this);
        forgetConnectionButton.setEnabled(hasSavedConnection);
        forgetConnectionButton.setAlpha(hasSavedConnection ? 1f : 0.55f);
        boolean cameraEnabled = getSharedPreferences(CAMERA_PREFERENCES, MODE_PRIVATE)
                .getBoolean(CAMERA_REQUESTS_ENABLED, false);
        cameraAccessButton.setText(cameraEnabled
                ? "Disable desktop camera requests"
                : "Enable desktop camera requests");
        cameraAccessButton.setEnabled(true);
        cameraAccessButton.setAlpha(1f);
        for (Button button : recorderControlButtons) {
            button.setEnabled(connected);
            button.setAlpha(connected ? 1f : 0.55f);
        }
        recorderControlStatus.setText(connected
                ? "PC recorder controls are ready."
                : "Connect in standby to use remote PC controls.");
        recorderControlStatus.setTextColor(connected ? ACCENT : MUTED);
    }

    private void toggleCameraRequests() {
        android.content.SharedPreferences preferences =
                getSharedPreferences(CAMERA_PREFERENCES, MODE_PRIVATE);
        boolean enabled = preferences.getBoolean(CAMERA_REQUESTS_ENABLED, false);
        if (enabled) {
            preferences.edit().putBoolean(CAMERA_REQUESTS_ENABLED, false).apply();
            PhonePresenceService.updateCameraAccess(this, false);
            setStatus("Desktop camera requests disabled.", true);
            refreshPresenceState();
            return;
        }

        if (checkSelfPermission(Manifest.permission.CAMERA)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(
                    new String[]{Manifest.permission.CAMERA},
                    REQUEST_CAMERA_PERMISSION
            );
            return;
        }
        enableCameraRequests();
    }

    private void chooseSharedFilesFolder() {
        Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION
                        | Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                        | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        try {
            startActivityForResult(picker, REQUEST_FILES_TREE);
        } catch (RuntimeException error) {
            setStatus("Could not open Android's folder picker: " + error.getMessage(), false);
        }
    }

    private void enableCameraRequests() {
        getSharedPreferences(CAMERA_PREFERENCES, MODE_PRIVATE).edit()
                .putBoolean(CAMERA_REQUESTS_ENABLED, true)
                .apply();
        PhonePresenceService.updateCameraAccess(this, true);
        setStatus(
                "Desktop camera requests enabled. Android will show its camera indicator and a stop notification.",
                true
        );
        refreshPresenceState();
    }

    private boolean isPhoneControlsEnabled() {
        AccessibilityManager manager =
                (AccessibilityManager) getSystemService(ACCESSIBILITY_SERVICE);
        if (manager == null) {
            return false;
        }
        String serviceName = new ComponentName(this, PhoneControlService.class).getClassName();
        for (AccessibilityServiceInfo info :
                manager.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK)) {
            if (info.getResolveInfo() != null
                    && getPackageName().equals(info.getResolveInfo().serviceInfo.packageName)
                    && serviceName.equals(info.getResolveInfo().serviceInfo.name)) {
                return true;
            }
        }
        return false;
    }

    private void showSetupGuide() {
        new android.app.AlertDialog.Builder(this)
                .setTitle("Quick setup")
                .setMessage(
                        "1. Start CAM_REC on your PC. Enter its address and PIN, then connect.\n\n"
                        + "2. The phone remembers this PC securely and reconnects until you tap "
                        + "Disconnect.\n\n"
                        + "3. Approve screen sharing when asked. Enable Accessibility controls "
                        + "only if you want PC taps and typing."
                )
                .setPositiveButton("Got it", null)
                .show();
    }

    private void requestScreenCapture() {
        if (!PhonePresenceService.isConnected()) {
            setStatus("Connect to the computer in standby before starting screen sharing.", false);
            return;
        }
        ConnectionSettings settings = readConnectionSettings();
        if (settings == null) {
            return;
        }
        pendingHost = settings.host;
        pendingPort = settings.port;
        pendingPin = settings.pin;
        capturePending = true;
        refreshSessionState();
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            setStatus("Allow microphone access to stream phone microphone and app audio.", true);
            requestPermissions(
                    new String[]{Manifest.permission.RECORD_AUDIO},
                    REQUEST_AUDIO_PERMISSION
            );
            return;
        }
        requestScreenCaptureApproval();
    }

    private void connectInStandby() {
        ConnectionSettings settings = readConnectionSettings();
        if (settings == null) {
            selectTab(0);
            pinInput.requestFocus();
            return;
        }
        try {
            ConnectionStore.save(this, settings.host, settings.port, settings.pin);
            PhonePresenceService.start(
                    this, settings.host, settings.pin,
                    getSharedPreferences(CAMERA_PREFERENCES, MODE_PRIVATE)
                            .getBoolean(CAMERA_REQUESTS_ENABLED, false)
            );
            refreshSessionState();
            setStatus("Connecting. This PC is remembered until Disconnect.", true);
        } catch (RuntimeException error) {
            setStatus("Could not save or start the connection: " + error.getMessage(), false);
        }
    }

    private void disconnectFromComputer() {
        stopPcScreen();
        if (MirrorService.isSessionActive()) {
            MirrorService.requestStop(this);
        }
        PhonePresenceService.disconnect(this);
        refreshSessionState();
        setStatus("Disconnected. Saved PC pairing is kept; tap Connect to reconnect.", true);
    }

    private void confirmForgetComputer() {
        new android.app.AlertDialog.Builder(this)
                .setTitle("Forget saved PC?")
                .setMessage(
                        "This disconnects the phone and erases the saved address and PIN. "
                                + "You will need to enter them again to reconnect."
                )
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Forget PC", (dialog, which) -> forgetComputer())
                .show();
    }

    private void forgetComputer() {
        pcRemoteSessionPin = null;
        if (pcRemotePinInput != null) {
            pcRemotePinInput.setText("");
        }
        getPreferences(MODE_PRIVATE).edit().remove("pc_tls_fingerprint").apply();
        stopPcScreen();
        if (MirrorService.isSessionActive()) {
            MirrorService.requestStop(this);
        }
        PhonePresenceService.forget(this);
        refreshSessionState();
    }

    private ConnectionSettings readConnectionSettings() {
        String host = hostInput.getText().toString().trim();
        String pin = pinInput.getText().toString().trim();
        String portText = portInput.getText().toString().trim();
        hostInput.setError(null);
        portInput.setError(null);
        pinInput.setError(null);
        if (!isValidIpv4Address(host)) {
            hostInput.setError("Enter a valid IPv4 address");
            setStatus("The computer address must be a valid IPv4 address.", false);
            return null;
        }
        if (!portText.matches("[0-9]{1,5}")) {
            portInput.setError("Enter a port from 1 to 65535");
            setStatus("The port must be a number from 1 to 65535.", false);
            return null;
        }
        int port;
        try {
            port = Integer.parseInt(portText);
        } catch (NumberFormatException error) {
            portInput.setError("Enter a port from 1 to 65535");
            setStatus("The port must be a number from 1 to 65535.", false);
            return null;
        }
        if (port < 1 || port > 65535) {
            portInput.setError("Port must be from 1 to 65535");
            setStatus("The port must be a number from 1 to 65535.", false);
            return null;
        }
        if (!pin.matches("[0-9]{6}")) {
            pinInput.setError("Enter 6 digits");
            setStatus("The PIN must contain 6 digits.", false);
            return null;
        }
        return new ConnectionSettings(host, port, pin);
    }

    private static final class ConnectionSettings {
        final String host;
        final int port;
        final String pin;

        ConnectionSettings(String host, int port, String pin) {
            this.host = host;
            this.port = port;
            this.pin = pin;
        }
    }

    private void requestScreenCaptureApproval() {
        setStatus("Approve screen sharing to connect.", true);
        try {
            MediaProjectionManager manager =
                    (MediaProjectionManager) getSystemService(Context.MEDIA_PROJECTION_SERVICE);
            if (manager == null) {
                throw new IllegalStateException("Screen sharing is not available on this phone.");
            }
            startActivityForResult(manager.createScreenCaptureIntent(), REQUEST_CAPTURE);
        } catch (RuntimeException error) {
            capturePending = false;
            clearPendingConnection();
            refreshSessionState();
            setStatus("Could not request screen sharing: " + error.getMessage(), false);
        }
    }

    @Override
    public void onRequestPermissionsResult(
            int requestCode, String[] permissions, int[] grantResults
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQUEST_CAMERA_PERMISSION) {
            if (grantResults.length > 0
                    && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                enableCameraRequests();
            } else {
                setStatus("Camera permission was denied; desktop camera requests remain off.", false);
            }
            refreshPresenceState();
            return;
        }
        if (requestCode != REQUEST_AUDIO_PERMISSION || !capturePending) {
            return;
        }
        if (grantResults.length == 0
                || grantResults[0] != PackageManager.PERMISSION_GRANTED) {
            setStatus(
                    "Microphone permission was denied. Screen sharing will start without phone audio.",
                    false
            );
            requestScreenCaptureApproval();
            return;
        }
        requestScreenCaptureApproval();
    }

    private void stopMirroring() {
        if (MirrorService.isSessionActive()) {
            MirrorService.requestStop(this);
            refreshSessionState();
        } else {
            setStatus("There is no active mirror session.", false);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQUEST_FILES_TREE) {
            if (resultCode != RESULT_OK || data == null || data.getData() == null) {
                setStatus("Shared-folder access was not granted.", false);
                return;
            }
            Uri treeUri = data.getData();
            int grantFlags = data.getFlags()
                    & (Intent.FLAG_GRANT_READ_URI_PERMISSION
                    | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
            try {
                getContentResolver().takePersistableUriPermission(treeUri, grantFlags);
                PhoneFileAccess.saveFolderAccess(this, treeUri);
                phoneFilesStatus.setText("Shared folder access is ready for the PC.");
                phoneFilesStatus.setTextColor(ACCENT);
                setStatus("Shared storage access granted.", true);
            } catch (SecurityException error) {
                phoneFilesStatus.setText("Android could not retain folder access.");
                phoneFilesStatus.setTextColor(WARNING);
                setStatus("Could not retain folder access: " + error.getMessage(), false);
            }
            return;
        }
        if (requestCode != REQUEST_CAPTURE) {
            return;
        }
        capturePending = false;
        if (resultCode != RESULT_OK || data == null) {
            clearPendingConnection();
            refreshSessionState();
            setStatus("Screen sharing was not approved.", false);
            return;
        }

        Intent service = new Intent(this, MirrorService.class);
        service.putExtra(MirrorService.EXTRA_HOST, pendingHost);
        service.putExtra(MirrorService.EXTRA_PORT, pendingPort);
        service.putExtra(MirrorService.EXTRA_PIN, pendingPin);
        service.putExtra(MirrorService.EXTRA_KEEP_AWAKE,
                getPreferences(MODE_PRIVATE).getBoolean("keep_awake", false));
        service.putExtra(MirrorService.EXTRA_RESULT_CODE, resultCode);
        service.putExtra(MirrorService.EXTRA_RESULT_DATA, data);
        clearPendingConnection();
        try {
            startForegroundService(service);
            refreshSessionState();
        } catch (RuntimeException error) {
            setStatus("Could not start screen sharing: " + error.getMessage(), false);
            refreshSessionState();
        }
    }

    private boolean isValidIpv4Address(String address) {
        String[] parts = address.split("\\.", -1);
        if (parts.length != 4) {
            return false;
        }
        for (String part : parts) {
            if (!part.matches("[0-9]{1,3}")) {
                return false;
            }
            try {
                if (Integer.parseInt(part) > 255) {
                    return false;
                }
            } catch (NumberFormatException error) {
                return false;
            }
        }
        return true;
    }

    private void clearPendingConnection() {
        pendingHost = null;
        pendingPin = null;
        pendingPort = 0;
    }

    private void setStatus(String message, boolean positive) {
        if (status == null || statusIndicator == null) {
            return;
        }
        status.setText(message);
        int color = positive ? ACCENT : WARNING;
        status.setTextColor(color);
        statusIndicator.setTextColor(color);
    }

    private Button makeButton(String label, int background, int foreground) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setTextColor(foreground);
        button.setTextSize(14);
        button.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        button.setGravity(Gravity.CENTER);
        button.setPadding(dp(13), dp(9), dp(13), dp(9));
        button.setMinHeight(dp(48));
        button.setBackground(rounded(background, dp(13),
                background == Color.TRANSPARENT ? ACCENT : Color.rgb(45, 65, 77)));
        return button;
    }

    private TextView text(String value, int size, int color, boolean bold) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(size);
        view.setTextColor(color);
        if (bold) {
            view.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        }
        return view;
    }

    private GradientDrawable rounded(int fill, int radius, int stroke) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(fill);
        shape.setCornerRadius(radius);
        if (stroke != Color.TRANSPARENT) {
            shape.setStroke(dp(1), stroke);
        }
        return shape;
    }

    private LinearLayout.LayoutParams matchWrap() {
        return new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}
