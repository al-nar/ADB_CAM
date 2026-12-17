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
import android.location.Address;
import android.location.Geocoder;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Typeface;
import android.graphics.RectF;
import android.graphics.drawable.GradientDrawable;
import android.media.projection.MediaProjectionManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.MotionEvent;
import android.view.ScaleGestureDetector;
import android.view.ViewConfiguration;
import android.view.Window;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageButton;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.TextView;
import android.view.inputmethod.InputMethodManager;

import com.google.mlkit.vision.barcode.common.Barcode;
import com.google.mlkit.vision.codescanner.GmsBarcodeScanner;
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions;
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning;

import java.util.ArrayList;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

import org.json.JSONObject;

public final class MainActivity extends Activity {
    private static final int REQUEST_CAPTURE = 4101;
    private static final int REQUEST_AUDIO_PERMISSION = 4102;
    private static final int REQUEST_CAMERA_PERMISSION = 4103;
    private static final int REQUEST_FILES_TREE = 4104;
    private static final int REQUEST_PHONE_FILE_UPLOAD = 4105;
    private static final int REQUEST_PHONE_MIC_PERMISSION = 4110;
    private static final int REQUEST_PHONE_MIC_NOTIFICATIONS = 4111;
    private static final int PC_FILE_PAGE_SIZE = 200;
    static final String CAMERA_PREFERENCES = "camrec_camera";
    static final String CAMERA_REQUESTS_ENABLED = "camera_requests_enabled";
    private static final int BACKGROUND = Color.rgb(10, 18, 29);
    private static final int CARD = Color.rgb(28, 38, 58);
    private static final int FIELD = Color.rgb(10, 19, 31);
    private static final int TEXT = Color.rgb(237, 244, 246);
    private static final int MUTED = Color.rgb(151, 174, 190);
    private static final int ACCENT = Color.rgb(72, 218, 204);
    private static final int BLUE = Color.rgb(57, 170, 246);
    private static final int WARNING = Color.rgb(246, 190, 113);
    private static final int BORDER = Color.rgb(64, 86, 112);
    private static final long SESSION_REFRESH_MS = 500;
    private static final long ACTION_STATUS_DISPLAY_MS = 5_000;
    private static final long POWER_STATUS_DISPLAY_MS = ACTION_STATUS_DISPLAY_MS;
    private static final long PC_FILES_SEARCH_DEBOUNCE_MS = 350;
    private static final long PC_APPS_SEARCH_DEBOUNCE_MS = 350;
    private static final String[] TAB_LABELS = {
            "Home", "Screen", "Camera", "Files", "Apps", "Power"
    };

    private EditText hostInput;
    private EditText portInput;
    private EditText pinInput;
    private TextView status;
    private TextView statusIndicator;
    private TextView connectionBadge;
    private TextView controlsStatus;
    private TextView sessionStatus;
    private Button enableControls;
    private Button connectButton;
    private Button disconnectButton;
    private Button scanPairingQrButton;
    private LinearLayout savedComputersContainer;
    private Button cameraAccessButton;
    private Button phoneFilesButton;
    private TextView phoneFilesStatus;
    private final ArrayList<Button> recorderControlButtons = new ArrayList<>();
    private final ArrayList<View> tabPages = new ArrayList<>();
    private final ArrayList<LinearLayout> tabButtons = new ArrayList<>();
    private final ArrayList<NavigationIconView> tabIcons = new ArrayList<>();
    private final ArrayList<TextView> tabLabels = new ArrayList<>();
    private final java.util.ArrayDeque<Integer> tabHistory = new java.util.ArrayDeque<>();
    private final java.util.Set<Button> pcMediaRequests = new java.util.HashSet<>();
    private FrameLayout pageHost;
    private int selectedTab;
    private boolean tabHistoryReady;
    private boolean navigatingBack;
    private TextView recorderControlStatus;
    private final java.util.Map<Button, Runnable> pcMediaRepeatCallbacks =
            new java.util.HashMap<>();
    private final java.util.Set<Button> pcMediaHeldButtons = new java.util.HashSet<>();
    private EditText pcFingerprintInput;
    private EditText pcRemotePinInput;
    private ImageView pcScreenImage;
    private ImageView pcFullscreenImage;
    private float pcFullscreenZoom = 1f;
    private float pcFullscreenPanX;
    private float pcFullscreenPanY;
    private boolean pcFullscreenIsCamera;
    private TextView pcScreenStatus;
    private TextView pcFullscreenStatus;
    private Button pcScreenButton;
    private Button pcFullscreenButton;
    private TextView pcMediaStatus;
    private Button pcLocationButton;
    private TextView pcLocationStatus;
    private Button pcLocationGoogleMapsButton;
    private double pcLocationLatitude;
    private double pcLocationLongitude;
    private TextView pcFilesStatus;
    private TextView pcFilesPath;
    private TextView pcFilesCount;
    private LinearLayout pcFilesList;
    private Button pcFilesUpButton;
    private Button pcFilesNewFolderButton;
    private Button pcFilesRefreshButton;
    private Button pcFilesUploadButton;
    private EditText pcFilesSearchInput;
    private String pcFilesSearchQuery = "";
    private String pcFilesCurrentPath = "";
    private boolean pcFilesHasMore;
    private boolean pcFilesLoading;
    private int pcFilesRequestId;
    private boolean pcFilesUploading;
    private int pcFilesLoadedCount;
    private android.app.AlertDialog pcUploadDestinationDialog;
    private TextView pcUploadDestinationLabel;
    private TextView pcUploadDestinationStatus;
    private LinearLayout pcUploadDestinationFolders;
    private Button pcUploadDestinationUpButton;
    private String pcUploadDestinationPath = "";
    private boolean pcUploadDestinationLoading;
    private ImageView pcCameraImage;
    private TextView pcCameraStatus;
    private Button pcCameraButton;
    private Button pcCameraFullscreenButton;
    private Button pcCameraZoomButton;
    private boolean pcCameraZoomed;
    private volatile boolean pcCameraActive;
    private long pcCameraRetryDelayMs = 1200;
    private final AtomicBoolean pcCameraRequestActive = new AtomicBoolean();
    private final AtomicBoolean pcCameraHasFrame = new AtomicBoolean();
    private TextView pcPowerStatus;
    private Runnable pcPowerStatusClear;
    private Runnable actionStatusClear;
    private EditText pcUnlockPasswordInput;
    private Button pcUnlockButton;
    private EditText pcLoginUsernameInput;
    private EditText pcLoginPasswordInput;
    private Button pcLoginButton;
    private TextView pcLoginStatus;
    private Runnable pcLoginStatusClear;
    private Button pcChangePasswordButton;
    private TextView pcAppsStatus;
    private LinearLayout pcAppsList;
    private LinearLayout pcWindowsSection;
    private LinearLayout pcInstalledAppsSection;
    private Button pcWindowsTabButton;
    private Button pcInstalledAppsTabButton;
    private Button pcAppsRefreshButton;
    private Button pcAppsHiddenToggle;
    private EditText pcAppsSearchInput;
    private org.json.JSONArray pcAppsData;
    private boolean showHiddenPcApps;
    private boolean pcAppsLoading;
    private int pcAppsRequestId;
    private int pcAppsTotal;
    private boolean pcAppsTruncated;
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
    private final ExecutorService pcRemoteExecutor = Executors.newFixedThreadPool(4);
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
                                    if (pcFullscreenImage != null && !pcFullscreenIsCamera) {
                                        pcFullscreenImage.setImageBitmap(frame);
                                        applyPcFullscreenZoom(pcFullscreenImage);
                                    }
                                    pcScreenRetryDelayMs = 1200;
                                    pcFullscreenButton.setEnabled(true);
                                    if (pcScreenHasFrame.compareAndSet(false, true)) {
                                        setPcScreenMessage(
                                                "Live · view only",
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
                                        setStatus("PC screen connected.", true);
                                        pcPowerStatus.setText(
                                            "PC session ready."
                                        );
                                        pcPowerStatus.setTextColor(ACCENT);
                                    }
                                    if (pcScreenStatus.getText().toString()
                                            .startsWith("Connection interrupted")) {
                                        setPcScreenMessage(
                                                "Live · view only",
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
                                "Reconnecting…",
                                WARNING
                        );
                        uiHandler.postDelayed(pcScreenRefresh, retryDelay);
                        return;
                    }
                    setPcScreenMessage(error == null
                            ? "Stream ended · tap to retry."
                            : PcRemoteClient.userMessage(error), WARNING);
                    pcScreenActive = false;
                    clearPcScreenFrames();
                    pcScreenButton.setText("View screen");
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
    private final Runnable pcCameraRefresh = new Runnable() {
        @Override
        public void run() {
            if (!pcCameraActive || isFinishing() || isDestroyed()
                    || !pcCameraRequestActive.compareAndSet(false, true)) {
                return;
            }
            String host = hostInput.getText().toString().trim();
            String fingerprint = pcFingerprintInput.getText().toString().trim();
            String pin = currentPcSessionPin();
            pcRemoteExecutor.execute(() -> {
                Exception failure = null;
                try {
                    PcRemoteClient.streamCamera(
                            host, fingerprint, pin,
                            () -> pcCameraActive && !isFinishing(),
                            frame -> runOnUiThread(() -> {
                                if (pcCameraActive && !isFinishing()) {
                                    pcCameraImage.setImageBitmap(frame);
                                    if (pcFullscreenImage != null && pcFullscreenIsCamera) {
                                        pcFullscreenImage.setImageBitmap(frame);
                                        applyPcFullscreenZoom(pcFullscreenImage);
                                    }
                                    pcCameraRetryDelayMs = 1200;
                                    if (pcCameraHasFrame.compareAndSet(false, true)) {
                                        pcCameraFullscreenButton.setEnabled(true);
                                        setPcCameraMessage("PC camera connected · live view", ACCENT);
                                    }
                                }
                            })
                    );
                } catch (Exception error) {
                    failure = error;
                }
                Exception error = failure;
                runOnUiThread(() -> {
                    pcCameraRequestActive.set(false);
                    if (!pcCameraActive || isFinishing()) {
                        return;
                    }
                    if (error != null && PcRemoteClient.isRetryable(error)) {
                        long retryDelay = pcCameraRetryDelayMs;
                        pcCameraRetryDelayMs = Math.min(15000, pcCameraRetryDelayMs * 2);
                        setPcCameraMessage(
                                "Connection interrupted. Reconnecting…", WARNING
                        );
                        uiHandler.postDelayed(pcCameraRefresh, retryDelay);
                        return;
                    }
                    setPcCameraMessage(error == null
                            ? "PC camera stream ended. Tap Start to reconnect."
                            : PcRemoteClient.userMessage(error), WARNING);
                    pcCameraActive = false;
                    pcCameraImage.setImageDrawable(null);
                    pcCameraButton.setText("Start PC camera");
                    if (pcCameraFullscreenButton != null) {
                        pcCameraFullscreenButton.setEnabled(false);
                    }
                });
            });
        }
    };
    private Button startButton;
    private Button stopButton;
    private Button forgetConnectionButton;
    private TextView presenceStatus;
    private TextView phoneMicStatus;
    private Button phoneMicButton;
    private CheckBox keepAwake;
    private CheckBox includePhoneAudio;
    private boolean capturePending;
    private int orientationBeforeFullscreen = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED;
    private final BroadcastReceiver manualDisconnectReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            stopPcScreen();
            stopPcCamera();
            boolean forgetRequested = intent.getBooleanExtra("forget_requested", false);
            boolean cleared = intent.getBooleanExtra("saved_data_cleared", false);
            if (forgetRequested) {
                pcRemoteSessionPin = null;
                if (pcRemotePinInput != null) {
                    pcRemotePinInput.setText("");
                }
            }
            setStatus(!forgetRequested
                    ? "Disconnected"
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
    private String displayedPresenceStatus;
    private boolean pairingScanActive;
    private boolean savedComputersEmpty;
    private com.google.android.gms.tasks.Task<Barcode> pairingScanTask;
    private final Handler uiHandler = new Handler(Looper.getMainLooper());
    private final Runnable pcFilesSearchDebounce = this::searchPcFiles;
    private final Runnable pcAppsSearchDebounce = this::refreshPcApps;
    private final Runnable pairingScanReturnRecovery = () -> {
        if (pairingScanActive && !isFinishing() && !isDestroyed()) {
            com.google.android.gms.tasks.Task<Barcode> task = pairingScanTask;
            if (task != null && task.isComplete()) {
                handlePairingScanResult(task);
            } else {
                finishPairingQrScan();
                setStatus(
                        "The scanner closed without returning the QR data. Try scanning again.",
                        false
                );
            }
        }
    };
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
        getWindow().setStatusBarColor(Color.rgb(12, 35, 44));
        getWindow().setNavigationBarColor(Color.rgb(13, 16, 29));
        getWindow().setStatusBarContrastEnforced(false);
        getWindow().setNavigationBarContrastEnforced(false);
        SharedPreferences saved = getPreferences(MODE_PRIVATE);
        ConnectionStore.Credentials remembered = null;
        ConnectionStore.Draft draft = null;
        ConnectionStore.Computer activeComputer = null;
        ConnectionStore.RemoteDraft remoteDraft = new ConnectionStore.RemoteDraft("", "");
        String restoreError = null;
        try {
            remembered = ConnectionStore.load(this);
            draft = ConnectionStore.loadDraft(this);
            activeComputer = ConnectionStore.activeComputer(this);
        } catch (RuntimeException error) {
            restoreError = error.getMessage();
        }
        String initialHost = activeComputer != null
                ? activeComputer.host
                : draft != null && !draft.host.isEmpty()
                ? draft.host : remembered == null ? "" : remembered.host;
        String initialPort = activeComputer != null
                ? Integer.toString(activeComputer.port)
                : draft != null && !draft.port.isEmpty()
                ? draft.port
                : remembered == null ? "" : Integer.toString(remembered.port);
        String initialPin = activeComputer != null
                ? activeComputer.pin
                : draft != null && !draft.pin.isEmpty()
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
        root.setPadding(0, dp(8), 0, dp(6));
        root.setBackground(verticalGradient(
                Color.rgb(8, 24, 31),
                Color.rgb(12, 31, 42),
                Color.rgb(17, 26, 43)
        ));
        addHeader(root);

        LinearLayout tabBar = new LinearLayout(this);
        tabBar.setOrientation(LinearLayout.HORIZONTAL);
        tabBar.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams tabBarParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(68)
        );
        tabBarParams.topMargin = dp(4);
        tabBarParams.bottomMargin = -dp(6);
        tabBar.setPadding(dp(8), dp(5), dp(8), dp(5));
        tabBar.setBackgroundColor(Color.rgb(8, 24, 31));

        pageHost = new FrameLayout(this);
        pageHost.setPadding(0, 0, 0, 0);
        pageHost.setClipToPadding(false);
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
            LinearLayout tab = new LinearLayout(this);
            tab.setOrientation(LinearLayout.VERTICAL);
            tab.setGravity(Gravity.CENTER);
            tab.setPadding(dp(2), dp(3), dp(2), dp(3));
            tab.setContentDescription(TAB_LABELS[i] + " tab");
            tab.setBackground(rounded(Color.TRANSPARENT, dp(14), Color.TRANSPARENT));
            tab.setOnClickListener(view -> selectTab(tabIndex));
            NavigationIconView icon = new NavigationIconView(this, i);
            tab.addView(icon, new LinearLayout.LayoutParams(dp(23), dp(23)));
            TextView label = text(TAB_LABELS[i], 10, MUTED, false);
            label.setGravity(Gravity.CENTER);
            LinearLayout.LayoutParams labelParams = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
            );
            labelParams.topMargin = dp(2);
            tab.addView(label, labelParams);
            tabBar.addView(tab, new LinearLayout.LayoutParams(
                    0, ViewGroup.LayoutParams.MATCH_PARENT, 1f
            ));
            tabButtons.add(tab);
            tabIcons.add(icon);
            tabLabels.add(label);
        }
        int restoredTab = savedInstanceState == null
                ? saved.getInt("selected_tab", 0)
                : savedInstanceState.getInt("selected_tab", saved.getInt("selected_tab", 0));
        selectTab(getIntent().getIntExtra("open_tab", restoredTab));
        tabHistoryReady = true;

        LinearLayout content = homeContent;
        TextView heading = text("Your PC", 25, TEXT, true);
        heading.setPadding(0, dp(12), 0, dp(10));
        content.addView(heading, matchWrap());

        LinearLayout connectionCard = addCard(content, "", "");
        savedComputersContainer = new LinearLayout(this);
        savedComputersContainer.setOrientation(LinearLayout.VERTICAL);
        connectionCard.addView(savedComputersContainer, matchWrap());
        refreshSavedComputers();
        connectButton = makeButton("Pair PC", ACCENT, Color.rgb(7, 29, 32));
        LinearLayout.LayoutParams connectParams = matchWrap();
        connectParams.topMargin = dp(8);
        connectionCard.addView(connectButton, connectParams);
        connectButton.setOnClickListener(view -> {
            if (PhonePresenceService.isRunning() || MirrorService.isSessionActive()) {
                disconnectFromComputer();
            } else if (hostInput.getText().toString().trim().isEmpty()) {
                scanPcPairingQr();
            } else {
                connectInStandby();
            }
        });
        presenceStatus = text(restoreError == null
                ? PhonePresenceService.getStatus()
                : "Saved connection unavailable: " + restoreError, 13, MUTED, false);
        presenceStatus.setGravity(Gravity.CENTER);
        presenceStatus.setPadding(dp(4), dp(12), dp(4), dp(12));
        connectionCard.addView(presenceStatus, matchWrap());
        disconnectButton = makeButton("Disconnect", Color.rgb(37, 49, 58), TEXT);
        disconnectButton.setVisibility(View.GONE);
        disconnectButton.setOnClickListener(view -> disconnectFromComputer());
        forgetConnectionButton = makeButton(
                "Remove selected computer", Color.rgb(37, 49, 58), WARNING
        );
        forgetConnectionButton.setVisibility(View.GONE);

        View connectionDivider = new View(this);
        connectionDivider.setBackgroundColor(Color.rgb(48, 77, 89));
        LinearLayout.LayoutParams connectionDividerParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(1)
        );
        connectionDividerParams.topMargin = dp(3);
        connectionDividerParams.bottomMargin = dp(12);
        connectionCard.addView(connectionDivider, connectionDividerParams);
        scanPairingQrButton = makeButton("Scan QR", Color.TRANSPARENT, TEXT);
        scanPairingQrButton.setAllCaps(false);
        scanPairingQrButton.setVisibility(savedComputersEmpty ? View.GONE : View.VISIBLE);
        connectionCard.addView(scanPairingQrButton, matchWrap());
        scanPairingQrButton.setOnClickListener(view -> scanPcPairingQr());
        Button manualSetupButton = makeButton("Manual setup", Color.TRANSPARENT, ACCENT);
        manualSetupButton.setAllCaps(false);
        LinearLayout.LayoutParams manualSetupButtonParams = matchWrap();
        manualSetupButtonParams.topMargin = dp(8);
        connectionCard.addView(manualSetupButton, manualSetupButtonParams);
        LinearLayout manualSetupPanel = new LinearLayout(this);
        manualSetupPanel.setOrientation(LinearLayout.VERTICAL);
        manualSetupPanel.setVisibility(View.GONE);
        LinearLayout.LayoutParams manualSetupPanelParams = matchWrap();
        manualSetupPanelParams.topMargin = dp(8);
        connectionCard.addView(manualSetupPanel, manualSetupPanelParams);
        manualSetupButton.setOnClickListener(view -> {
            boolean showManualSetup = manualSetupPanel.getVisibility() != View.VISIBLE;
            manualSetupPanel.setVisibility(showManualSetup ? View.VISIBLE : View.GONE);
            manualSetupButton.setText(showManualSetup ? "Cancel" : "Manual setup");
        });
        hostInput = addField(manualSetupPanel, "PC address",
                initialHost,
                android.text.InputType.TYPE_CLASS_TEXT
                        | android.text.InputType.TYPE_TEXT_VARIATION_URI);

        LinearLayout connectionRow = new LinearLayout(this);
        connectionRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams rowParams = matchWrap();
        rowParams.topMargin = dp(12);
        manualSetupPanel.addView(connectionRow, rowParams);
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
                "",
                11, MUTED, false
        );
        pairingNote.setPadding(0, dp(5), 0, 0);
        manualSetupPanel.addView(pairingNote, matchWrap());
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
        forgetConnectionButton.setOnClickListener(view -> confirmForgetComputer());

        LinearLayout phoneMicCard = addCard(content, "Phone microphone", "");
        phoneMicStatus = text("Off", 12, MUTED, false);
        phoneMicStatus.setPadding(0, 0, 0, dp(5));
        phoneMicCard.addView(phoneMicStatus, matchWrap());
        phoneMicButton = makeButton("Mic on", ACCENT, Color.rgb(7, 29, 32));
        phoneMicCard.addView(phoneMicButton, matchWrap());
        phoneMicButton.setOnClickListener(view -> togglePhoneMicrophone());
        refreshPhoneMicrophoneState();

        LinearLayout phoneCameraCard = addCard(cameraContent, "PHONE CAMERA",
                "Let the PC use your phone camera.");
        cameraAccessButton = makeButton("", Color.rgb(37, 49, 58), TEXT);
        cameraAccessButton.setOnClickListener(view -> toggleCameraRequests());
        phoneCameraCard.addView(cameraAccessButton, matchWrap());

        LinearLayout pcCameraCard = addCard(cameraContent, "PC CAMERA",
                "View the camera connected to the paired computer.");
        pcCameraButton = makeButton("Start PC camera", ACCENT, Color.rgb(7, 29, 32));
        pcCameraCard.addView(pcCameraButton, matchWrap());
        pcCameraButton.setOnClickListener(view -> togglePcCamera());
        pcCameraFullscreenButton = makeButton("Full screen", CARD, TEXT);
        pcCameraFullscreenButton.setEnabled(false);
        LinearLayout.LayoutParams cameraFullscreenParams = matchWrap();
        cameraFullscreenParams.topMargin = dp(7);
        pcCameraCard.addView(pcCameraFullscreenButton, cameraFullscreenParams);
        pcCameraFullscreenButton.setOnClickListener(view -> showPcLiveFullscreen(true));
        pcCameraZoomButton = makeButton("Zoom in", CARD, TEXT);
        LinearLayout.LayoutParams pcCameraZoomParams = matchWrap();
        pcCameraZoomParams.topMargin = dp(7);
        pcCameraCard.addView(pcCameraZoomButton, pcCameraZoomParams);
        pcCameraZoomButton.setEnabled(false);
        pcCameraZoomButton.setOnClickListener(view -> togglePcCameraZoom());
        pcCameraStatus = text("Connect in standby and enter the PC remote PIN to view its camera.",
                12, MUTED, false);
        pcCameraStatus.setPadding(0, dp(8), 0, 0);
        pcCameraCard.addView(pcCameraStatus, matchWrap());
        pcCameraImage = new ImageView(this);
        pcCameraImage.setContentDescription("Live view of the paired PC camera");
        pcCameraImage.setAdjustViewBounds(true);
        pcCameraImage.setScaleType(ImageView.ScaleType.FIT_CENTER);
        pcCameraImage.setBackground(rounded(FIELD, dp(12), Color.rgb(43, 62, 73)));
        LinearLayout.LayoutParams pcCameraImageParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(240)
        );
        pcCameraImageParams.topMargin = dp(10);
        pcCameraCard.addView(pcCameraImage, pcCameraImageParams);

        LinearLayout recorderCard = addCard(cameraContent, "PC RECORDER",
                "");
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

        LinearLayout controlsCard = addCard(screenContent, "PHONE CONTROLS", "");
        controlsStatus = text("", 13, MUTED, false);
        controlsStatus.setPadding(0, dp(8), 0, dp(8));
        controlsCard.addView(controlsStatus, matchWrap());
        enableControls = makeButton("", CARD, TEXT);
        enableControls.setOnClickListener(view ->
                startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        controlsCard.addView(enableControls, matchWrap());

        LinearLayout sessionCard = addCard(screenContent, "PHONE MIRROR", "");
        keepAwake = new CheckBox(this);
        keepAwake.setText("Keep awake");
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
        includePhoneAudio = new CheckBox(this);
        includePhoneAudio.setText("Phone audio");
        includePhoneAudio.setTextColor(TEXT);
        includePhoneAudio.setTextSize(14);
        includePhoneAudio.setButtonTintList(new ColorStateList(
                new int[][]{new int[]{android.R.attr.state_checked}, new int[]{}},
                new int[]{ACCENT, MUTED}
        ));
        includePhoneAudio.setChecked(saved.getBoolean("include_phone_audio", false));
        includePhoneAudio.setOnCheckedChangeListener((button, checked) ->
                saved.edit().putBoolean("include_phone_audio", checked).apply());
        sessionCard.addView(includePhoneAudio, matchWrap());
        Button connectForMirroringButton = makeButton(
                "Connect", CARD, TEXT
        );
        LinearLayout.LayoutParams connectForMirroringParams = matchWrap();
        connectForMirroringParams.bottomMargin = dp(8);
        sessionCard.addView(connectForMirroringButton, connectForMirroringParams);
        connectForMirroringButton.setOnClickListener(view -> connectInStandby());
        startButton = makeButton("Mirror", ACCENT, Color.rgb(7, 29, 32));
        startButton.setOnClickListener(view -> requestScreenCapture());
        sessionCard.addView(startButton, matchWrap());
        stopButton = makeButton("Stop", Color.rgb(37, 49, 58), TEXT);
        LinearLayout.LayoutParams stopParams = matchWrap();
        stopParams.topMargin = dp(9);
        sessionCard.addView(stopButton, stopParams);
        stopButton.setOnClickListener(view -> stopMirroring());
        sessionStatus = text("", 12, MUTED, false);
        sessionStatus.setGravity(Gravity.CENTER);
        sessionStatus.setPadding(0, dp(12), 0, 0);
        sessionCard.addView(sessionStatus, matchWrap());

        LinearLayout pcScreenCard = addCard(screenContent, "PC SCREEN", "");
        pcFingerprintInput = addField(
                pcScreenCard, "PC code / SHA-256", "",
                android.text.InputType.TYPE_CLASS_TEXT
                        | android.text.InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
        );
        pcFingerprintInput.setSingleLine(false);
        pcFingerprintInput.setMaxLines(3);
        pcFingerprintInput.setHorizontallyScrolling(false);
        pcFingerprintInput.setMinHeight(dp(46));
        pcFingerprintInput.setLayoutParams(new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        pcFingerprintInput.setTextSize(12);
        pcFingerprintInput.setFilters(new android.text.InputFilter[]{
                (source, start, end, dest, dstart, dend) -> {
                    String input = source.subSequence(start, end).toString();
                    String filtered = input.replace("\n", "").replace("\r", "");
                    return input.equals(filtered) ? null : filtered;
                }
        });
        String savedFingerprint = getPreferences(MODE_PRIVATE)
                .getString("pc_tls_fingerprint", "");
        pcFingerprintInput.setText(!remoteDraft.fingerprint.isEmpty()
                ? remoteDraft.fingerprint
                : activeComputer == null ? savedFingerprint : "");
        pcRemotePinInput = addField(
                pcScreenCard, "Remote PIN",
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
        pcScreenStatus = text("View only · zoom full screen.",
                12, MUTED, false);
        pcScreenStatus.setPadding(0, dp(8), 0, dp(8));
        pcScreenCard.addView(pcScreenStatus, matchWrap());
        pcScreenButton = makeButton("View screen", ACCENT, Color.rgb(7, 29, 32));
        pcScreenCard.addView(pcScreenButton, matchWrap());
        pcScreenButton.setOnClickListener(view -> togglePcScreen());
        pcFullscreenButton = makeButton("Full screen", CARD, TEXT);
        pcFullscreenButton.setEnabled(false);
        LinearLayout.LayoutParams fullscreenParams = matchWrap();
        fullscreenParams.topMargin = dp(8);
        pcScreenCard.addView(pcFullscreenButton, fullscreenParams);
        pcFullscreenButton.setOnClickListener(view -> showPcLiveFullscreen(false));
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
        LinearLayout pcMediaCard = addCard(screenContent, "PC AUDIO & DISPLAY", "");
        LinearLayout pcVolumeRow = addActionRow(pcMediaCard);
        addPcMediaControl(pcVolumeRow, "Vol −", "volume_down");
        addPcMediaControl(pcVolumeRow, "Vol +", "volume_up");
        LinearLayout pcBrightnessRow = addActionRow(pcMediaCard);
        addPcMediaControl(pcBrightnessRow, "Bright −", "brightness_down");
        addPcMediaControl(pcBrightnessRow, "Bright +", "brightness_up");
        pcMediaStatus = text("Connect to control PC.", 12, MUTED, false);
        pcMediaStatus.setPadding(0, dp(7), 0, 0);
        pcMediaCard.addView(pcMediaStatus, matchWrap());
        LinearLayout pcLocationCard = addCard(screenContent, "LOCATION", "");
        pcLocationButton = makeButton("Find PC", CARD, TEXT);
        pcLocationCard.addView(pcLocationButton, matchWrap());
        pcLocationButton.setOnClickListener(view -> findPcLocation());
        pcLocationStatus = text("Not requested.", 12, MUTED, false);
        pcLocationStatus.setTextIsSelectable(true);
        pcLocationStatus.setPadding(0, dp(8), 0, 0);
        pcLocationCard.addView(pcLocationStatus, matchWrap());
        pcLocationGoogleMapsButton = makeButton("Open maps", CARD, TEXT);
        pcLocationGoogleMapsButton.setVisibility(View.GONE);
        pcLocationCard.addView(pcLocationGoogleMapsButton, matchWrap());
        pcLocationGoogleMapsButton.setOnClickListener(
                view -> openPcLocationInGoogleMaps()
        );
        LinearLayout loginCard = addCard(powerContent, "STARTUP LOGIN",
                "");
        TextView loginNote = text(
                "Startup sign-in is available only through the optional Linux LightDM service. "
                        + "Windows sign-in must be completed at the PC.",
                11, MUTED, false
        );
        loginNote.setPadding(0, 0, 0, dp(7));
        loginCard.addView(loginNote, matchWrap());
        pcLoginUsernameInput = addField(
                loginCard, "Linux username", "",
                android.text.InputType.TYPE_CLASS_TEXT
                        | android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        );
        pcLoginUsernameInput.setSaveEnabled(false);
        pcLoginUsernameInput.setFilters(new android.text.InputFilter[]{
                new android.text.InputFilter.LengthFilter(32)
        });
        pcLoginPasswordInput = addField(
                loginCard, "Linux password", "",
                android.text.InputType.TYPE_CLASS_TEXT
                        | android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
        );
        pcLoginPasswordInput.setSaveEnabled(false);
        pcLoginPasswordInput.setImportantForAutofill(
                View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
        );
        pcLoginPasswordInput.setFilters(new android.text.InputFilter[]{
                new android.text.InputFilter.LengthFilter(256)
        });
        pcLoginButton = makeButton("Sign in to Linux", ACCENT, Color.rgb(7, 29, 32));
        LinearLayout.LayoutParams pcLoginButtonParams = matchWrap();
        pcLoginButtonParams.topMargin = dp(8);
        loginCard.addView(pcLoginButton, pcLoginButtonParams);
        pcLoginButton.setOnClickListener(view -> submitPcLogin());
        pcLoginStatus = text(
                "The PC must be at the login screen.",
                12, MUTED, false
        );
        pcLoginStatus.setPadding(0, dp(8), 0, 0);
        loginCard.addView(pcLoginStatus, matchWrap());

        LinearLayout powerCard = addCard(powerContent, "PC POWER & ACCOUNT",
                "Lock, wake, manage the PC account password, or control PC power.");
        TextView powerSetupNote = text(
                "",
                12, MUTED, false
        );
        powerSetupNote.setPadding(0, 0, 0, dp(5));
        powerCard.addView(powerSetupNote, matchWrap());
        LinearLayout powerOffRow = addActionRow(powerCard);
        addPcPowerButton(powerOffRow, "⏻  Power off PC", "poweroff", true);
        pcUnlockPasswordInput = addField(
                powerCard,
                "PC account password",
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
        LinearLayout.LayoutParams unlockButtonParams = matchWrap();
        unlockButtonParams.topMargin = dp(8);
        powerCard.addView(pcUnlockButton, unlockButtonParams);
        pcUnlockButton.setOnClickListener(view -> confirmPcUnlock());
        TextView passwordChangeNote = text(
                "",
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
        addPcPowerButton(powerRowTwo, "Hibernate", "hibernate", true);
        addPcPowerButton(powerRowTwo, "Reboot", "reboot", true);
        pcPowerStatus = text("Connect the PC screen first.", 12, MUTED, false);
        pcPowerStatus.setPadding(0, dp(9), 0, 0);
        powerCard.addView(pcPowerStatus, matchWrap());
        LinearLayout wakeRow = addActionRow(powerCard);
        addPcPowerButton(wakeRow, "Wake PC", "wake", false);
        LinearLayout appCard = addCard(appsContent, "PC APPS", "");
        LinearLayout appModeRow = addActionRow(appCard);
        pcWindowsTabButton = makeButton("Windows", CARD, TEXT);
        pcInstalledAppsTabButton = makeButton("Installed", CARD, TEXT);
        appModeRow.addView(pcWindowsTabButton, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));
        LinearLayout.LayoutParams installedTabParams = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        );
        installedTabParams.leftMargin = dp(8);
        appModeRow.addView(pcInstalledAppsTabButton, installedTabParams);
        pcWindowsTabButton.setOnClickListener(view -> selectPcAppsMode(false));
        pcInstalledAppsTabButton.setOnClickListener(view -> selectPcAppsMode(true));
        pcWindowsSection = new LinearLayout(this);
        pcWindowsSection.setOrientation(LinearLayout.VERTICAL);
        appCard.addView(pcWindowsSection, matchWrap());
        pcInstalledAppsSection = new LinearLayout(this);
        pcInstalledAppsSection.setOrientation(LinearLayout.VERTICAL);
        appCard.addView(pcInstalledAppsSection, matchWrap());
        TextView openWindowsHeading = text("OPEN WINDOWS", 11, ACCENT, true);
        openWindowsHeading.setPadding(0, dp(4), 0, dp(5));
        pcWindowsSection.addView(openWindowsHeading, matchWrap());
        pcWindowsRefreshButton = makeButton("Refresh open windows", CARD, TEXT);
        pcWindowsSection.addView(pcWindowsRefreshButton, matchWrap());
        pcWindowsRefreshButton.setOnClickListener(view -> refreshPcWindows());
        pcWindowsStatus = text("Connect to the PC to view open windows.", 12, MUTED, false);
        pcWindowsStatus.setPadding(0, dp(6), 0, dp(4));
        pcWindowsSection.addView(pcWindowsStatus, matchWrap());
        pcWindowsList = new LinearLayout(this);
        pcWindowsList.setOrientation(LinearLayout.VERTICAL);
        pcWindowsSection.addView(pcWindowsList, matchWrap());
        TextView installedAppsHeading = text("INSTALLED APPS", 11, ACCENT, true);
        installedAppsHeading.setPadding(0, dp(8), 0, dp(5));
        pcInstalledAppsSection.addView(installedAppsHeading, matchWrap());
        LinearLayout pcAppsSearchRow = addActionRow(pcInstalledAppsSection);
        pcAppsSearchInput = addCompactSearchField(
                pcAppsSearchRow, "Search PC apps",
                android.text.InputType.TYPE_CLASS_TEXT
                        | android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        );
        pcAppsRefreshButton = makeIconButton("↻", "Refresh installed apps");
        pcAppsSearchRow.addView(pcAppsRefreshButton, iconButtonParams());
        pcAppsRefreshButton.setOnClickListener(view -> refreshPcApps());
        pcAppsSearchInput.addTextChangedListener(new android.text.TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence value, int start, int count, int after) {}

            @Override
            public void onTextChanged(CharSequence value, int start, int before, int count) {
                pcAppsRequestId++;
                uiHandler.removeCallbacks(pcAppsSearchDebounce);
                renderPcApps();
                uiHandler.postDelayed(
                        pcAppsSearchDebounce, PC_APPS_SEARCH_DEBOUNCE_MS
                );
            }

            @Override
            public void afterTextChanged(android.text.Editable value) {}
        });
        pcAppsHiddenToggle = makeButton("Show hidden apps", Color.TRANSPARENT, ACCENT);
        pcAppsHiddenToggle.setTextSize(11);
        pcAppsHiddenToggle.setPadding(dp(6), dp(2), dp(6), dp(2));
        pcInstalledAppsSection.addView(pcAppsHiddenToggle, wrapEnd());
        pcAppsHiddenToggle.setOnClickListener(view -> {
            showHiddenPcApps = !showHiddenPcApps;
            renderPcApps();
        });
        pcAppsStatus = text("Connect the live PC screen to continue.", 12, MUTED, false);
        pcAppsStatus.setPadding(0, dp(8), 0, dp(5));
        pcInstalledAppsSection.addView(pcAppsStatus, matchWrap());
        pcAppsList = new LinearLayout(this);
        pcAppsList.setOrientation(LinearLayout.VERTICAL);
        pcInstalledAppsSection.addView(pcAppsList, matchWrap());
        TextView diagnosticsHeading = text("PC DIAGNOSTICS", 11, ACCENT, true);
        diagnosticsHeading.setPadding(0, dp(9), 0, dp(5));
        pcInstalledAppsSection.addView(diagnosticsHeading, matchWrap());
        LinearLayout diagnosticsRowOne = addActionRow(pcInstalledAppsSection);
        addPcDiagnosticButton(diagnosticsRowOne, "System info", "system_info");
        addPcDiagnosticButton(diagnosticsRowOne, "Disk space", "disk_space");
        LinearLayout diagnosticsRowTwo = addActionRow(pcInstalledAppsSection);
        addPcDiagnosticButton(diagnosticsRowTwo, "Network status", "network_status");
        addPcDiagnosticButton(diagnosticsRowTwo, "AL-LINK status", "camrec_status");
        pcDiagnosticsStatus = text("", 12, MUTED, false);
        pcDiagnosticsStatus.setTextIsSelectable(true);
        pcDiagnosticsStatus.setPadding(0, dp(7), 0, dp(3));
        pcInstalledAppsSection.addView(pcDiagnosticsStatus, matchWrap());
        selectPcAppsMode(false);
        LinearLayout androidToolsCard = addCard(appsContent, "ANDROID DEVICE TOOLS",
                "Install apps, manage launchers, share files, and inspect this phone.");
        Button openAndroidTools = makeButton("Open Android device tools", CARD, ACCENT);
        androidToolsCard.addView(openAndroidTools, matchWrap());
        openAndroidTools.setOnClickListener(view ->
                startActivity(new Intent(this, AndroidToolsActivity.class)));
        LinearLayout pcFilesCard = filesContent;
        LinearLayout pcFilesHeadingRow = new LinearLayout(this);
        pcFilesHeadingRow.setGravity(Gravity.CENTER_VERTICAL);
        pcFilesCard.addView(pcFilesHeadingRow, matchWrap());
        pcFilesPath = text("PC home", 13, TEXT, true);
        pcFilesPath.setSingleLine(true);
        pcFilesPath.setEllipsize(android.text.TextUtils.TruncateAt.MIDDLE);
        pcFilesHeadingRow.addView(pcFilesPath, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));
        pcFilesCount = text("", 11, MUTED, false);
        pcFilesHeadingRow.addView(pcFilesCount, wrapEnd());

        LinearLayout pcFilesActions = addActionRow(pcFilesCard);
        pcFilesSearchInput = addCompactSearchField(
                pcFilesActions, "Search PC files",
                android.text.InputType.TYPE_CLASS_TEXT
                        | android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        );
        pcFilesUpButton = makeIconButton("↑", "Go to parent folder");
        pcFilesActions.addView(pcFilesUpButton, iconButtonParams());
        pcFilesNewFolderButton = makeIconButton("+", "Create folder");
        pcFilesActions.addView(pcFilesNewFolderButton, iconButtonParams());
        pcFilesRefreshButton = makeIconButton("↻", "Refresh PC files");
        pcFilesActions.addView(pcFilesRefreshButton, iconButtonParams());
        pcFilesUpButton.setEnabled(false);
        pcFilesNewFolderButton.setOnClickListener(view -> promptCreatePcFolder());
        pcFilesSearchInput.setImeOptions(
                android.view.inputmethod.EditorInfo.IME_ACTION_SEARCH
        );
        pcFilesSearchInput.addTextChangedListener(new android.text.TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence value, int start, int count, int after) {}

            @Override
            public void onTextChanged(CharSequence value, int start, int before, int count) {
                pcFilesRequestId++;
                pcFilesLoading = false;
                pcFilesRefreshButton.setEnabled(true);
                pcFilesUpButton.setEnabled(!pcFilesCurrentPath.isEmpty());
                uiHandler.removeCallbacks(pcFilesSearchDebounce);
                uiHandler.postDelayed(pcFilesSearchDebounce, PC_FILES_SEARCH_DEBOUNCE_MS);
            }

            @Override
            public void afterTextChanged(android.text.Editable value) {}
        });
        pcFilesStatus = text("Connect the secure PC session to browse files.", 12, MUTED, false);
        pcFilesStatus.setPadding(dp(2), dp(4), dp(2), dp(4));
        pcFilesCard.addView(pcFilesStatus, matchWrap());
        pcFilesList = new LinearLayout(this);
        pcFilesList.setOrientation(LinearLayout.VERTICAL);
        pcFilesCard.addView(pcFilesList, matchWrap());
        pcFilesUploadButton = makeButton(
                "Send from phone", ACCENT, Color.rgb(7, 29, 32)
        );
        pcFilesUploadButton.setAllCaps(false);
        LinearLayout.LayoutParams uploadButtonParams = matchWrap();
        uploadButtonParams.topMargin = dp(8);
        pcFilesCard.addView(pcFilesUploadButton, uploadButtonParams);
        pcFilesUploadButton.setOnClickListener(view -> choosePhoneFilesForUpload());
        pcFilesRefreshButton.setOnClickListener(view -> loadPcFiles(false));
        pcFilesUpButton.setOnClickListener(view -> navigatePcFilesUp());
        LinearLayout phoneFilesCard = addCard(filesContent, "PHONE FILE ACCESS", "");
        phoneFilesButton = makeButton("Choose Folder", CARD, TEXT);
        phoneFilesCard.addView(phoneFilesButton, matchWrap());
        phoneFilesButton.setOnClickListener(view -> chooseSharedFilesFolder());
        phoneFilesStatus = text("", 12, MUTED, false);
        phoneFilesStatus.setPadding(0, dp(7), 0, 0);
        phoneFilesStatus.setText(PhoneFileAccess.hasFolderAccess(this)
                ? "Ready." : "Grant access.");
        phoneFilesCard.addView(phoneFilesStatus, matchWrap());
        LinearLayout statusCard = new LinearLayout(this);
        statusCard.setGravity(Gravity.CENTER_VERTICAL);
        statusCard.setPadding(dp(11), dp(8), dp(11), dp(8));
        statusCard.setBackground(rounded(
                Color.argb(205, 31, 39, 57), dp(14), Color.rgb(55, 66, 87)
        ));
        LinearLayout.LayoutParams statusParams = matchWrap();
        statusParams.leftMargin = dp(12);
        statusParams.rightMargin = dp(12);
        statusParams.topMargin = dp(3);
        statusParams.bottomMargin = dp(5);
        root.addView(statusCard, statusParams);
        statusIndicator = text("●", 13, MUTED, true);
        statusCard.addView(statusIndicator, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        status = text("Ready", 11, MUTED, false);
        status.setPadding(dp(10), 0, 0, 0);
        statusCard.addView(status, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));
        TextView footerBrand = text("@al-bert", 9, Color.rgb(181, 198, 208), true);
        footerBrand.setPadding(dp(6), dp(3), dp(6), dp(3));
        footerBrand.setBackground(rounded(
                Color.argb(226, 31, 39, 57), dp(9), Color.rgb(73, 91, 112)
        ));
        statusCard.addView(footerBrand, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));

        View navigationDivider = new View(this);
        navigationDivider.setBackgroundColor(Color.rgb(30, 55, 66));
        LinearLayout.LayoutParams dividerParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(1)
        );
        root.addView(navigationDivider, dividerParams);
        root.addView(tabBar, tabBarParams);

        FrameLayout appFrame = new FrameLayout(this);
        appFrame.addView(root, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
        ));
        setContentView(appFrame);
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
        handlePairingIntent(getIntent());
    }

    private void addHeader(LinearLayout parent) {
        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);
        header.setPadding(dp(10), 0, dp(10), 0);
        parent.addView(header, matchWrap());

        TextView mark = text("AL", 15, Color.rgb(7, 29, 32), true);
        mark.setGravity(Gravity.CENTER);
        mark.setBackground(rounded(ACCENT, dp(13), Color.TRANSPARENT));
        header.addView(mark, new LinearLayout.LayoutParams(dp(42), dp(42)));

        LinearLayout brand = new LinearLayout(this);
        brand.setOrientation(LinearLayout.VERTICAL);
        brand.setPadding(dp(11), 0, 0, 0);
        header.addView(brand, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));
        brand.addView(text("AL-LINK", 15, TEXT, true), matchWrap());
        brand.addView(text("REMOTE PC CONTROL", 9, MUTED, true), matchWrap());
        connectionBadge = text("●  Connected", 9, ACCENT, true);
        connectionBadge.setGravity(Gravity.CENTER);
        connectionBadge.setPadding(dp(9), dp(6), dp(9), dp(6));
        connectionBadge.setBackground(rounded(
                Color.argb(74, 62, 218, 196), dp(16), Color.argb(130, 62, 218, 196)
        ));
        header.addView(connectionBadge, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));

    }

    private LinearLayout addTabPage() {
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setClipToPadding(false);
        scroll.setVisibility(View.GONE);
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(8), dp(4), dp(8), dp(12));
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
        if (tabHistoryReady && !navigatingBack && index != selectedTab) {
            tabHistory.push(selectedTab);
            if (tabHistory.size() > 32) {
                tabHistory.removeLast();
            }
        }
        selectedTab = index;
        getPreferences(MODE_PRIVATE).edit().putInt("selected_tab", index).apply();
        for (int i = 0; i < tabPages.size(); i++) {
            tabPages.get(i).setVisibility(i == index ? View.VISIBLE : View.GONE);
            LinearLayout tab = tabButtons.get(i);
            boolean selected = i == index;
            tab.setBackground(selected
                    ? horizontalGradient(ACCENT, BLUE, dp(14))
                    : rounded(Color.TRANSPARENT, dp(14), Color.TRANSPARENT));
            int iconColor = selected ? Color.rgb(7, 37, 45) : MUTED;
            tabIcons.get(i).setTint(iconColor);
            tabLabels.get(i).setTextColor(selected ? Color.rgb(7, 37, 45) : MUTED);
            tab.setSelected(selected);
        }
        if (index == 4 && !currentPcSessionPin().isEmpty()) {
            if (pcAppsList != null && pcAppsData == null && !pcAppsLoading) {
                refreshPcApps();
            }
            if (pcWindowsList != null && pcWindowsList.getChildCount() == 0
                    && !pcWindowsLoading) {
                refreshPcWindows();
            }
        }
    }

    private void selectPcAppsMode(boolean showInstalledApps) {
        if (pcWindowsSection == null || pcInstalledAppsSection == null) {
            return;
        }
        pcWindowsSection.setVisibility(showInstalledApps ? View.GONE : View.VISIBLE);
        pcInstalledAppsSection.setVisibility(showInstalledApps ? View.VISIBLE : View.GONE);
        pcWindowsTabButton.setTextColor(showInstalledApps ? MUTED : Color.rgb(8, 36, 44));
        pcWindowsTabButton.setBackground(showInstalledApps
                ? rounded(Color.TRANSPARENT, dp(12), Color.TRANSPARENT)
                : horizontalGradient(ACCENT, BLUE, dp(12)));
        pcInstalledAppsTabButton.setTextColor(showInstalledApps
                ? Color.rgb(8, 36, 44) : MUTED);
        pcInstalledAppsTabButton.setBackground(showInstalledApps
                ? horizontalGradient(ACCENT, BLUE, dp(12))
                : rounded(Color.TRANSPARENT, dp(12), Color.TRANSPARENT));
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (intent != null && intent.hasExtra("open_tab")) {
            selectTab(intent.getIntExtra("open_tab", 0));
        }
        handlePairingIntent(intent);
    }

    @Override
    public void onBackPressed() {
        while (!tabHistory.isEmpty()) {
            int previousTab = tabHistory.pop();
            if (previousTab != selectedTab && previousTab >= 0
                    && previousTab < tabPages.size()) {
                navigatingBack = true;
                selectTab(previousTab);
                navigatingBack = false;
                return;
            }
        }
        if (selectedTab != 0) {
            navigatingBack = true;
            selectTab(0);
            navigatingBack = false;
        }
    }

    private LinearLayout addCard(LinearLayout parent, String title, String description) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(13), dp(12), dp(13), dp(12));
        card.setBackground(verticalGradient(
                Color.argb(232, 20, 45, 56),
                Color.argb(232, 17, 34, 49),
                dp(18),
                Color.argb(150, 48, 83, 98)
        ));
        LinearLayout.LayoutParams cardParams = matchWrap();
        cardParams.bottomMargin = dp(9);
        parent.addView(card, cardParams);

        if (!title.isEmpty()) {
            TextView heading = text(title, 10, ACCENT, true);
            heading.setLetterSpacing(0.12f);
            card.addView(heading, matchWrap());
        }
        if (!description.isEmpty()) {
            TextView supporting = text(description, 12, MUTED, false);
            supporting.setLineSpacing(dp(2), 1f);
            supporting.setPadding(0, dp(4), 0, dp(5));
            card.addView(supporting, matchWrap());
        }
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

    private EditText addCompactSearchField(
            LinearLayout parent, String hint, int inputType
    ) {
        EditText field = new EditText(this);
        field.setSingleLine(true);
        field.setHint(hint);
        field.setTextColor(TEXT);
        field.setHintTextColor(MUTED);
        field.setTextSize(14);
        field.setInputType(inputType);
        field.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_SEARCH);
        field.setPadding(dp(13), 0, dp(10), 0);
        field.setCompoundDrawablesWithIntrinsicBounds(
                android.R.drawable.ic_menu_search, 0, 0, 0
        );
        field.setCompoundDrawablePadding(dp(8));
        field.setCompoundDrawableTintList(
                android.content.res.ColorStateList.valueOf(MUTED)
        );
        field.setBackground(rounded(
                Color.rgb(9, 25, 33), dp(14), Color.rgb(34, 62, 74)
        ));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                0, dp(46), 1f
        );
        if (parent.getChildCount() > 0) {
            params.leftMargin = dp(4);
        }
        parent.addView(field, params);
        return field;
    }

    private Button makeIconButton(String glyph, String description) {
        Button button = makeButton(glyph, CARD, ACCENT);
        button.setTextSize(19);
        button.setTypeface(Typeface.DEFAULT, Typeface.NORMAL);
        button.setMinWidth(0);
        button.setMinHeight(dp(46));
        button.setPadding(0, 0, 0, 0);
        button.setBackground(rounded(
                Color.rgb(16, 43, 53), dp(14), Color.rgb(35, 67, 79)
        ));
        button.setContentDescription(description);
        return button;
    }

    private LinearLayout.LayoutParams iconButtonParams() {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                dp(42), dp(46)
        );
        params.leftMargin = dp(6);
        return params;
    }

    private LinearLayout.LayoutParams wrapEnd() {
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        );
        params.gravity = Gravity.END;
        return params;
    }

    private TextView makePcItemIcon(String glyph) {
        TextView icon = text(glyph, 18, ACCENT, true);
        icon.setGravity(Gravity.CENTER);
        icon.setBackground(rounded(
                Color.rgb(23, 58, 68), dp(10), Color.TRANSPARENT
        ));
        return icon;
    }

    private TextView makeOverflowButton(String description) {
        TextView button = text("⋮", 20, MUTED, true);
        button.setGravity(Gravity.CENTER);
        button.setBackground(rounded(
                Color.TRANSPARENT, dp(12), Color.TRANSPARENT
        ));
        button.setContentDescription(description);
        button.setClickable(true);
        button.setFocusable(true);
        return button;
    }

    private static final class NavigationIconView extends View {
        private final int icon;
        private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
        private int tint = MUTED;

        NavigationIconView(Context context, int icon) {
            super(context);
            this.icon = icon;
            paint.setStyle(Paint.Style.STROKE);
            paint.setStrokeWidth(1.8f * getResources().getDisplayMetrics().density);
            paint.setStrokeCap(Paint.Cap.ROUND);
            paint.setStrokeJoin(Paint.Join.ROUND);
        }

        void setTint(int color) {
            tint = color;
            invalidate();
        }

        @Override
        protected void onDraw(Canvas canvas) {
            super.onDraw(canvas);
            paint.setColor(tint);
            float scale = Math.min(getWidth(), getHeight()) / 24f;
            canvas.save();
            canvas.translate(
                    (getWidth() - 24f * scale) / 2f,
                    (getHeight() - 24f * scale) / 2f
            );
            canvas.scale(scale, scale);
            Path path = new Path();
            switch (icon) {
                case 0:
                    path.moveTo(3, 11);
                    path.lineTo(12, 3.5f);
                    path.lineTo(21, 11);
                    canvas.drawPath(path, paint);
                    canvas.drawRoundRect(new RectF(5, 10, 19, 21), 1.3f, 1.3f, paint);
                    canvas.drawRect(10, 15, 14, 21, paint);
                    break;
                case 1:
                    canvas.drawRoundRect(new RectF(3, 4, 21, 17), 1.5f, 1.5f, paint);
                    canvas.drawLine(12, 17, 12, 20, paint);
                    canvas.drawLine(8, 21, 16, 21, paint);
                    break;
                case 2:
                    canvas.drawRoundRect(new RectF(3, 7, 21, 19), 2, 2, paint);
                    path.moveTo(8, 7);
                    path.lineTo(10, 4.5f);
                    path.lineTo(15, 4.5f);
                    path.lineTo(17, 7);
                    canvas.drawPath(path, paint);
                    canvas.drawCircle(12, 13, 3.5f, paint);
                    break;
                case 3:
                    path.moveTo(3, 7);
                    path.lineTo(9, 7);
                    path.lineTo(11, 9);
                    path.lineTo(21, 9);
                    path.lineTo(21, 20);
                    path.lineTo(3, 20);
                    path.close();
                    canvas.drawPath(path, paint);
                    break;
                case 4:
                    canvas.drawRoundRect(new RectF(4, 4, 10, 10), 1, 1, paint);
                    canvas.drawRoundRect(new RectF(14, 4, 20, 10), 1, 1, paint);
                    canvas.drawRoundRect(new RectF(4, 14, 10, 20), 1, 1, paint);
                    canvas.drawRoundRect(new RectF(14, 14, 20, 20), 1, 1, paint);
                    break;
                case 5:
                    canvas.drawArc(new RectF(4, 4, 20, 20), 45, 270, false, paint);
                    canvas.drawLine(12, 2.5f, 12, 12, paint);
                    break;
                default:
                    break;
            }
            canvas.restore();
        }
    }

    private void addRecorderActionButton(LinearLayout row, String label, String action) {
        Button button = makeButton(label, CARD, TEXT);
        button.setTextSize(12);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        );
        if (row.getChildCount() > 0) {
            params.leftMargin = dp(8);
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
        if (!isValidPcAddress(hostInput.getText().toString().trim())) {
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
        if (!fingerprint.matches("[0-9a-f]{64}")
                && !fingerprint.matches("[a-z]{5}")) {
            setStatus("Enter the five-letter PC code or full SHA-256 fingerprint.", false);
            return;
        }
        getPreferences(MODE_PRIVATE).edit()
                .putString("pc_tls_fingerprint", fingerprint)
                .apply();
        pcRemoteSessionPin = pin;
        pcScreenActive = true;
        pcScreenRetryDelayMs = 1200;
        pcScreenHasFrame.set(false);
        pcScreenButton.setText("Stop");
        setPcScreenMessage("Connecting securely to the PC…", WARNING);
        uiHandler.removeCallbacks(pcScreenRefresh);
        uiHandler.post(pcScreenRefresh);
    }

    private void stopPcScreen() {
        pcScreenActive = false;
        uiHandler.removeCallbacks(pcScreenRefresh);
        clearPcScreenFrames();
        if (pcScreenButton != null) {
            pcScreenButton.setText("View screen");
        }
        if (pcFullscreenButton != null) {
            pcFullscreenButton.setEnabled(false);
        }
        if (pcScreenStatus != null) {
            setPcScreenMessage("Live PC screen stopped.", MUTED);
        }
    }

    private void clearPcScreenFrames() {
        pcScreenHasFrame.set(false);
        if (pcScreenImage != null) {
            pcScreenImage.setImageDrawable(null);
        }
        if (pcFullscreenImage != null && !pcFullscreenIsCamera) {
            pcFullscreenImage.setImageDrawable(null);
        }
    }

    private void togglePcCamera() {
        if (pcCameraActive) {
            stopPcCamera();
            return;
        }
        if (!isValidPcAddress(hostInput.getText().toString().trim())) {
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
        if (!fingerprint.matches("[0-9a-f]{64}")
                && !fingerprint.matches("[a-z]{5}")) {
            setStatus("Enter the five-letter PC code or full SHA-256 fingerprint.", false);
            return;
        }
        getPreferences(MODE_PRIVATE).edit()
                .putString("pc_tls_fingerprint", fingerprint)
                .apply();
        pcRemoteSessionPin = pin;
        pcCameraActive = true;
        pcCameraRetryDelayMs = 1200;
        pcCameraHasFrame.set(false);
        pcCameraButton.setText("Stop PC camera");
        pcCameraZoomButton.setEnabled(true);
        pcCameraFullscreenButton.setEnabled(false);
        setPcCameraMessage("Connecting securely to the PC camera…", WARNING);
        uiHandler.removeCallbacks(pcCameraRefresh);
        uiHandler.post(pcCameraRefresh);
    }

    private void stopPcCamera() {
        pcCameraActive = false;
        uiHandler.removeCallbacks(pcCameraRefresh);
        if (pcCameraImage != null) {
            pcCameraImage.setImageDrawable(null);
        }
        if (pcFullscreenImage != null && pcFullscreenIsCamera) {
            pcFullscreenImage.setImageDrawable(null);
        }
        if (pcCameraButton != null) {
            pcCameraButton.setText("Start PC camera");
        }
        if (pcCameraZoomButton != null) {
            pcCameraZoomButton.setEnabled(false);
        }
        if (pcCameraFullscreenButton != null) {
            pcCameraFullscreenButton.setEnabled(false);
        }
        if (pcCameraStatus != null) {
            setPcCameraMessage("PC camera view stopped.", MUTED);
        }
    }

    private void togglePcCameraZoom() {
        pcCameraZoomed = !pcCameraZoomed;
        pcCameraImage.setScaleType(pcCameraZoomed
                ? ImageView.ScaleType.CENTER_CROP : ImageView.ScaleType.FIT_CENTER);
        pcCameraZoomButton.setText(pcCameraZoomed ? "Fit to screen" : "Zoom in");
    }

    private void setPcCameraMessage(String message, int color) {
        if (pcCameraStatus != null) {
            pcCameraStatus.setText(message);
            pcCameraStatus.setTextColor(color);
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

    private void showPcLiveFullscreen(boolean camera) {
        ImageView sourceImage = camera ? pcCameraImage : pcScreenImage;
        if (sourceImage == null || sourceImage.getDrawable() == null) {
            if (camera) {
                setPcCameraMessage("Start the PC camera before opening full screen.", WARNING);
            } else {
                showPcScreenError("Start the live PC screen before opening full screen.");
            }
            return;
        }
        orientationBeforeFullscreen = getRequestedOrientation();
        pcFullscreenZoom = 1f;
        pcFullscreenPanX = 0f;
        pcFullscreenPanY = 0f;
        pcFullscreenIsCamera = camera;
        setRequestedOrientation(
                android.content.pm.ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
        );
        Dialog dialog = new Dialog(this);
        FrameLayout layout = new FrameLayout(this);
        layout.setBackgroundColor(BACKGROUND);

        LinearLayout chrome = new LinearLayout(this);
        chrome.setOrientation(LinearLayout.VERTICAL);
        chrome.setPadding(dp(6), dp(3), dp(6), dp(3));
        chrome.setBackground(verticalGradient(
                Color.argb(242, 16, 43, 53),
                Color.argb(244, 22, 21, 39),
                dp(14),
                Color.rgb(62, 85, 109)
        ));
        LinearLayout toolbar = new LinearLayout(this);
        toolbar.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = text(
                camera ? "LIVE PC CAMERA · VIEW ONLY" : "LIVE PC SCREEN · VIEW ONLY",
                12, ACCENT, true
        );
        toolbar.addView(title, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));
        Button close = makeButton("Done", CARD, TEXT);
        Button zoom = makeButton("Zoom in", CARD, TEXT);
        compactFullscreenButton(close);
        compactFullscreenButton(zoom);
        toolbar.addView(zoom, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        toolbar.addView(close, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        chrome.addView(toolbar, matchWrap());
        pcFullscreenStatus = text("Tap image to show controls · pinch to zoom", 11, MUTED, false);
        pcFullscreenStatus.setPadding(dp(2), 0, dp(2), dp(3));
        chrome.addView(pcFullscreenStatus, matchWrap());

        ImageView image = new ImageView(this);
        pcFullscreenImage = image;
        image.setImageDrawable(sourceImage.getDrawable());
        image.setContentDescription(
                camera
                        ? "View-only PC camera. Pinch to zoom and drag to pan."
                        : "View-only PC screen. Pinch to zoom and drag to pan; no PC input is sent."
        );
        image.setScaleType(ImageView.ScaleType.MATRIX);
        layout.addView(image, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT
        ));
        Handler fullscreenHandler = new Handler(Looper.getMainLooper());
        Runnable hideChrome = () -> chrome.animate()
                .alpha(0f)
                .setDuration(180)
                .withEndAction(() -> chrome.setVisibility(View.GONE))
                .start();
        Runnable scheduleChromeHide = () -> {
            fullscreenHandler.removeCallbacks(hideChrome);
            fullscreenHandler.postDelayed(hideChrome, 3500);
        };
        updateFullscreenZoomLabel(zoom);
        zoom.setOnClickListener(view -> {
            pcFullscreenZoom = pcFullscreenZoom >= 3f ? 1f
                    : pcFullscreenZoom >= 2f ? 3f
                    : pcFullscreenZoom > 1f ? 2f : 1.5f;
            if (pcFullscreenZoom == 1f) {
                pcFullscreenPanX = 0f;
                pcFullscreenPanY = 0f;
            }
            zoom.setText(pcFullscreenZoom >= 3f ? "Fit"
                    : "Zoom " + (pcFullscreenZoom == 1.5f
                            ? "2×" : pcFullscreenZoom == 2f ? "3×" : "1.5×"));
            applyPcFullscreenZoom(image);
            scheduleChromeHide.run();
        });
        ScaleGestureDetector scaleDetector = new ScaleGestureDetector(
                this, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
                    @Override
                    public boolean onScale(ScaleGestureDetector detector) {
                        pcFullscreenZoom = Math.max(1f, Math.min(
                                4f, pcFullscreenZoom * detector.getScaleFactor()
                        ));
                        if (pcFullscreenZoom <= 1f) {
                            pcFullscreenPanX = 0f;
                            pcFullscreenPanY = 0f;
                        }
                        updateFullscreenZoomLabel(zoom);
                        applyPcFullscreenZoom(image);
                        return true;
                    }
                }
        );
        int touchSlop = ViewConfiguration.get(this).getScaledTouchSlop();
        float[] lastTouch = new float[2];
        float[] touchOrigin = new float[2];
        boolean[] touchMoved = {false};
        boolean[] gestureScaled = {false};
        image.setOnTouchListener((view, event) -> {
            if (event.getActionMasked() == MotionEvent.ACTION_DOWN) {
                lastTouch[0] = event.getX();
                lastTouch[1] = event.getY();
                touchOrigin[0] = event.getX();
                touchOrigin[1] = event.getY();
                touchMoved[0] = false;
                gestureScaled[0] = false;
            }
            scaleDetector.onTouchEvent(event);
            if (event.getPointerCount() > 1) {
                gestureScaled[0] = true;
            }
            if (event.getActionMasked() == MotionEvent.ACTION_MOVE
                    && event.getPointerCount() == 1
                    && pcFullscreenZoom > 1f) {
                float deltaX = event.getX() - lastTouch[0];
                float deltaY = event.getY() - lastTouch[1];
                if (Math.abs(event.getX() - touchOrigin[0]) > touchSlop
                        || Math.abs(event.getY() - touchOrigin[1]) > touchSlop) {
                    touchMoved[0] = true;
                }
                if (touchMoved[0]) {
                    pcFullscreenPanX += deltaX;
                    pcFullscreenPanY += deltaY;
                    applyPcFullscreenZoom(image);
                }
                lastTouch[0] = event.getX();
                lastTouch[1] = event.getY();
            } else if (event.getActionMasked() == MotionEvent.ACTION_UP) {
                if (!touchMoved[0] && !gestureScaled[0]) {
                    if (chrome.getVisibility() == View.VISIBLE) {
                        fullscreenHandler.removeCallbacks(hideChrome);
                        chrome.setVisibility(View.GONE);
                    } else {
                        chrome.setAlpha(0f);
                        chrome.setVisibility(View.VISIBLE);
                        chrome.animate().alpha(1f).setDuration(180).start();
                        scheduleChromeHide.run();
                    }
                } else {
                    scheduleChromeHide.run();
                }
            }
            return true;
        });
        FrameLayout.LayoutParams chromeParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP
        );
        layout.addView(chrome, chromeParams);
        addBrandWatermark(layout);
        close.setOnClickListener(view -> {
            fullscreenHandler.removeCallbacks(hideChrome);
            dialog.dismiss();
        });
        dialog.setContentView(layout);
        dialog.setOnDismissListener(view -> {
            fullscreenHandler.removeCallbacks(hideChrome);
            chrome.animate().cancel();
            pcFullscreenImage = null;
            pcFullscreenStatus = null;
            pcFullscreenIsCamera = false;
            setRequestedOrientation(orientationBeforeFullscreen);
        });
        dialog.show();
        image.post(() -> applyPcFullscreenZoom(image));
        scheduleChromeHide.run();
        Window window = dialog.getWindow();
        if (window != null) {
            window.setBackgroundDrawableResource(android.R.color.transparent);
            window.setLayout(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.MATCH_PARENT
            );
            window.addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN);
            View decor = window.getDecorView();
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
        float maxPanX = Math.max(0f, (sourceWidth * scale - image.getWidth()) / 2f);
        float maxPanY = Math.max(0f, (sourceHeight * scale - image.getHeight()) / 2f);
        pcFullscreenPanX = Math.max(-maxPanX, Math.min(maxPanX, pcFullscreenPanX));
        pcFullscreenPanY = Math.max(-maxPanY, Math.min(maxPanY, pcFullscreenPanY));
        float left = (image.getWidth() - sourceWidth * scale) / 2f + pcFullscreenPanX;
        float top = (image.getHeight() - sourceHeight * scale) / 2f + pcFullscreenPanY;
        android.graphics.Matrix matrix = new android.graphics.Matrix();
        matrix.setValues(new float[]{
                scale, 0f, left,
                0f, scale, top,
                0f, 0f, 1f
        });
        image.setImageMatrix(matrix);
    }

    private void updateFullscreenZoomLabel(Button button) {
        if (pcFullscreenZoom >= 3f) {
            button.setText("Fit");
        } else if (pcFullscreenZoom >= 2f) {
            button.setText("Zoom 3×");
        } else if (pcFullscreenZoom > 1f) {
            button.setText("Zoom 2×");
        } else {
            button.setText("Zoom 1.5×");
        }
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
            params.leftMargin = dp(8);
        }
        row.addView(button, params);
        button.setOnClickListener(view -> {
            if (currentPcSessionPin().isEmpty()) {
                if (pcPowerStatus != null) {
                    showPcPowerStatus(
                            "Start the live PC screen and enter its session PIN first.",
                            WARNING
                    );
                }
                return;
            }
            if (confirm) {
                new android.app.AlertDialog.Builder(this)
                        .setTitle(label + "?")
                        .setMessage(switch (action) {
                            case "lock" -> "Lock the PC. Sign in at its lock screen to unlock.";
                            case "suspend" -> "Put the PC to sleep.";
                            case "hibernate" ->
                                    "Hibernate the PC. Wake support depends on its firmware.";
                            case "poweroff" ->
                                    "Shut down the PC now. Unsaved work may be lost.";
                            default -> "Restart the PC.";
                        })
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
            showPcPowerStatus("Connect the secure PC session first.", WARNING);
            return;
        }
        new android.app.AlertDialog.Builder(this)
                .setTitle("Unlock the PC once?")
                .setMessage(
                        "The password is sent only over the pinned encrypted connection. "
                                + "AL-LINK does not save it. Availability depends on the PC "
                                + "receiver and desktop's lock-screen support."
                )
                .setNegativeButton("Cancel", (dialog, which) ->
                        pcUnlockPasswordInput.getText().clear())
                .setPositiveButton("Send once", (dialog, which) -> submitPcUnlock())
                .setOnCancelListener(dialog -> pcUnlockPasswordInput.getText().clear())
                .show();
    }

    private void beginPcPasswordChange() {
        if (currentPcSessionPin().isEmpty()) {
            showPcPowerStatus("Connect the secure PC session first.", WARNING);
            return;
        }
        new android.app.AlertDialog.Builder(this)
                .setTitle("Change PC account password")
                .setMessage("AL-LINK will ask for your current password, then your new "
                        + "password, and then ask you to confirm it, like passwd.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Continue", (dialog, which) -> {
                    char[][] passwords = new char[3][];
                    requestPcPasswordInput(
                            "Current PC password", "Enter your current account password.",
                            value -> {
                                passwords[0] = value;
                                requestPcPasswordInput(
                                        "New PC password", "Enter your new account password.",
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
        LinearLayout inputRow = new LinearLayout(this);
        inputRow.setOrientation(LinearLayout.HORIZONTAL);
        inputRow.addView(input, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        ));
        inputRow.addView(createPasswordVisibilityButton(input), new LinearLayout.LayoutParams(
                dp(48), ViewGroup.LayoutParams.MATCH_PARENT
        ));
        android.app.AlertDialog dialog = new android.app.AlertDialog.Builder(this)
                .setTitle(title)
                .setMessage(prompt)
                .setView(inputRow)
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
            showPcPowerStatus("The new password entries do not match.", WARNING);
            return;
        }
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        String pin = currentPcSessionPin();
        pcChangePasswordButton.setEnabled(false);
        setPcPowerProgress("Changing password with Linux…");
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
                    showPcPowerStatus(
                            error == null ? message : PcRemoteClient.userMessage(error),
                            error == null ? ACCENT : WARNING
                    );
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            clearPasswordInputs(passwords);
            pcChangePasswordButton.setEnabled(true);
            showPcPowerStatus(
                    "PC control is unavailable because the app is closing.", WARNING
            );
        }
    }

    private void submitPcUnlock() {
        char[] password = pcUnlockPasswordInput.getText().toString().toCharArray();
        pcUnlockPasswordInput.getText().clear();
        if (password.length == 0) {
            showPcPowerStatus("Enter the PC password first.", WARNING);
            return;
        }
        String pin = currentPcSessionPin();
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        pcUnlockButton.setEnabled(false);
        setPcPowerProgress("Sending once to the locked PC screen…");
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
                    showPcPowerStatus(
                            error == null ? message : PcRemoteClient.userMessage(error),
                            error == null ? ACCENT : WARNING
                    );
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            java.util.Arrays.fill(password, '\0');
            pcUnlockButton.setEnabled(true);
            showPcPowerStatus(
                    "PC control is unavailable because the app is closing.", WARNING
            );
        }
    }

    private void submitPcLogin() {
        String username = pcLoginUsernameInput.getText().toString().trim();
        char[] password = pcLoginPasswordInput.getText().toString().toCharArray();
        pcLoginPasswordInput.getText().clear();
        if (!username.matches("[A-Za-z0-9_.-]{1,32}")) {
            java.util.Arrays.fill(password, '\0');
            showPcLoginStatus("Enter a valid Linux username.", WARNING);
            return;
        }
        if (password.length == 0) {
            showPcLoginStatus("Enter the Linux password.", WARNING);
            return;
        }
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            java.util.Arrays.fill(password, '\0');
            showPcLoginStatus(
                    "Connect to the PC once to save its remote PIN first.", WARNING
            );
            return;
        }
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        pcLoginButton.setEnabled(false);
        setPcLoginProgress("Sending credentials securely to the LightDM login screen…");
        try {
            pcRemoteExecutor.execute(() -> {
                String result = null;
                Exception failure = null;
                try {
                    result = PcRemoteClient.loginAtLightdm(
                            host, fingerprint, pin, username, password
                    );
                } catch (Exception error) {
                    failure = error;
                    java.util.Arrays.fill(password, '\0');
                }
                String message = result;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcLoginStatus == null) {
                        return;
                    }
                    pcLoginButton.setEnabled(true);
                    showPcLoginStatus(
                            error == null ? message : PcRemoteClient.loginUserMessage(error),
                            error == null ? ACCENT : WARNING
                    );
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            java.util.Arrays.fill(password, '\0');
            pcLoginButton.setEnabled(true);
            showPcLoginStatus(
                    "PC login is unavailable because the app is closing.", WARNING
            );
        }
    }

    private void sendPcAction(String action) {
        String pin = currentPcSessionPin();
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        JSONObject request = new JSONObject();
        try {
            request.put("action", action);
            setPcPowerProgress(switch (action) {
                case "wake" -> "Sending wake request…";
                case "lock" -> "Locking the PC…";
                case "suspend" -> "Putting the PC to sleep…";
                case "hibernate" -> "Hibernating the PC…";
                case "poweroff" -> "Shutting down the PC…";
                case "restart" -> "Restarting the PC…";
                default -> "Sending PC action…";
            });
            pcRemoteExecutor.execute(() -> {
                String result = null;
                Exception failure = null;
                Exception wakeInfoFailure = null;
                try {
                    if ("suspend".equals(action) || "hibernate".equals(action)) {
                        cachePcWakeInfo(host, fingerprint, pin);
                    } else if ("poweroff".equals(action)) {
                        try {
                            cachePcWakeInfo(host, fingerprint, pin);
                        } catch (Exception error) {
                            wakeInfoFailure = error;
                        }
                    }
                    result = PcRemoteClient.sendAction(host, fingerprint, pin, request);
                    if ("poweroff".equals(action) && wakeInfoFailure != null) {
                        result += " Wake details could not be saved: "
                                + PcRemoteClient.userMessage(wakeInfoFailure);
                    }
                } catch (Exception error) {
                    if ("wake".equals(action) && PcRemoteClient.isRetryable(error)) {
                        try {
                            sendCachedPcWakePacket(host, fingerprint);
                            result = "Wake-on-LAN packet sent. The phone must be on the "
                                    + "same Wi-Fi network; allow a few seconds for the PC "
                                    + "to wake.";
                        } catch (Exception wakeError) {
                            failure = wakeError;
                        }
                    } else {
                        failure = error;
                    }
                }
                String message = result;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcPowerStatus == null) {
                        return;
                    }
                    if (error == null) {
                        showPcPowerStatus(message, ACCENT);
                    } else {
                        showPcPowerStatus(PcRemoteClient.userMessage(error), WARNING);
                        setStatus(PcRemoteClient.userMessage(error), false);
                    }
                });
            });
        } catch (org.json.JSONException error) {
            showPcPowerStatus("Could not prepare that PC action.", WARNING);
        } catch (java.util.concurrent.RejectedExecutionException error) {
            showPcPowerStatus(
                    "PC control is unavailable because the app is closing.", WARNING
            );
        }
    }

    private void cachePcWakeInfo(String host, String fingerprint, String pin)
            throws Exception {
        JSONObject wakeInfo = PcRemoteClient.getWakeInfo(host, fingerprint, pin);
        String mac = wakeInfo.optString("mac", "");
        String broadcast = wakeInfo.optString("broadcast", "");
        if (mac.isEmpty() || broadcast.isEmpty()) {
            throw new java.io.IOException(
                    "The PC did not provide Wi-Fi wake information. Keep the PC awake "
                            + "and check its Wi-Fi connection."
            );
        }
        getPreferences(MODE_PRIVATE).edit()
                .putString("wake_pc_host", host)
                .putString("wake_pc_fingerprint",
                        PcRemoteClient.normalizeFingerprint(fingerprint))
                .putString("wake_pc_mac", mac)
                .putString("wake_pc_broadcast", broadcast)
                .apply();
    }

    private void sendCachedPcWakePacket(String host, String fingerprint) throws Exception {
        SharedPreferences saved = getPreferences(MODE_PRIVATE);
        String savedHost = saved.getString("wake_pc_host", "");
        String savedFingerprint = saved.getString("wake_pc_fingerprint", "");
        if (!host.equals(savedHost)
                || !PcRemoteClient.normalizeFingerprint(fingerprint).equals(savedFingerprint)) {
            throw new java.io.IOException(
                    "No saved wake information for this PC. Connect while it is awake, "
                            + "then use Sleep or Hibernate from AL-LINK first."
            );
        }
        PcRemoteClient.sendWakePacket(
                saved.getString("wake_pc_mac", ""),
                saved.getString("wake_pc_broadcast", "")
        );
    }

    private void showPcScreenError(String message) {
        setPcScreenMessage(message, WARNING);
        setStatus(message, false);
    }

    private void setPcAppsStatus(String message, int color) {
        pcAppsStatus.setText(message);
        pcAppsStatus.setTextColor(color);
        boolean warning = color == WARNING && !message.isEmpty();
        pcAppsStatus.setBackground(warning
                ? rounded(Color.rgb(59, 43, 26), dp(12), Color.TRANSPARENT)
                : rounded(Color.TRANSPARENT, dp(12), Color.TRANSPARENT));
        pcAppsStatus.setPadding(
                dp(warning ? 10 : 0), dp(warning ? 9 : 5),
                dp(warning ? 10 : 0), dp(warning ? 9 : 5)
        );
    }

    private void refreshPcApps() {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcAppsLoading = false;
            pcAppsRefreshButton.setEnabled(true);
            setPcAppsStatus("Open the live PC screen once to authorize apps.", WARNING);
            return;
        }
        int requestId = ++pcAppsRequestId;
        String query = pcAppsSearchInput.getText().toString().trim();
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        pcAppsRefreshButton.setEnabled(false);
        pcAppsLoading = true;
        setPcAppsStatus("Loading…", MUTED);
        try {
            pcRemoteExecutor.execute(() -> {
                org.json.JSONArray apps = null;
                int total = 0;
                boolean truncated = false;
                Exception failure = null;
                try {
                    org.json.JSONObject response = PcRemoteClient.getApps(
                            host, fingerprint, pin, query
                    );
                    apps = response
                            .getJSONArray("apps");
                    total = response.optInt("total", apps.length());
                    truncated = response.optBoolean(
                            "truncated", total > apps.length()
                    );
                } catch (Exception error) {
                    failure = error;
                }
                org.json.JSONArray result = apps;
                int resultTotal = total;
                boolean resultTruncated = truncated;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcAppsList == null) {
                        return;
                    }
                    if (requestId != pcAppsRequestId) {
                        return;
                    }
                    pcAppsLoading = false;
                    pcAppsRefreshButton.setEnabled(true);
                    if (error != null) {
                        setPcAppsStatus(PcRemoteClient.userMessage(error), WARNING);
                        return;
                    }
                    pcAppsData = result;
                    pcAppsTotal = resultTotal;
                    pcAppsTruncated = resultTruncated;
                    renderPcApps();
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            pcAppsLoading = false;
            pcAppsRefreshButton.setEnabled(true);
            setPcAppsStatus("App controls are unavailable.", WARNING);
        }
    }

    private void renderPcApps() {
        if (pcAppsList == null || pcAppsData == null) {
            return;
        }
        pcAppsList.removeAllViews();
        if (pcAppsHiddenToggle != null) {
            pcAppsHiddenToggle.setText(showHiddenPcApps
                    ? "Hide hidden apps" : "Show hidden apps");
        }
        java.util.Set<String> hiddenApps = new java.util.HashSet<>(
                getPreferences(MODE_PRIVATE).getStringSet(
                        "hidden_pc_app_ids", java.util.Collections.emptySet()
                )
        );
        String filter = pcAppsSearchInput == null ? ""
                : pcAppsSearchInput.getText().toString().trim()
                        .toLowerCase(java.util.Locale.ROOT);
        int visibleCount = 0;
        for (int i = 0; i < pcAppsData.length(); i++) {
            org.json.JSONObject app = pcAppsData.optJSONObject(i);
            if (app == null) {
                continue;
            }
            String name = app.optString("name", "App");
            String appId = app.optString("id", "");
            boolean hidden = hiddenApps.contains(appId);
            if (hidden != showHiddenPcApps) {
                continue;
            }
            if (!filter.isEmpty()
                    && !name.toLowerCase(java.util.Locale.ROOT).contains(filter)
                    && !appId.toLowerCase(java.util.Locale.ROOT).contains(filter)) {
                continue;
            }
            addPcAppRow(name, appId, hidden);
            visibleCount++;
        }
        int total = pcAppsTotal;
        int hiddenCount = hiddenApps.size();
        if (total == 0 && filter.isEmpty()) {
            pcAppsStatus.setText("No desktop apps found.");
        } else if (visibleCount == 0) {
            pcAppsStatus.setText(filter.isEmpty()
                    ? showHiddenPcApps ? "No hidden PC apps." : "All PC apps are hidden."
                    : "No apps match this search.");
        } else {
            String count = visibleCount + " shown · " + total
                    + (filter.isEmpty() ? " installed" : " matches");
            if (pcAppsTruncated) {
                count += " · more available; refine search";
            }
            pcAppsStatus.setText(count
                    + (hiddenCount == 0 ? "" : " · " + hiddenCount + " hidden"));
        }
        setPcAppsStatus(pcAppsStatus.getText().toString(), ACCENT);
    }

    private void setPcAppHidden(String appId, boolean hidden) {
        java.util.Set<String> hiddenApps = new java.util.HashSet<>(
                getPreferences(MODE_PRIVATE).getStringSet(
                        "hidden_pc_app_ids", java.util.Collections.emptySet()
                )
        );
        if (hidden) {
            hiddenApps.add(appId);
        } else {
            hiddenApps.remove(appId);
        }
        if (!getPreferences(MODE_PRIVATE).edit()
                .putStringSet("hidden_pc_app_ids", hiddenApps).commit()) {
            setPcAppsStatus("Could not save this app's visibility setting.", WARNING);
            return;
        }
        renderPcApps();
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
            params.leftMargin = dp(8);
        }
        row.addView(button, params);
        button.setOnClickListener(view -> runPcDiagnostic(action, button));
    }

    private void addPcMediaControl(
            LinearLayout row, String label, String action
    ) {
        Button button = makeButton(label, CARD, TEXT);
        button.setTextSize(12);
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        );
        if (row.getChildCount() > 0) {
            params.leftMargin = dp(8);
        }
        row.addView(button, params);
        button.setContentDescription(label + ", hold to repeat");
        button.setOnClickListener(view -> adjustPcMedia(action, button));
        installPcMediaRepeat(button, action);
    }

    private void installPcMediaRepeat(Button button, String action) {
        final boolean[] holding = {false};
        final boolean[] repeated = {false};
        final Runnable[] repeatTask = new Runnable[1];
        repeatTask[0] = () -> {
            if (!holding[0] || !pcMediaHeldButtons.contains(button)
                    || currentPcSessionPin().isEmpty()) {
                return;
            }
            repeated[0] = true;
            adjustPcMedia(action, button);
            uiHandler.postDelayed(repeatTask[0], 350);
        };
        pcMediaRepeatCallbacks.put(button, repeatTask[0]);
        button.setOnTouchListener((view, event) -> {
            switch (event.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    holding[0] = true;
                    repeated[0] = false;
                    button.setPressed(true);
                    pcMediaHeldButtons.add(button);
                    uiHandler.postDelayed(repeatTask[0], 450);
                    return true;
                case MotionEvent.ACTION_UP:
                    holding[0] = false;
                    pcMediaHeldButtons.remove(button);
                    uiHandler.removeCallbacks(repeatTask[0]);
                    button.setPressed(false);
                    if (!repeated[0]) {
                        adjustPcMedia(action, button);
                    }
                    return true;
                case MotionEvent.ACTION_CANCEL:
                    holding[0] = false;
                    pcMediaHeldButtons.remove(button);
                    uiHandler.removeCallbacks(repeatTask[0]);
                    button.setPressed(false);
                    return true;
                default:
                    return true;
            }
        });
    }

    private void stopPcMediaRepeat(Button button) {
        pcMediaHeldButtons.remove(button);
        Runnable repeat = pcMediaRepeatCallbacks.get(button);
        if (repeat != null) {
            uiHandler.removeCallbacks(repeat);
        }
    }

    private String formatPcMediaResult(String action, String result) {
        if (!action.startsWith("volume_") || result == null
                || !result.startsWith("PC output volume set to ")) {
            return result;
        }
        java.util.regex.Matcher levels = java.util.regex.Pattern.compile(
                "^PC output volume set to ((?:\\d+%\\s*,\\s*)+\\d+%)\\.?$"
        ).matcher(result.trim());
        if (!levels.matches()) {
            return result;
        }
        java.util.regex.Matcher values = java.util.regex.Pattern.compile("(\\d+)%")
                .matcher(levels.group(1));
        int total = 0;
        int count = 0;
        while (values.find()) {
            total += Integer.parseInt(values.group(1));
            count++;
        }
        if (count < 2) {
            return result;
        }
        int average = Math.round((float) total / count);
        return "PC output volume set to " + average + "%.";
    }

    private void adjustPcMedia(String action, Button button) {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcMediaStatus.setText("Connect first.");
            pcMediaStatus.setTextColor(WARNING);
            return;
        }
        if (!pcMediaRequests.add(button)) {
            return;
        }
        pcMediaStatus.setText("Adjusting…");
        pcMediaStatus.setTextColor(MUTED);
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        try {
            pcRemoteExecutor.execute(() -> {
                String result = null;
                Exception failure = null;
                try {
                    result = PcRemoteClient.sendAction(
                            host, fingerprint, pin,
                            new JSONObject().put("action", action)
                    );
                } catch (Exception error) {
                    failure = error;
                }
                String output = result;
                Exception error = failure;
                runOnUiThread(() -> {
                    pcMediaRequests.remove(button);
                    if (isFinishing() || isDestroyed() || pcMediaStatus == null) {
                        return;
                    }
                    pcMediaStatus.setText(error == null
                            ? formatPcMediaResult(action, output)
                            : PcRemoteClient.userMessage(error));
                    pcMediaStatus.setTextColor(error == null ? ACCENT : WARNING);
                    if (error == null && output != null
                            && (output.contains("already at its maximum")
                                    || output.contains("already at its minimum"))) {
                        stopPcMediaRepeat(button);
                    }
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            pcMediaRequests.remove(button);
            pcMediaStatus.setText("Unavailable.");
            pcMediaStatus.setTextColor(WARNING);
        }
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

    private void navigatePcFilesUp() {
        if (pcFilesCurrentPath.isEmpty() && pcFilesSearchQuery.isEmpty()) {
            return;
        }
        uiHandler.removeCallbacks(pcFilesSearchDebounce);
        if (!pcFilesCurrentPath.isEmpty()) {
            int separator = pcFilesCurrentPath.lastIndexOf('/');
            pcFilesCurrentPath = separator < 0
                    ? "" : pcFilesCurrentPath.substring(0, separator);
        }
        pcFilesSearchQuery = "";
        pcFilesSearchInput.setText("");
        pcFilesLoadedCount = 0;
        loadPcFiles(false);
    }

    private void searchPcFiles() {
        String query = pcFilesSearchInput.getText().toString().trim();
        if (query.equals(pcFilesSearchQuery)) {
            if (!pcFilesLoading) {
                loadPcFiles(false);
            }
            return;
        }
        pcFilesSearchQuery = query;
        pcFilesLoadedCount = 0;
        if (!query.isEmpty()) {
            pcFilesCurrentPath = "";
        }
        loadPcFiles(false);
    }

    private void loadPcFiles(boolean append) {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcFilesStatus.setText("Connect the secure PC session first.");
            pcFilesStatus.setTextColor(WARNING);
            return;
        }
        if (append && pcFilesLoading) {
            return;
        }
        int requestId = ++pcFilesRequestId;
        pcFilesLoading = true;
        pcFilesRefreshButton.setEnabled(false);
        pcFilesUpButton.setEnabled(false);
        if (!append) {
            pcFilesList.removeAllViews();
            pcFilesLoadedCount = 0;
        }
        boolean searching = !pcFilesSearchQuery.isEmpty();
        String searchQuery = pcFilesSearchQuery;
        pcFilesStatus.setText(searching
                ? append ? "Loading more search results…" : "Searching PC home…"
                : append ? "Loading more PC files…" : "Loading PC files…");
        pcFilesStatus.setTextColor(MUTED);
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        String path = pcFilesCurrentPath;
        int offset = append ? pcFilesLoadedCount : 0;
        try {
            pcRemoteExecutor.execute(() -> {
                org.json.JSONObject response = null;
                Exception failure = null;
                try {
                    response = searching
                            ? PcRemoteClient.searchPcFiles(
                                    host, fingerprint, pin, searchQuery, offset
                            )
                            : PcRemoteClient.getPcFiles(
                                    host, fingerprint, pin, path, offset
                            );
                } catch (Exception error) {
                    failure = error;
                }
                org.json.JSONObject result = response;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcFilesStatus == null) {
                        return;
                    }
                    if (requestId != pcFilesRequestId) {
                        return;
                    }
                    pcFilesLoading = false;
                    pcFilesRefreshButton.setEnabled(true);
                    pcFilesUpButton.setEnabled(!pcFilesCurrentPath.isEmpty());
                    if (error != null) {
                        pcFilesStatus.setText(PcRemoteClient.userMessage(error));
                        pcFilesStatus.setTextColor(WARNING);
                        return;
                    }
                    try {
                        org.json.JSONArray entries = result.getJSONArray("entries");
                        if (!append) {
                            pcFilesList.removeAllViews();
                            pcFilesLoadedCount = 0;
                        } else if (pcFilesList.getChildCount() > 0) {
                            pcFilesList.removeViewAt(pcFilesList.getChildCount() - 1);
                        }
                        for (int index = 0; index < entries.length(); index++) {
                            addPcFileEntry(entries.getJSONObject(index));
                        }
                        pcFilesLoadedCount = result.getInt("offset") + entries.length();
                        pcFilesHasMore = result.optBoolean("has_more");
                        if (searching) {
                            pcFilesPath.setText("Search · " + searchQuery);
                            pcFilesCount.setText(String.format(
                                    Locale.getDefault(), "%d items", pcFilesLoadedCount
                            ));
                            if (result.optBoolean("truncated")) {
                                pcFilesStatus.setText("Search limited; narrow your search for more.");
                                pcFilesStatus.setTextColor(WARNING);
                            } else {
                                pcFilesStatus.setText("");
                            }
                        } else {
                            String location = path.isEmpty()
                                    ? "PC home" : "PC home / " + path;
                            pcFilesPath.setText(location);
                            pcFilesCount.setText(String.format(
                                    Locale.getDefault(), "%d items", pcFilesLoadedCount
                            ));
                            pcFilesStatus.setText("");
                        }
                        if (pcFilesHasMore) {
                            Button loadMore = makeButton("Load more", CARD, TEXT);
                            pcFilesList.addView(loadMore, matchWrap());
                            loadMore.setOnClickListener(view -> loadPcFiles(true));
                        }
                    } catch (org.json.JSONException parseError) {
                        pcFilesStatus.setText("The PC returned an invalid file list.");
                        pcFilesStatus.setTextColor(WARNING);
                    }
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            if (requestId == pcFilesRequestId) {
                pcFilesLoading = false;
                pcFilesRefreshButton.setEnabled(true);
                pcFilesUpButton.setEnabled(!pcFilesCurrentPath.isEmpty());
                pcFilesStatus.setText("PC file access is unavailable.");
                pcFilesStatus.setTextColor(WARNING);
            }
        }
    }

    private void addPcFileEntry(org.json.JSONObject entry)
            throws org.json.JSONException {
        String name = entry.getString("name");
        String path = entry.getString("path");
        boolean directory = entry.getBoolean("directory");
        long size = entry.optLong("size");
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(dp(10), dp(7), dp(6), dp(7));
        row.setBackground(rounded(
                Color.rgb(15, 38, 48), dp(15), Color.rgb(31, 62, 74)
        ));
        TextView icon = makePcItemIcon(directory ? "▱" : "▯");
        row.addView(icon, new LinearLayout.LayoutParams(dp(36), dp(36)));
        TextView label = text(name, 13, TEXT, false);
        label.setSingleLine(true);
        label.setEllipsize(android.text.TextUtils.TruncateAt.MIDDLE);
        String details = directory ? "Folder" : formatPcFileSize(size);
        if (!pcFilesSearchQuery.isEmpty()) {
            String location = entry.optString("location", "");
            details += location.isEmpty() ? " · PC home" : " · PC home / " + location;
        }
        TextView metadata = text(details, 11, MUTED, false);
        LinearLayout labels = new LinearLayout(this);
        labels.setOrientation(LinearLayout.VERTICAL);
        labels.addView(label, matchWrap());
        labels.addView(metadata, matchWrap());
        LinearLayout.LayoutParams labelsParams = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        );
        labelsParams.leftMargin = dp(10);
        row.addView(labels, labelsParams);
        TextView menuButton = makeOverflowButton("File actions");
        row.addView(menuButton, new LinearLayout.LayoutParams(dp(38), dp(42)));
        LinearLayout.LayoutParams rowParams = matchWrap();
        rowParams.bottomMargin = dp(7);
        pcFilesList.addView(row, rowParams);
        row.setOnClickListener(view -> {
            if (directory) {
                pcFilesCurrentPath = path;
                pcFilesSearchQuery = "";
                pcFilesSearchInput.setText("");
                pcFilesLoadedCount = 0;
                pcFilesList.removeAllViews();
                loadPcFiles(false);
            } else {
                downloadPcFile(path, name);
            }
        });
        menuButton.setOnClickListener(view ->
                showPcFileActions(menuButton, path, name, directory));
    }

    private void promptCreatePcFolder() {
        if (!pcFilesSearchQuery.isEmpty()) {
            pcFilesStatus.setText("Clear the search before creating a folder.");
            pcFilesStatus.setTextColor(WARNING);
            return;
        }
        EditText nameInput = new EditText(this);
        nameInput.setSingleLine(true);
        nameInput.setHint("Folder name");
        nameInput.setInputType(android.text.InputType.TYPE_CLASS_TEXT
                | android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        new android.app.AlertDialog.Builder(this)
                .setTitle("Create folder on PC")
                .setMessage("Creates a folder in the currently open PC location.")
                .setView(nameInput)
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Create", (dialog, which) -> {
                    String name = nameInput.getText().toString().trim();
                    if (name.isEmpty()) {
                        pcFilesStatus.setText("Enter a folder name.");
                        pcFilesStatus.setTextColor(WARNING);
                        return;
                    }
                    runPcFileMutation(
                            pcFilesNewFolderButton, pcFilesCurrentPath, name,
                            "Creating folder…"
                    );
                })
                .show();
    }

    private void showPcFileActions(
            View anchor, String path, String name, boolean directory
    ) {
        android.widget.PopupMenu menu = new android.widget.PopupMenu(this, anchor);
        if (directory) {
            menu.getMenu().add("Open");
        } else {
            menu.getMenu().add("Download");
        }
        menu.getMenu().add("Delete");
        menu.setOnMenuItemClickListener(item -> {
            String action = item.getTitle().toString();
            if ("Delete".equals(action)) {
                runPcFileMutation(anchor, path, null, "Deleting " + name + "…");
            } else if (directory) {
                pcFilesCurrentPath = path;
                pcFilesSearchQuery = "";
                pcFilesSearchInput.setText("");
                pcFilesLoadedCount = 0;
                loadPcFiles(false);
            } else {
                downloadPcFile(path, name);
            }
            return true;
        });
        menu.show();
    }

    private void runPcFileMutation(
            View button, String path, String newFolderName, String progress
    ) {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcFilesStatus.setText("Reconnect the secure PC session first.");
            pcFilesStatus.setTextColor(WARNING);
            return;
        }
        button.setEnabled(false);
        pcFilesStatus.setText(progress);
        pcFilesStatus.setTextColor(MUTED);
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        try {
            pcRemoteExecutor.execute(() -> {
                String result = null;
                Exception failure = null;
                try {
                    result = newFolderName == null
                            ? PcRemoteClient.deletePcFile(
                                    host, fingerprint, pin, path
                            )
                            : PcRemoteClient.createPcFolder(
                                    host, fingerprint, pin, path, newFolderName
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
                    pcFilesStatus.setText(error == null
                            ? message : PcRemoteClient.userMessage(error));
                    pcFilesStatus.setTextColor(error == null ? ACCENT : WARNING);
                    if (error == null) {
                        uiHandler.postDelayed(() -> loadPcFiles(false), 900);
                    }
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            button.setEnabled(true);
            pcFilesStatus.setText("PC file operations are unavailable.");
            pcFilesStatus.setTextColor(WARNING);
        }
    }

    private String formatPcFileSize(long bytes) {
        if (bytes < 1024) {
            return bytes + " B";
        }
        if (bytes < 1024L * 1024) {
            return String.format(Locale.getDefault(), "%.1f KB", bytes / 1024.0);
        }
        if (bytes < 1024L * 1024 * 1024) {
            return String.format(
                    Locale.getDefault(), "%.1f MB", bytes / (1024.0 * 1024)
            );
        }
        return String.format(
                Locale.getDefault(), "%.1f GB", bytes / (1024.0 * 1024 * 1024)
        );
    }

    private void choosePhoneFilesForUpload() {
        if (pcFilesUploading) {
            return;
        }
        if (currentPcSessionPin().isEmpty()) {
            pcFilesStatus.setText("Connect the secure PC session before sending files.");
            pcFilesStatus.setTextColor(WARNING);
            return;
        }
        Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        picker.addCategory(Intent.CATEGORY_OPENABLE);
        picker.setType("*/*");
        picker.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        try {
            startActivityForResult(picker, REQUEST_PHONE_FILE_UPLOAD);
        } catch (android.content.ActivityNotFoundException error) {
            pcFilesStatus.setText("No Android file picker is available.");
            pcFilesStatus.setTextColor(WARNING);
        }
    }

    private void downloadPcFile(String path, String name) {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcFilesStatus.setText("Reconnect to the secure PC session to download files.");
            pcFilesStatus.setTextColor(WARNING);
            return;
        }
        pcFilesStatus.setText("Downloading " + name + "…");
        pcFilesStatus.setTextColor(MUTED);
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        try {
            pcRemoteExecutor.execute(() -> {
                long downloaded = 0;
                Uri destination = null;
                Exception failure = null;
                try {
                    android.content.ContentValues values = new android.content.ContentValues();
                    values.put(android.provider.MediaStore.MediaColumns.DISPLAY_NAME, name);
                    values.put(
                            android.provider.MediaStore.MediaColumns.MIME_TYPE,
                            "application/octet-stream"
                    );
                    values.put(
                            android.provider.MediaStore.MediaColumns.RELATIVE_PATH,
                            "Download/CAM_REC"
                    );
                    values.put(android.provider.MediaStore.MediaColumns.IS_PENDING, 1);
                    destination = getContentResolver().insert(
                            android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, values
                    );
                    if (destination == null) {
                        throw new java.io.IOException(
                                "Android could not create the file in Downloads/CAM_REC."
                        );
                    }
                    downloaded = PcRemoteClient.downloadPcFile(
                            host, fingerprint, pin, path, getContentResolver(), destination
                    );
                    android.content.ContentValues ready = new android.content.ContentValues();
                    ready.put(android.provider.MediaStore.MediaColumns.IS_PENDING, 0);
                    if (getContentResolver().update(destination, ready, null, null) != 1) {
                        throw new java.io.IOException(
                                "Android did not publish the downloaded file to Downloads."
                        );
                    }
                    try (android.database.Cursor cursor = getContentResolver().query(
                            destination,
                            new String[]{android.provider.OpenableColumns.SIZE},
                            null, null, null
                    )) {
                        if (cursor == null || !cursor.moveToFirst()) {
                            throw new java.io.IOException(
                                    "Android could not verify the downloaded file."
                            );
                        }
                        int sizeColumn = cursor.getColumnIndex(
                                android.provider.OpenableColumns.SIZE
                        );
                        if (sizeColumn < 0 || cursor.isNull(sizeColumn)
                                || cursor.getLong(sizeColumn) != downloaded) {
                            throw new java.io.IOException(
                                    "The saved file size did not match the PC download."
                            );
                        }
                    }
                } catch (Exception error) {
                    failure = error;
                    if (destination != null) {
                        getContentResolver().delete(destination, null, null);
                    }
                }
                long result = downloaded;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcFilesStatus == null) {
                        return;
                    }
                    pcFilesStatus.setText(error == null
                            ? "Downloaded to Downloads/CAM_REC/" + name
                                    + " (" + formatPcFileSize(result) + ")."
                            : "Download failed: " + PcRemoteClient.userMessage(error));
                    pcFilesStatus.setTextColor(error == null ? ACCENT : WARNING);
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            pcFilesStatus.setText("PC file download is unavailable.");
            pcFilesStatus.setTextColor(WARNING);
        }
    }

    private void showPcUploadDestinationPicker(java.util.List<Uri> files) {
        if (files.isEmpty()) {
            return;
        }
        if (currentPcSessionPin().isEmpty()) {
            pcFilesStatus.setText("Connect the secure PC session before choosing a destination.");
            pcFilesStatus.setTextColor(WARNING);
            return;
        }
        pcUploadDestinationPath = "";
        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(20), dp(8), dp(20), dp(4));
        pcUploadDestinationLabel = text("PC home folder", 13, ACCENT, true);
        content.addView(pcUploadDestinationLabel, matchWrap());
        pcUploadDestinationStatus = text("Loading PC folders…", 12, MUTED, false);
        pcUploadDestinationStatus.setPadding(0, dp(5), 0, dp(7));
        content.addView(pcUploadDestinationStatus, matchWrap());
        pcUploadDestinationUpButton = makeButton("Up", CARD, TEXT);
        content.addView(pcUploadDestinationUpButton, matchWrap());
        pcUploadDestinationFolders = new LinearLayout(this);
        pcUploadDestinationFolders.setOrientation(LinearLayout.VERTICAL);
        ScrollView folderScroll = new ScrollView(this);
        folderScroll.setFillViewport(false);
        folderScroll.addView(pcUploadDestinationFolders, matchWrap());
        LinearLayout.LayoutParams scrollParams = matchWrap();
        scrollParams.height = dp(300);
        scrollParams.topMargin = dp(6);
        content.addView(folderScroll, scrollParams);
        pcUploadDestinationDialog = new android.app.AlertDialog.Builder(this)
                .setTitle("Choose PC destination")
                .setView(content)
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Use this folder", null)
                .create();
        pcUploadDestinationDialog.setOnDismissListener(dialog -> {
            pcUploadDestinationDialog = null;
            pcUploadDestinationLabel = null;
            pcUploadDestinationStatus = null;
            pcUploadDestinationFolders = null;
            pcUploadDestinationUpButton = null;
            pcUploadDestinationLoading = false;
        });
        pcUploadDestinationDialog.setOnShowListener(dialog -> {
            Button choose = pcUploadDestinationDialog.getButton(
                    android.app.AlertDialog.BUTTON_POSITIVE
            );
            choose.setEnabled(false);
            choose.setOnClickListener(view -> {
                String destination = pcUploadDestinationPath;
                pcUploadDestinationDialog.dismiss();
                uploadPhoneFiles(files, destination);
            });
            pcUploadDestinationUpButton.setOnClickListener(view -> {
                if (pcUploadDestinationPath.isEmpty()) {
                    return;
                }
                int separator = pcUploadDestinationPath.lastIndexOf('/');
                pcUploadDestinationPath = separator < 0
                        ? "" : pcUploadDestinationPath.substring(0, separator);
                loadPcUploadDestinationFolders(0, false);
            });
            loadPcUploadDestinationFolders(0, false);
        });
        pcUploadDestinationDialog.show();
    }

    private void loadPcUploadDestinationFolders(int offset, boolean append) {
        android.app.AlertDialog dialog = pcUploadDestinationDialog;
        if (dialog == null || pcUploadDestinationLoading) {
            return;
        }
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcUploadDestinationStatus.setText("Reconnect to the secure PC session.");
            pcUploadDestinationStatus.setTextColor(WARNING);
            return;
        }
        pcUploadDestinationLoading = true;
        String path = pcUploadDestinationPath;
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        pcUploadDestinationStatus.setText("Loading folders…");
        pcUploadDestinationStatus.setTextColor(MUTED);
        pcUploadDestinationUpButton.setEnabled(!path.isEmpty());
        dialog.getButton(android.app.AlertDialog.BUTTON_POSITIVE).setEnabled(false);
        if (!append) {
            pcUploadDestinationFolders.removeAllViews();
        }
        try {
            pcRemoteExecutor.execute(() -> {
                org.json.JSONObject response = null;
                Exception failure = null;
                try {
                    response = PcRemoteClient.getPcFiles(
                            host, fingerprint, pin, path, offset
                    );
                } catch (Exception error) {
                    failure = error;
                }
                org.json.JSONObject result = response;
                Exception error = failure;
                runOnUiThread(() -> {
                    pcUploadDestinationLoading = false;
                    if (pcUploadDestinationDialog != dialog || !dialog.isShowing()) {
                        return;
                    }
                    if (error != null) {
                        pcUploadDestinationStatus.setText(
                                PcRemoteClient.userMessage(error)
                        );
                        pcUploadDestinationStatus.setTextColor(WARNING);
                        return;
                    }
                    try {
                        org.json.JSONArray entries = result.getJSONArray("entries");
                        for (int index = 0; index < entries.length(); index++) {
                            org.json.JSONObject entry = entries.getJSONObject(index);
                            if (!entry.optBoolean("directory")) {
                                continue;
                            }
                            String name = entry.getString("name");
                            String folderPath = entry.getString("path");
                            Button folder = makeButton("📁  " + name, CARD, TEXT);
                            folder.setGravity(Gravity.START | Gravity.CENTER_VERTICAL);
                            pcUploadDestinationFolders.addView(folder, matchWrap());
                            folder.setOnClickListener(view -> {
                                pcUploadDestinationPath = folderPath;
                                loadPcUploadDestinationFolders(0, false);
                            });
                        }
                        int nextOffset = result.getInt("offset") + entries.length();
                        boolean hasMore = result.optBoolean("has_more");
                        if (hasMore) {
                            Button loadMore = makeButton("Load more folders", CARD, TEXT);
                            pcUploadDestinationFolders.addView(loadMore, matchWrap());
                            loadMore.setOnClickListener(view -> {
                                pcUploadDestinationFolders.removeView(loadMore);
                                loadPcUploadDestinationFolders(nextOffset, true);
                            });
                        }
                        pcUploadDestinationLabel.setText(path.isEmpty()
                                ? "Destination: PC home"
                                : "Destination: PC home / " + path);
                        pcUploadDestinationStatus.setText(
                                "Choose a folder below, or use the selected folder."
                        );
                        pcUploadDestinationStatus.setTextColor(ACCENT);
                        dialog.getButton(
                                android.app.AlertDialog.BUTTON_POSITIVE
                        ).setEnabled(true);
                    } catch (org.json.JSONException parseError) {
                        pcUploadDestinationStatus.setText(
                                "The PC returned an invalid folder list."
                        );
                        pcUploadDestinationStatus.setTextColor(WARNING);
                    }
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            pcUploadDestinationLoading = false;
            pcUploadDestinationStatus.setText("PC folder access is unavailable.");
            pcUploadDestinationStatus.setTextColor(WARNING);
        }
    }

    private void uploadPhoneFiles(java.util.List<Uri> files, String directory) {
        if (files.isEmpty()) {
            return;
        }
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcFilesStatus.setText("Reconnect to the secure PC session before sending files.");
            pcFilesStatus.setTextColor(WARNING);
            return;
        }
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        pcFilesUploading = true;
        pcFilesUploadButton.setEnabled(false);
        pcFilesStatus.setText("Sending " + files.size() + " file(s) to the PC…");
        pcFilesStatus.setTextColor(MUTED);
        try {
            pcRemoteExecutor.execute(() -> {
                int uploaded = 0;
                String failureMessage = null;
                for (Uri file : files) {
                    try {
                        PcRemoteClient.uploadPhoneFile(
                                host, fingerprint, pin, directory, getContentResolver(), file
                        );
                        uploaded++;
                    } catch (Exception error) {
                        failureMessage = PcRemoteClient.userMessage(error);
                        break;
                    }
                }
                int completed = uploaded;
                String failure = failureMessage;
                runOnUiThread(() -> {
                    pcFilesUploading = false;
                    pcFilesUploadButton.setEnabled(true);
                    if (isFinishing() || isDestroyed() || pcFilesStatus == null) {
                        return;
                    }
                    String destination = directory.isEmpty()
                            ? "PC home" : "PC home/" + directory;
                    if (failure == null) {
                        pcFilesStatus.setText(
                                "Sent " + completed + " file(s) to " + destination
                                        + ". Refresh to see them."
                        );
                        pcFilesStatus.setTextColor(ACCENT);
                    } else {
                        pcFilesStatus.setText(
                                "Sent " + completed + " of " + files.size()
                                        + " file(s). " + failure
                        );
                        pcFilesStatus.setTextColor(WARNING);
                    }
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            pcFilesUploading = false;
            pcFilesUploadButton.setEnabled(true);
            pcFilesStatus.setText("Phone-to-PC file transfer is unavailable.");
            pcFilesStatus.setTextColor(WARNING);
        }
    }

    private void findPcLocation() {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            pcLocationStatus.setText("Connect first.");
            pcLocationStatus.setTextColor(WARNING);
            return;
        }
        pcLocationButton.setEnabled(false);
        pcLocationStatus.setText("Finding PC…");
        pcLocationStatus.setTextColor(MUTED);
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        try {
            pcRemoteExecutor.execute(() -> {
                double latitude = 0;
                double longitude = 0;
                double accuracy = 0;
                Exception failure = null;
                try {
                    org.json.JSONObject location = PcRemoteClient.getPcLocation(
                            host, fingerprint, pin
                    );
                    latitude = location.getDouble("latitude");
                    longitude = location.getDouble("longitude");
                    accuracy = location.getDouble("accuracy_meters");
                    if (!Double.isFinite(latitude) || !Double.isFinite(longitude)
                            || !Double.isFinite(accuracy)
                            || latitude < -90 || latitude > 90
                            || longitude < -180 || longitude > 180 || accuracy < 0) {
                        throw new IllegalStateException(
                                "The PC returned invalid location coordinates."
                        );
                    }
                } catch (Exception error) {
                    failure = error;
                }
                double foundLatitude = latitude;
                double foundLongitude = longitude;
                double foundAccuracy = accuracy;
                Exception error = failure;
                runOnUiThread(() -> {
                    if (isFinishing() || isDestroyed() || pcLocationStatus == null) {
                        return;
                    }
                    if (error != null) {
                        pcLocationButton.setEnabled(true);
                        pcLocationStatus.setText(PcRemoteClient.userMessage(error));
                        pcLocationStatus.setTextColor(WARNING);
                        return;
                    }
                    String coordinates = String.format(
                                Locale.US,
                                "Latitude: %.5f\nLongitude: %.5f\nEstimated accuracy: ±%.0f m",
                                foundLatitude, foundLongitude, foundAccuracy
                    );
                    showPcLocationMapButton(foundLatitude, foundLongitude);
                    resolvePcPlace(foundLatitude, foundLongitude, coordinates);
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            pcLocationButton.setEnabled(true);
            pcLocationStatus.setText("Unavailable.");
            pcLocationStatus.setTextColor(WARNING);
        }
    }

    private void showPcLocationMapButton(double latitude, double longitude) {
        pcLocationLatitude = latitude;
        pcLocationLongitude = longitude;
        pcLocationGoogleMapsButton.setVisibility(View.VISIBLE);
    }

    private void openPcLocationInGoogleMaps() {
        String coordinates = String.format(
                Locale.US, "%.6f,%.6f", pcLocationLatitude, pcLocationLongitude
        );
        Intent mapsIntent = new Intent(
                Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=" + coordinates)
        );
        mapsIntent.setPackage("com.google.android.apps.maps");
        try {
            startActivity(mapsIntent);
            return;
        } catch (android.content.ActivityNotFoundException ignored) {
        }
        Intent webMapsIntent = new Intent(
                Intent.ACTION_VIEW,
                Uri.parse("https://www.google.com/maps/search/?api=1&query=" + coordinates)
        );
        try {
            startActivity(webMapsIntent);
        } catch (android.content.ActivityNotFoundException error) {
            pcLocationStatus.setText("No app is available to open Google Maps.");
            pcLocationStatus.setTextColor(WARNING);
        }
    }

    private void resolvePcPlace(double latitude, double longitude, String coordinates) {
        if (!Geocoder.isPresent()) {
            showPcPlaceResult(coordinates, "Place name is unavailable on this device.", false);
            return;
        }
        Geocoder geocoder = new Geocoder(this, Locale.getDefault());
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            geocoder.getFromLocation(latitude, longitude, 5, new Geocoder.GeocodeListener() {
                @Override
                public void onGeocode(java.util.List<Address> addresses) {
                    String place = formatPcAddress(addresses);
                    runOnUiThread(() -> showPcPlaceResult(
                            coordinates,
                            place == null
                                    ? "No place name found; showing coordinates." : place,
                            place != null
                    ));
                }

                @Override
                public void onError(String errorMessage) {
                    runOnUiThread(() -> showPcPlaceResult(
                            coordinates, "Place lookup unavailable; showing coordinates.", false
                    ));
                }
            });
            return;
        }
        try {
            pcRemoteExecutor.execute(() -> {
                String place;
                boolean found;
                try {
                    @SuppressWarnings("deprecation")
                    java.util.List<Address> addresses =
                            geocoder.getFromLocation(latitude, longitude, 5);
                    place = formatPcAddress(addresses);
                    found = place != null;
                } catch (java.io.IOException | RuntimeException error) {
                    place = null;
                    found = false;
                }
                String result = place;
                boolean hasPlace = found;
                runOnUiThread(() -> showPcPlaceResult(
                        coordinates,
                        hasPlace ? result : "Place lookup unavailable; showing coordinates.",
                        hasPlace
                ));
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            showPcPlaceResult(coordinates, "Place lookup unavailable; showing coordinates.", false);
        }
    }

    private static String formatPcAddress(java.util.List<Address> addresses) {
        if (addresses == null || addresses.isEmpty()) {
            return null;
        }
        Address bestAddress = addresses.get(0);
        for (Address candidate : addresses) {
            if (candidate.getSubAdminArea() != null
                    || candidate.getSubLocality() != null) {
                bestAddress = candidate;
                break;
            }
        }
        ArrayList<String> components = new ArrayList<>();
        addPcAddressComponent(components, "Neighborhood", bestAddress.getSubLocality());
        addPcAddressComponent(
                components, "District / county", bestAddress.getSubAdminArea()
        );
        addPcAddressComponent(components, "Locality", bestAddress.getLocality());
        addPcAddressComponent(components, "Region", bestAddress.getAdminArea());
        addPcAddressComponent(components, "Country", bestAddress.getCountryName());
        if (!components.isEmpty()) {
            return android.text.TextUtils.join(" · ", components);
        }
        String line = bestAddress.getAddressLine(0);
        return line == null || line.trim().isEmpty() ? null : line.trim();
    }

    private static void addPcAddressComponent(
            ArrayList<String> components, String label, String rawValue
    ) {
        if (rawValue == null || rawValue.trim().isEmpty()) {
            return;
        }
        String value = rawValue.trim();
        for (String component : components) {
            if (component.equalsIgnoreCase(label + ": " + value)
                    || component.endsWith(": " + value)) {
                return;
            }
        }
        components.add(label + ": " + value);
    }

    private void showPcPlaceResult(String coordinates, String place, boolean found) {
        if (isFinishing() || isDestroyed() || pcLocationStatus == null) {
            return;
        }
        pcLocationButton.setEnabled(true);
        pcLocationStatus.setText(coordinates + "\nPlace: " + place);
        pcLocationStatus.setTextColor(found ? ACCENT : WARNING);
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
        row.setPadding(dp(8), dp(5), dp(6), dp(5));
        row.setBackground(rounded(
                Color.argb(124, 17, 29, 43), dp(12), Color.argb(105, 76, 96, 119)
        ));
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

    private void addPcAppRow(String name, String appId, boolean hidden) {
        LinearLayout row = new LinearLayout(this);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setPadding(dp(10), dp(7), dp(6), dp(7));
        row.setBackground(rounded(
                Color.rgb(15, 38, 48), dp(15), Color.rgb(31, 62, 74)
        ));
        TextView appIcon = makePcItemIcon("▦");
        row.addView(appIcon, new LinearLayout.LayoutParams(dp(36), dp(36)));
        LinearLayout appLabels = new LinearLayout(this);
        appLabels.setOrientation(LinearLayout.VERTICAL);
        TextView appName = text(name, 13, TEXT, false);
        appName.setSingleLine(true);
        appName.setEllipsize(android.text.TextUtils.TruncateAt.END);
        appLabels.addView(appName, matchWrap());
        appLabels.addView(text("PC app", 11, MUTED, false), matchWrap());
        LinearLayout.LayoutParams labelsParams = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
        );
        labelsParams.leftMargin = dp(10);
        labelsParams.rightMargin = dp(6);
        row.addView(appLabels, labelsParams);
        Button launch = makeButton("Open", ACCENT, Color.rgb(7, 29, 32));
        launch.setTextSize(12);
        launch.setMinHeight(dp(38));
        launch.setPadding(dp(10), 0, dp(10), 0);
        row.addView(launch, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, dp(42)
        ));
        TextView menuButton = makeOverflowButton("More actions for " + name);
        LinearLayout.LayoutParams menuParams = new LinearLayout.LayoutParams(
                dp(34), dp(42)
        );
        menuParams.leftMargin = dp(4);
        row.addView(menuButton, menuParams);
        LinearLayout.LayoutParams rowParams = matchWrap();
        rowParams.bottomMargin = dp(7);
        pcAppsList.addView(row, rowParams);
        launch.setOnClickListener(view -> launchPcApp(appId, launch));
        menuButton.setOnClickListener(view -> {
            android.widget.PopupMenu menu =
                    new android.widget.PopupMenu(this, menuButton);
            menu.getMenu().add(hidden ? "Show in AL-LINK" : "Hide from AL-LINK");
            menu.getMenu().add("Uninstall");
            menu.setOnMenuItemClickListener(item -> {
                if ("Uninstall".contentEquals(item.getTitle())) {
                    uninstallPcApp(appId, menuButton);
                } else {
                    setPcAppHidden(appId, !hidden);
                }
                return true;
            });
            menu.show();
        });
    }

    private void uninstallPcApp(String appId, View button) {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            setPcAppsStatus("Reconnect the live PC screen first.", WARNING);
            return;
        }
        button.setEnabled(false);
        setPcAppsStatus("Uninstalling app on PC…", MUTED);
        String host = hostInput.getText().toString().trim();
        String fingerprint = pcFingerprintInput.getText().toString().trim();
        try {
            pcRemoteExecutor.execute(() -> {
                String result = null;
                Exception failure = null;
                try {
                    result = PcRemoteClient.uninstallPcApp(
                            host, fingerprint, pin, appId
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
                    setPcAppsStatus(error == null
                            ? message : PcRemoteClient.userMessage(error),
                            error == null ? ACCENT : WARNING);
                    if (error == null) {
                        java.util.Set<String> hiddenApps = new java.util.HashSet<>(
                                getPreferences(MODE_PRIVATE).getStringSet(
                                        "hidden_pc_app_ids",
                                        java.util.Collections.emptySet()
                                )
                        );
                        if (hiddenApps.remove(appId)) {
                            getPreferences(MODE_PRIVATE).edit()
                                    .putStringSet("hidden_pc_app_ids", hiddenApps)
                                    .apply();
                        }
                        uiHandler.postDelayed(this::refreshPcApps, 900);
                    }
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            button.setEnabled(true);
            setPcAppsStatus("PC app controls are unavailable.", WARNING);
        }
    }

    private void launchPcApp(String appId, Button button) {
        String pin = currentPcSessionPin();
        if (pin.isEmpty()) {
            setPcAppsStatus("Reconnect the live PC screen first.", WARNING);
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
                    setPcAppsStatus(error == null
                            ? message : PcRemoteClient.userMessage(error),
                            error == null ? ACCENT : WARNING);
                });
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            button.setEnabled(true);
            setPcAppsStatus("App controls are unavailable.", WARNING);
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
        field.setTextSize(14);
        field.setInputType(inputType);
        field.setPadding(dp(13), dp(11), dp(13), dp(11));
        field.setBackground(verticalGradient(
                Color.argb(236, 13, 26, 40),
                Color.argb(242, 16, 23, 38),
                dp(12),
                Color.rgb(50, 70, 91)
        ));
        field.setSelectAllOnFocus(false);
        if (isPasswordInputType(inputType)) {
            LinearLayout inputRow = new LinearLayout(this);
            inputRow.setOrientation(LinearLayout.HORIZONTAL);
            fieldGroup.addView(inputRow, new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, dp(46)
            ));
            inputRow.addView(field, new LinearLayout.LayoutParams(
                    0, ViewGroup.LayoutParams.MATCH_PARENT, 1f
            ));
            inputRow.addView(createPasswordVisibilityButton(field),
                    new LinearLayout.LayoutParams(dp(46), ViewGroup.LayoutParams.MATCH_PARENT));
        } else {
            fieldGroup.addView(field, new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, dp(46)
            ));
        }
        return field;
    }

    private static boolean isPasswordInputType(int inputType) {
        return (inputType & android.text.InputType.TYPE_MASK_VARIATION)
                == android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD;
    }

    private ImageButton createPasswordVisibilityButton(EditText field) {
        ImageButton toggle = new ImageButton(this);
        toggle.setImageResource(R.drawable.ic_visibility_off);
        toggle.setColorFilter(MUTED);
        toggle.setScaleType(ImageView.ScaleType.CENTER_INSIDE);
        toggle.setPadding(dp(10), dp(10), dp(10), dp(10));
        toggle.setBackground(rounded(Color.TRANSPARENT, dp(10), Color.TRANSPARENT));
        toggle.setContentDescription("Show password");
        toggle.setOnClickListener(view -> {
            int currentType = field.getInputType();
            boolean showPassword = isPasswordInputType(currentType);
            int selectionStart = field.getSelectionStart();
            int selectionEnd = field.getSelectionEnd();
            int variation = showPassword
                    ? android.text.InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
                    : android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD;
            field.setInputType(
                    (currentType & ~android.text.InputType.TYPE_MASK_VARIATION) | variation
            );
            int length = field.length();
            field.setSelection(
                    Math.min(Math.max(selectionStart, 0), length),
                    Math.min(Math.max(selectionEnd, 0), length)
            );
            toggle.setImageResource(showPassword
                    ? R.drawable.ic_visibility : R.drawable.ic_visibility_off);
            toggle.setContentDescription(showPassword ? "Hide password" : "Show password");
            toggle.setColorFilter(showPassword ? ACCENT : MUTED);
        });
        return toggle;
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (pairingScanActive) {
            uiHandler.removeCallbacks(pairingScanReturnRecovery);
            uiHandler.postDelayed(pairingScanReturnRecovery, 1_500);
        }
        refreshPhoneMicrophoneState();
        if (controlsStatus != null) {
            refreshControlsState();
            refreshSessionState();
            refreshSavedComputers();
            uiHandler.removeCallbacks(sessionRefresh);
            uiHandler.post(sessionRefresh);
        }
    }

    @Override
    protected void onPause() {
        uiHandler.removeCallbacks(sessionRefresh);
        for (Runnable repeat : pcMediaRepeatCallbacks.values()) {
            uiHandler.removeCallbacks(repeat);
        }
        pcMediaRepeatCallbacks.clear();
        pcMediaHeldButtons.clear();
        if (pcUnlockPasswordInput != null) {
            pcUnlockPasswordInput.getText().clear();
        }
        if (pcScreenActive) {
            stopPcScreen();
        }
        if (pcCameraActive) {
            stopPcCamera();
        }
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        unregisterReceiver(manualDisconnectReceiver);
        uiHandler.removeCallbacks(pcFilesSearchDebounce);
        uiHandler.removeCallbacks(pairingScanReturnRecovery);
        pairingScanActive = false;
        cancelActionStatusClear();
        cancelPcPowerStatusClear();
        cancelPcLoginStatusClear();
        stopPcScreen();
        stopPcCamera();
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
            ConnectionStore.Computer active = ConnectionStore.activeComputer(this);
            if (active != null) {
                String host = hostInput.getText().toString().trim();
                String portText = portInput.getText().toString().trim();
                if (!active.host.equalsIgnoreCase(host)
                        || !Integer.toString(active.port).equals(portText)) {
                    return;
                }
            }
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
        controlsStatus.setText(enabled ? "On" : "Off");
        controlsStatus.setTextColor(enabled ? ACCENT : WARNING);
        enableControls.setText(enabled ? "Manage" : "Enable controls");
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
            sessionStatus.setText("Approve sharing…");
            sessionStatus.setTextColor(WARNING);
        } else if (MirrorService.STATE_CONNECTED.equals(state)) {
            sessionStatus.setText("Sharing");
            sessionStatus.setTextColor(ACCENT);
        } else if (MirrorService.STATE_CONNECTING.equals(state)
                || MirrorService.STATE_STARTING.equals(state)) {
            sessionStatus.setText("Connecting…");
            sessionStatus.setTextColor(WARNING);
        } else if (MirrorService.STATE_RECONNECTING.equals(state)) {
            sessionStatus.setText("Reconnecting…");
            sessionStatus.setTextColor(WARNING);
        } else if (stopping) {
            sessionStatus.setText("Stopping…");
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
        if (!PhonePresenceService.isRunning() && !connected
                && message.startsWith("Not connected to a computer")) {
            message = "Offline";
        }
        if (displayedPresenceStatus != null
                && !message.equals(displayedPresenceStatus)
                && (PhonePresenceService.isRunning() || connected)) {
            setStatus(message, connected);
        }
        displayedPresenceStatus = message;
        if (connectionBadge != null) {
            connectionBadge.setText(connected ? "●  Connected" : "○  Offline");
            connectionBadge.setTextColor(connected ? ACCENT : MUTED);
            connectionBadge.setBackground(rounded(
                    connected ? Color.argb(74, 62, 218, 196)
                            : Color.argb(55, 151, 174, 190),
                    dp(16),
                    connected ? Color.argb(130, 62, 218, 196)
                            : Color.argb(100, 151, 174, 190)
            ));
        }
        presenceStatus.setText(message);
        presenceStatus.setTextColor(connected ? ACCENT : MUTED);
        refreshPhoneMicrophoneState();
        boolean connectionRunning = PhonePresenceService.isRunning();
        boolean hasAddress = hostInput != null
                && !hostInput.getText().toString().trim().isEmpty();
        connectButton.setText(connectionRunning || MirrorService.isSessionActive()
                ? "Disconnect" : hasAddress ? "Connect" : "Pair PC");
        connectButton.setEnabled(true);
        connectButton.setAlpha(1f);
        boolean canDisconnect = PhonePresenceService.isRunning()
                || MirrorService.isSessionActive();
        disconnectButton.setVisibility(View.GONE);
        disconnectButton.setEnabled(canDisconnect);
        scanPairingQrButton.setText(connected ? "Add PC" : "Scan QR");
        scanPairingQrButton.setVisibility(
                savedComputersEmpty ? View.GONE : View.VISIBLE
        );
        boolean hasSavedConnection = ConnectionStore.hasSavedConnection(this);
        forgetConnectionButton.setEnabled(hasSavedConnection);
        forgetConnectionButton.setAlpha(hasSavedConnection ? 1f : 0.55f);
        boolean cameraEnabled = getSharedPreferences(CAMERA_PREFERENCES, MODE_PRIVATE)
                .getBoolean(CAMERA_REQUESTS_ENABLED, false);
        cameraAccessButton.setText(cameraEnabled
                ? "Disable"
                : "Enable");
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

    private void refreshSavedComputers() {
        if (savedComputersContainer == null) {
            return;
        }
        savedComputersContainer.removeAllViews();
        ArrayList<ConnectionStore.Computer> computers;
        try {
            computers = ConnectionStore.listComputers(this);
        } catch (RuntimeException error) {
            savedComputersContainer.addView(text(
                    "Could not load saved computers: " + error.getMessage(),
                    12, WARNING, false
            ), matchWrap());
            return;
        }
        if (computers.isEmpty()) {
            savedComputersEmpty = true;
            TextView emptyState = text(
                    "No PC paired",
                    12, MUTED, false
            );
            emptyState.setPadding(0, 0, 0, dp(4));
            savedComputersContainer.addView(emptyState, matchWrap());
            if (scanPairingQrButton != null) {
                scanPairingQrButton.setVisibility(View.GONE);
            }
            return;
        }
        savedComputersEmpty = false;
        if (scanPairingQrButton != null) {
            scanPairingQrButton.setVisibility(View.VISIBLE);
        }
        String activeId = "";
        try {
            ConnectionStore.Computer active = ConnectionStore.activeComputer(this);
            if (active != null) {
                activeId = active.id;
            }
        } catch (RuntimeException error) {
            setStatus("Could not identify the selected PC: " + error.getMessage(), false);
        }
        for (ConnectionStore.Computer computer : computers) {
            LinearLayout row = new LinearLayout(this);
            row.setOrientation(LinearLayout.HORIZONTAL);
            row.setGravity(Gravity.CENTER_VERTICAL);
            boolean selected = computer.id.equals(activeId);
            row.setPadding(dp(12), dp(9), dp(6), dp(9));
            row.setBackground(rounded(
                    selected ? FIELD : Color.argb(110, 10, 19, 31),
                    dp(17),
                    selected ? ACCENT : BORDER
            ));
            LinearLayout.LayoutParams rowParams = matchWrap();
            rowParams.topMargin = dp(7);
            savedComputersContainer.addView(row, rowParams);

            TextView selectedIcon = text(selected ? "✓" : "○", 20,
                    selected ? ACCENT : MUTED, true);
            selectedIcon.setGravity(Gravity.CENTER);
            row.addView(selectedIcon, new LinearLayout.LayoutParams(dp(38), dp(42)));
            LinearLayout details = new LinearLayout(this);
            details.setOrientation(LinearLayout.VERTICAL);
            details.setPadding(dp(8), 0, 0, 0);
            row.addView(details, new LinearLayout.LayoutParams(
                    0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f
            ));
            String computerName = computer.host.split("\\.")[0];
            if (!computerName.isEmpty()) {
                computerName = computerName.substring(0, 1).toUpperCase(Locale.ROOT)
                        + computerName.substring(1);
            }
            TextView name = text(computerName, 16, TEXT, true);
            details.addView(name, matchWrap());
            details.addView(text(computer.host, 12, MUTED, false), matchWrap());
            row.setOnClickListener(view -> connectSavedComputer(computer));

            Button menu = makeButton("···", Color.TRANSPARENT, TEXT);
            menu.setAllCaps(false);
            menu.setTextSize(20);
            menu.setMinWidth(dp(44));
            menu.setContentDescription("Options for " + computer.host);
            row.addView(menu, new LinearLayout.LayoutParams(
                    dp(48), ViewGroup.LayoutParams.MATCH_PARENT
            ));
            menu.setOnClickListener(view -> {
                android.widget.PopupMenu popup =
                        new android.widget.PopupMenu(MainActivity.this, menu);
                popup.getMenu().add("Remove computer").setOnMenuItemClickListener(item -> {
                    confirmRemoveComputer(computer);
                    return true;
                });
                popup.show();
            });
        }
    }

    private void connectSavedComputer(ConnectionStore.Computer computer) {
        try {
            ConnectionStore.selectComputer(this, computer.id);
            pcRemoteSessionPin = computer.remotePin.isEmpty() ? null : computer.remotePin;
            hostInput.setText(computer.host);
            portInput.setText(Integer.toString(computer.port));
            pinInput.setText(computer.pin);
            pcFingerprintInput.setText(computer.remoteDraftFingerprint);
            pcRemotePinInput.setText(
                    computer.remoteDraftPin.isEmpty()
                            ? computer.remotePin : computer.remoteDraftPin
            );
            refreshSavedComputers();
            connectInStandby();
        } catch (RuntimeException error) {
            setStatus("Could not select this PC: " + error.getMessage(), false);
        }
    }

    private void confirmRemoveComputer(ConnectionStore.Computer computer) {
        new android.app.AlertDialog.Builder(this)
                .setTitle("Remove " + computer.host + "?")
                .setMessage("This removes its saved pairing and PC-specific security details "
                        + "from this phone.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Remove", (dialog, which) -> removeComputer(computer))
                .show();
    }

    private void removeComputer(ConnectionStore.Computer computer) {
        try {
            ConnectionStore.Computer active = ConnectionStore.activeComputer(this);
            boolean removingActive = active != null && active.id.equals(computer.id);
            if (removingActive) {
                stopPcScreen();
                stopPcCamera();
                if (MirrorService.isSessionActive()) {
                    MirrorService.requestStop(this);
                }
                if (PhonePresenceService.isRunning()) {
                    PhonePresenceService.disconnect(this);
                }
            }
            ConnectionStore.removeComputer(this, computer.id);
            ConnectionStore.Computer selected = ConnectionStore.activeComputer(this);
            if (selected == null) {
                pcRemoteSessionPin = null;
                getPreferences(MODE_PRIVATE).edit().remove("pc_tls_fingerprint").apply();
                hostInput.setText("");
                portInput.setText("");
                pinInput.setText("");
                pcFingerprintInput.setText("");
                pcRemotePinInput.setText("");
            } else if (removingActive) {
                pcRemoteSessionPin = selected.remotePin.isEmpty()
                        ? null : selected.remotePin;
                getPreferences(MODE_PRIVATE).edit().remove("pc_tls_fingerprint").apply();
                hostInput.setText(selected.host);
                portInput.setText(Integer.toString(selected.port));
                pinInput.setText(selected.pin);
                pcFingerprintInput.setText(selected.remoteDraftFingerprint);
                pcRemotePinInput.setText(selected.remoteDraftPin.isEmpty()
                        ? selected.remotePin : selected.remoteDraftPin);
            }
            refreshSavedComputers();
            refreshSessionState();
            setStatus("Removed " + computer.host + " from saved computers.", true);
        } catch (RuntimeException error) {
            setStatus("Could not remove the saved PC: " + error.getMessage(), false);
        }
    }

    private void refreshPhoneMicrophoneState() {
        if (phoneMicButton == null || phoneMicStatus == null) {
            return;
        }
        boolean active = PhoneAudioService.isRunning();
        phoneMicButton.setText(active ? "Mic off" : "Mic on");
        phoneMicButton.setBackground(rounded(
                active ? Color.rgb(103, 53, 54) : ACCENT, dp(12), Color.TRANSPARENT
        ));
        phoneMicButton.setTextColor(active ? TEXT : Color.rgb(7, 29, 32));
        phoneMicStatus.setText(active
                ? "On · sending to PC" : "Off");
        phoneMicStatus.setTextColor(active ? WARNING : MUTED);
    }

    private void togglePhoneMicrophone() {
        if (PhoneAudioService.isRunning()) {
            PhoneAudioService.stop(this);
            refreshPhoneMicrophoneState();
            return;
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(
                    new String[]{Manifest.permission.RECORD_AUDIO},
                    REQUEST_PHONE_MIC_PERMISSION
            );
            return;
        }
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                        != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(
                    new String[]{Manifest.permission.POST_NOTIFICATIONS},
                    REQUEST_PHONE_MIC_NOTIFICATIONS
            );
            return;
        }
        startPhoneMicrophone();
    }

    private void startPhoneMicrophone() {
        try {
            ConnectionStore.Credentials credentials = ConnectionStore.load(this);
            if (credentials == null) {
                phoneMicStatus.setText(
                        "Connect to and save a PC first; the microphone stream uses that pairing."
                );
                phoneMicStatus.setTextColor(WARNING);
                return;
            }
            PhoneAudioService.start(this, credentials.host, credentials.pin);
            phoneMicStatus.setText("Starting the microphone service…");
            phoneMicStatus.setTextColor(WARNING);
        } catch (RuntimeException error) {
            phoneMicStatus.setText("Could not start phone microphone: " + error.getMessage());
            phoneMicStatus.setTextColor(WARNING);
        }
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
                        "1. Start AL-LINK on your PC and scan its setup QR code. You can also "
                        + "enter the address and PIN manually.\n\n"
                        + "2. Saved computers appear on Home. Tap one to reconnect, or remove "
                        + "it when you no longer need it.\n\n"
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
        if (includePhoneAudio.isChecked()
                && checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                != PackageManager.PERMISSION_GRANTED) {
            setStatus(
                    "Allow audio access to stream phone audio, or deny to mirror without audio.",
                    true
            );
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
            ConnectionStore.save(
                    this,
                    settings.host,
                    settings.port,
                    settings.pin,
                    pcFingerprintInput.getText().toString().trim(),
                    pcRemotePinInput.getText().toString().trim()
            );
            refreshSavedComputers();
            PhonePresenceService.start(
                    this, settings.host, settings.pin,
                    getSharedPreferences(CAMERA_PREFERENCES, MODE_PRIVATE)
                            .getBoolean(CAMERA_REQUESTS_ENABLED, false)
            );
            refreshSessionState();
            setStatus("Connecting to " + settings.host + "…", false);
        } catch (RuntimeException error) {
            setStatus("Could not save or start the connection: " + error.getMessage(), false);
        }
    }

    private void scanPcPairingQr() {
        if (pairingScanActive) {
            return;
        }
        pairingScanActive = true;
        scanPairingQrButton.setEnabled(false);
        scanPairingQrButton.setText("Scanning…");
        setStatus("Scan the PC QR code.", true);
        try {
            GmsBarcodeScannerOptions options = new GmsBarcodeScannerOptions.Builder()
                    .setBarcodeFormats(Barcode.FORMAT_QR_CODE)
                    .enableAutoZoom()
                    .build();
            GmsBarcodeScanner scanner = GmsBarcodeScanning.getClient(this, options);
            pairingScanTask = scanner.startScan();
            pairingScanTask.addOnCompleteListener(task ->
                    runOnUiThread(() -> handlePairingScanResult(task)));
        } catch (RuntimeException error) {
            if (finishPairingQrScan()) {
                showPairingError(
                        "QR scanning is unavailable on this device. Try your phone camera "
                                + "or enter the PC details manually."
                                + errorSuffix(error)
                );
            }
        }
    }

    private void handlePairingScanResult(
            com.google.android.gms.tasks.Task<Barcode> task
    ) {
        if (!finishPairingQrScan()) {
            return;
        }
        if (task.isSuccessful()) {
            Barcode barcode = task.getResult();
            String rawValue = barcode == null ? null : barcode.getRawValue();
            if (rawValue == null || rawValue.trim().isEmpty()) {
                showPairingError("The scanner returned no QR data. Try scanning again.");
            } else {
                connectFromPairingQr(rawValue);
            }
        } else if (task.isCanceled()) {
            setStatus("QR scan cancelled.", true);
        } else {
            Exception error = task.getException();
            showPairingError(
                    "Could not scan the PC QR code. Check that Google Play services is "
                            + "available, then try again or enter the PC details manually."
                            + (error == null ? "" : errorSuffix(error))
            );
        }
    }

    private boolean finishPairingQrScan() {
        if (!pairingScanActive) {
            return false;
        }
        pairingScanActive = false;
        pairingScanTask = null;
        scanPairingQrButton.setEnabled(true);
        scanPairingQrButton.setText(PhonePresenceService.isConnected() ? "Add PC" : "Scan QR");
        return true;
    }

    private void handlePairingIntent(Intent intent) {
        if (intent == null || !Intent.ACTION_VIEW.equals(intent.getAction())) {
            return;
        }
        Uri data = intent.getData();
        if (data == null || !"allink".equals(data.getScheme())) {
            return;
        }
        setIntent(new Intent(this, MainActivity.class));
        connectFromPairingQr(data.toString());
    }

    private void connectFromPairingQr(String rawValue) {
        final PairingQrDetails details;
        try {
            details = parsePairingQr(rawValue);
        } catch (IllegalArgumentException error) {
            showPairingError(error.getMessage());
            return;
        }
        try {
            ConnectionStore.save(
                    this, details.host, details.port, details.pairingPin,
                    details.fingerprint, details.remotePin
            );
        } catch (RuntimeException error) {
            showPairingError("Could not securely save this PC: " + error.getMessage());
            return;
        }
        hostInput.setText(details.host);
        portInput.setText(Integer.toString(details.port));
        pinInput.setText(details.pairingPin);
        pcFingerprintInput.setText(details.fingerprint);
        pcRemotePinInput.setText(details.remotePin);
        pcRemoteSessionPin = details.remotePin;
        saveConnectionDraft();
        saveRemoteDraft();
        refreshSavedComputers();
        setStatus("Setup code scanned and saved. Connecting to " + details.host + "…", true);
        connectInStandby();
    }

    private void showPairingError(String message) {
        setStatus(message, false);
        new android.app.AlertDialog.Builder(this)
                .setTitle("PC QR code not accepted")
                .setMessage(message)
                .setPositiveButton("OK", null)
                .show();
    }

    private static String errorSuffix(Exception error) {
        String message = error.getLocalizedMessage();
        return message == null || message.isEmpty() ? "" : "\n\n" + message;
    }

    private PairingQrDetails parsePairingQr(String rawValue) {
        if (rawValue == null || rawValue.length() > 2048) {
            throw new IllegalArgumentException("The QR code does not contain valid PC setup data.");
        }
        Uri uri = Uri.parse(rawValue);
        if (!"allink".equals(uri.getScheme())) {
            throw new IllegalArgumentException("The QR link does not use the AL-LINK scheme.");
        }
        if (!"pair".equals(uri.getHost())
                || (uri.getPath() != null && !uri.getPath().isEmpty())) {
            throw new IllegalArgumentException("The QR link is not an AL-LINK PC setup link.");
        }
        java.util.Set<String> queryNames = uri.getQueryParameterNames();
        if (queryNames.size() != 6
                || !queryNames.contains("v")
                || !queryNames.contains("host")
                || !queryNames.contains("port")
                || !queryNames.contains("pairing_pin")
                || !queryNames.contains("remote_pin")
                || !queryNames.contains("fingerprint")) {
            throw new IllegalArgumentException("This is not an AL-LINK PC setup QR code.");
        }
        String version = singleQueryValue(uri, "v");
        String host = singleQueryValue(uri, "host");
        String portText = singleQueryValue(uri, "port");
        String pairingPin = singleQueryValue(uri, "pairing_pin");
        String remotePin = singleQueryValue(uri, "remote_pin");
        String fingerprint = singleQueryValue(uri, "fingerprint");
        if (!"1".equals(version)) {
            throw new IllegalArgumentException("This AL-LINK setup QR version is not supported.");
        }
        if (!isValidPcAddress(host)) {
            throw new IllegalArgumentException("The QR code contains an invalid PC address.");
        }
        if (!portText.matches("[0-9]{1,5}")) {
            throw new IllegalArgumentException("The QR code contains an invalid mirror port.");
        }
        int port = Integer.parseInt(portText);
        if (port < 1 || port > 65535) {
            throw new IllegalArgumentException("The QR code contains an invalid mirror port.");
        }
        if (!pairingPin.matches("[0-9]{6}") || !remotePin.matches("[0-9]{6}")) {
            throw new IllegalArgumentException("The QR code contains an invalid PC PIN.");
        }
        if (!fingerprint.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("The QR code contains an invalid TLS fingerprint.");
        }
        return new PairingQrDetails(host, port, pairingPin, remotePin, fingerprint);
    }

    private static String singleQueryValue(Uri uri, String key) {
        java.util.List<String> values = uri.getQueryParameters(key);
        if (values.size() != 1) {
            throw new IllegalArgumentException("The QR code contains invalid setup data.");
        }
        return values.get(0);
    }

    private static final class PairingQrDetails {
        final String host;
        final int port;
        final String pairingPin;
        final String remotePin;
        final String fingerprint;

        PairingQrDetails(
                String host, int port, String pairingPin, String remotePin,
                String fingerprint
        ) {
            this.host = host;
            this.port = port;
            this.pairingPin = pairingPin;
            this.remotePin = remotePin;
            this.fingerprint = fingerprint;
        }
    }

    private void disconnectFromComputer() {
        stopPcScreen();
        stopPcCamera();
        if (MirrorService.isSessionActive()) {
            MirrorService.requestStop(this);
        }
        PhonePresenceService.disconnect(this);
        refreshSessionState();
        setStatus("Disconnected. Saved PC pairing is kept; tap Connect to reconnect.", true);
    }

    private void confirmForgetComputer() {
        ConnectionStore.Computer active = ConnectionStore.activeComputer(this);
        if (active == null) {
            setStatus("There are no saved computers to remove.", false);
            return;
        }
        confirmRemoveComputer(active);
    }

    private ConnectionSettings readConnectionSettings() {
        String host = hostInput.getText().toString().trim();
        String pin = pinInput.getText().toString().trim();
        String portText = portInput.getText().toString().trim();
        hostInput.setError(null);
        portInput.setError(null);
        pinInput.setError(null);
        if (!isValidPcAddress(host)) {
            hostInput.setError("Enter the PC's IP address or network name");
            setStatus("Enter a valid PC IP address or network name.", false);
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
        if (requestCode == REQUEST_PHONE_MIC_PERMISSION) {
            if (grantResults.length > 0
                    && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                togglePhoneMicrophone();
            } else if (phoneMicStatus != null) {
                phoneMicStatus.setText("Microphone permission was denied; audio sharing is off.");
                phoneMicStatus.setTextColor(WARNING);
            }
            return;
        }
        if (requestCode == REQUEST_PHONE_MIC_NOTIFICATIONS) {
            if (grantResults.length > 0
                    && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                startPhoneMicrophone();
            } else if (phoneMicStatus != null) {
                phoneMicStatus.setText(
                        "Notification permission is required so microphone sharing shows a Stop control."
                );
                phoneMicStatus.setTextColor(WARNING);
            }
            return;
        }
        if (requestCode != REQUEST_AUDIO_PERMISSION || !capturePending) {
            return;
        }
        if (grantResults.length == 0
                || grantResults[0] != PackageManager.PERMISSION_GRANTED) {
            setStatus(
                    "Audio permission was denied. Screen sharing will start without phone "
                            + "microphone or app audio.",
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
        if (requestCode == REQUEST_PHONE_FILE_UPLOAD) {
            if (resultCode != RESULT_OK || data == null) {
                pcFilesStatus.setText("Phone file selection was cancelled.");
                pcFilesStatus.setTextColor(MUTED);
                return;
            }
            java.util.ArrayList<Uri> selectedFiles = new java.util.ArrayList<>();
            android.content.ClipData clipData = data.getClipData();
            if (clipData != null) {
                for (int index = 0; index < clipData.getItemCount(); index++) {
                    Uri uri = clipData.getItemAt(index).getUri();
                    if (uri != null && !selectedFiles.contains(uri)) {
                        selectedFiles.add(uri);
                    }
                }
            } else if (data.getData() != null) {
                selectedFiles.add(data.getData());
            }
            showPcUploadDestinationPicker(selectedFiles);
            return;
        }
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
        service.putExtra(MirrorService.EXTRA_INCLUDE_AUDIO,
                includePhoneAudio != null && includePhoneAudio.isChecked());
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

    private boolean isValidPcAddress(String address) {
        String[] parts = address.split("\\.", -1);
        if (parts.length == 4) {
            boolean ipv4 = true;
            for (String part : parts) {
                if (!part.matches("[0-9]{1,3}")) {
                    ipv4 = false;
                    break;
                }
                try {
                    if (Integer.parseInt(part) > 255) {
                        ipv4 = false;
                        break;
                    }
                } catch (NumberFormatException error) {
                    ipv4 = false;
                    break;
                }
            }
            if (ipv4) {
                return true;
            }
            if (address.matches("[0-9.]+")) {
                return false;
            }
        }
        if (address.isEmpty() || address.length() > 253
                || address.startsWith(".") || address.endsWith(".")) {
            return false;
        }
        for (String label : parts) {
            if (label.isEmpty() || label.length() > 63
                    || !label.matches("[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?")) {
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

    private void setPcPowerProgress(String message) {
        cancelPcPowerStatusClear();
        if (pcPowerStatus != null) {
            pcPowerStatus.setText(message);
            pcPowerStatus.setTextColor(MUTED);
            schedulePcPowerStatusClear(message);
        }
    }

    private void showPcPowerStatus(String message, int color) {
        cancelPcPowerStatusClear();
        if (pcPowerStatus == null) {
            return;
        }
        pcPowerStatus.setText(message);
        pcPowerStatus.setTextColor(color);
        schedulePcPowerStatusClear(message);
    }

    private void schedulePcPowerStatusClear(String message) {
        Runnable clear = new Runnable() {
            @Override
            public void run() {
                if (pcPowerStatusClear == this
                        && message.contentEquals(pcPowerStatus.getText())) {
                    pcPowerStatus.setText("");
                    pcPowerStatus.setTextColor(MUTED);
                    pcPowerStatusClear = null;
                }
            }
        };
        pcPowerStatusClear = clear;
        uiHandler.postDelayed(clear, POWER_STATUS_DISPLAY_MS);
    }

    private void cancelPcPowerStatusClear() {
        if (pcPowerStatusClear != null) {
            uiHandler.removeCallbacks(pcPowerStatusClear);
            pcPowerStatusClear = null;
        }
    }

    private void setPcLoginProgress(String message) {
        cancelPcLoginStatusClear();
        if (pcLoginStatus != null) {
            pcLoginStatus.setText(message);
            pcLoginStatus.setTextColor(MUTED);
            schedulePcLoginStatusClear(message);
        }
    }

    private void showPcLoginStatus(String message, int color) {
        cancelPcLoginStatusClear();
        if (pcLoginStatus == null) {
            return;
        }
        pcLoginStatus.setText(message);
        pcLoginStatus.setTextColor(color);
        schedulePcLoginStatusClear(message);
    }

    private void schedulePcLoginStatusClear(String message) {
        Runnable clear = new Runnable() {
            @Override
            public void run() {
                if (pcLoginStatusClear == this
                        && message.contentEquals(pcLoginStatus.getText())) {
                    pcLoginStatus.setText("");
                    pcLoginStatus.setTextColor(MUTED);
                    pcLoginStatusClear = null;
                }
            }
        };
        pcLoginStatusClear = clear;
        uiHandler.postDelayed(clear, POWER_STATUS_DISPLAY_MS);
    }

    private void cancelPcLoginStatusClear() {
        if (pcLoginStatusClear != null) {
            uiHandler.removeCallbacks(pcLoginStatusClear);
            pcLoginStatusClear = null;
        }
    }

    private void setStatus(String message, boolean positive) {
        if (status == null || statusIndicator == null) {
            return;
        }
        cancelActionStatusClear();
        status.setText(message);
        int color = positive ? ACCENT : WARNING;
        status.setTextColor(color);
        statusIndicator.setTextColor(color);
        Runnable clear = new Runnable() {
            @Override
            public void run() {
                if (actionStatusClear == this && message.contentEquals(status.getText())) {
                    status.setText("Ready");
                    status.setTextColor(MUTED);
                    statusIndicator.setTextColor(MUTED);
                    actionStatusClear = null;
                }
            }
        };
        actionStatusClear = clear;
        uiHandler.postDelayed(clear, ACTION_STATUS_DISPLAY_MS);
    }

    private void cancelActionStatusClear() {
        if (actionStatusClear != null) {
            uiHandler.removeCallbacks(actionStatusClear);
            actionStatusClear = null;
        }
    }

    private void addBrandWatermark(FrameLayout container) {
        TextView watermark = text("@al-bert", 9, Color.rgb(181, 198, 208), true);
        watermark.setPadding(dp(6), dp(3), dp(6), dp(3));
        watermark.setBackground(rounded(
                Color.argb(226, 31, 39, 57), dp(9), Color.rgb(73, 91, 112)
        ));
        watermark.setAlpha(0.86f);
        FrameLayout.LayoutParams params = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM | Gravity.END
        );
        params.setMargins(0, 0, dp(8), dp(8));
        container.addView(watermark, params);
    }

    private Button makeButton(String label, int background, int foreground) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setTextColor(foreground);
        button.setTextSize(14);
        button.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        button.setGravity(Gravity.CENTER);
        button.setPadding(dp(13), dp(8), dp(13), dp(8));
        button.setMinHeight(dp(44));
        button.setElevation(dp(2));
        if ("Power off".equalsIgnoreCase(label)
                || label.toLowerCase(Locale.ROOT).contains("power off")
                || "Stop".equalsIgnoreCase(label)) {
            button.setBackground(horizontalGradient(
                    Color.rgb(255, 88, 125), Color.rgb(211, 38, 91), dp(13)
            ));
            button.setTextColor(Color.WHITE);
        } else if ("Reboot".equalsIgnoreCase(label)) {
            button.setBackground(horizontalGradient(
                    Color.rgb(231, 153, 85), Color.rgb(190, 93, 82), dp(13)
            ));
        } else if (background == ACCENT) {
            button.setBackground(horizontalGradient(ACCENT, BLUE, dp(13)));
        } else if (background == Color.TRANSPARENT) {
            button.setBackground(rounded(Color.TRANSPARENT, dp(13), ACCENT));
        } else {
            button.setBackground(verticalGradient(
                    Color.argb(232, 55, 62, 82),
                    Color.argb(238, 35, 38, 58),
                    dp(13),
                    BORDER
            ));
        }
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

    private GradientDrawable verticalGradient(int top, int middle, int bottom) {
        GradientDrawable shape = new GradientDrawable(
                GradientDrawable.Orientation.TOP_BOTTOM,
                new int[]{top, middle, bottom}
        );
        shape.setCornerRadius(dp(18));
        return shape;
    }

    private GradientDrawable verticalGradient(
            int top, int bottom, int radius, int stroke
    ) {
        GradientDrawable shape = new GradientDrawable(
                GradientDrawable.Orientation.TOP_BOTTOM,
                new int[]{top, bottom}
        );
        shape.setCornerRadius(radius);
        if (stroke != Color.TRANSPARENT) {
            shape.setStroke(dp(1), stroke);
        }
        return shape;
    }

    private GradientDrawable horizontalGradient(int start, int end, int radius) {
        GradientDrawable shape = new GradientDrawable(
                GradientDrawable.Orientation.LEFT_RIGHT,
                new int[]{start, end}
        );
        shape.setCornerRadius(radius);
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
