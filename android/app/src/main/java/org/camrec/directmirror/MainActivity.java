package org.camrec.directmirror;

import android.accessibilityservice.AccessibilityServiceInfo;
import android.Manifest;
import android.app.Activity;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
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
import android.view.accessibility.AccessibilityManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.util.ArrayList;

public final class MainActivity extends Activity {
    private static final int REQUEST_CAPTURE = 4101;
    private static final int REQUEST_AUDIO_PERMISSION = 4102;
    private static final int REQUEST_CAMERA_PERMISSION = 4103;
    private static final int REQUEST_FILES_TREE = 4104;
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
    private TextView recorderControlStatus;
    private Button startButton;
    private Button stopButton;
    private TextView presenceStatus;
    private CheckBox keepAwake;
    private boolean capturePending;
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

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setClipToPadding(false);
        scroll.setBackgroundColor(BACKGROUND);

        LinearLayout content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        content.setPadding(dp(20), dp(18), dp(20), dp(28));
        scroll.addView(content, new ScrollView.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));

        addHeader(content);
        TextView heading = text("Your phone on desktop", 25, TEXT, true);
        heading.setPadding(0, dp(22), 0, dp(6));
        content.addView(heading, matchWrap());
        TextView intro = text(
                "Mirror your phone. Control it from your computer.",
                14, MUTED, false
        );
        intro.setLineSpacing(dp(3), 1f);
        intro.setPadding(0, 0, 0, dp(18));
        content.addView(intro, matchWrap());

        SharedPreferences saved = getPreferences(MODE_PRIVATE);
        LinearLayout connectionCard = addCard(content, "01  ·  CONNECT",
                "Enter the address and PIN shown on your computer.");
        hostInput = addField(connectionCard, "Computer IP address",
                "", android.text.InputType.TYPE_CLASS_TEXT
                        | android.text.InputType.TYPE_TEXT_VARIATION_URI);

        LinearLayout connectionRow = new LinearLayout(this);
        connectionRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams rowParams = matchWrap();
        rowParams.topMargin = dp(12);
        connectionCard.addView(connectionRow, rowParams);
        portInput = addField(connectionRow, "Port", "",
                android.text.InputType.TYPE_CLASS_NUMBER, 1f);
        pinInput = addField(connectionRow, "6-digit PIN", "",
                android.text.InputType.TYPE_CLASS_NUMBER, 1f);
        portInput.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_NEXT);
        pinInput.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_DONE);
        pinInput.setFilters(new android.text.InputFilter[]{
                new android.text.InputFilter.LengthFilter(6)
        });
        LinearLayout presenceActions = new LinearLayout(this);
        presenceActions.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams presenceActionsParams = matchWrap();
        presenceActionsParams.topMargin = dp(12);
        connectionCard.addView(presenceActions, presenceActionsParams);
        connectButton = makeButton("Connect in standby", ACCENT, Color.rgb(7, 29, 32));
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
        presenceStatus = text(PhonePresenceService.getStatus(), 12, MUTED, false);
        presenceStatus.setPadding(0, dp(10), 0, 0);
        connectionCard.addView(presenceStatus, matchWrap());
        TextView cameraNote = text(
                "Optional: allow the desktop recorder to request the phone camera while connected.",
                12, MUTED, false
        );
        cameraNote.setPadding(0, dp(13), 0, dp(4));
        connectionCard.addView(cameraNote, matchWrap());
        cameraAccessButton = makeButton("", Color.rgb(37, 49, 58), TEXT);
        cameraAccessButton.setOnClickListener(view -> toggleCameraRequests());
        connectionCard.addView(cameraAccessButton, matchWrap());
        phoneFilesButton = makeButton("Choose shared files folder", CARD, TEXT);
        LinearLayout.LayoutParams filesButtonParams = matchWrap();
        filesButtonParams.topMargin = dp(8);
        connectionCard.addView(phoneFilesButton, filesButtonParams);
        phoneFilesButton.setOnClickListener(view -> chooseSharedFilesFolder());
        phoneFilesStatus = text("", 12, MUTED, false);
        phoneFilesStatus.setPadding(0, dp(7), 0, 0);
        phoneFilesStatus.setText(PhoneFileAccess.hasFolderAccess(this)
                ? "Shared folder access is ready for the PC."
                : "Grant access to a shared folder to manage phone files from the PC.");
        connectionCard.addView(phoneFilesStatus, matchWrap());

        LinearLayout recorderCard = addCard(content, "02  ·  PC RECORDER",
                "Control recording and the phone-camera overlay over this CAM_REC connection.");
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

        LinearLayout controlsCard = addCard(content, "03  ·  PHONE CONTROLS",
                "Allow taps, swipes, navigation, and typing from your PC.");
        controlsStatus = text("", 13, MUTED, false);
        controlsStatus.setPadding(0, dp(14), 0, dp(10));
        controlsCard.addView(controlsStatus, matchWrap());
        enableControls = makeButton("", CARD, TEXT);
        enableControls.setOnClickListener(view ->
                startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        controlsCard.addView(enableControls, matchWrap());

        LinearLayout sessionCard = addCard(content, "04  ·  SCREEN SHARING",
                "Connect first, then approve screen sharing only when you want to mirror.");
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

        LinearLayout statusCard = new LinearLayout(this);
        statusCard.setGravity(Gravity.CENTER_VERTICAL);
        statusCard.setPadding(dp(15), dp(13), dp(15), dp(13));
        statusCard.setBackground(rounded(CARD, dp(16), Color.rgb(34, 52, 64)));
        LinearLayout.LayoutParams statusParams = matchWrap();
        statusParams.topMargin = dp(14);
        content.addView(statusCard, statusParams);
        statusIndicator = text("●", 13, MUTED, true);
        statusCard.addView(statusIndicator, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        status = text("Ready to connect. Pairing PIN isn't saved.", 13, MUTED, false);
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
        content.addView(setupGuide, guideParams);

        setContentView(scroll);
        if (savedInstanceState != null) {
            capturePending = savedInstanceState.getBoolean("capture_pending", false);
            pendingHost = savedInstanceState.getString("pending_host");
            pendingPort = savedInstanceState.getInt("pending_port");
            pendingPin = savedInstanceState.getString("pending_pin");
        }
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

    private LinearLayout addCard(LinearLayout parent, String title, String description) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(17), dp(17), dp(17), dp(17));
        card.setBackground(rounded(CARD, dp(19), Color.rgb(34, 52, 64)));
        card.setElevation(dp(2));
        LinearLayout.LayoutParams cardParams = matchWrap();
        cardParams.bottomMargin = dp(12);
        parent.addView(card, cardParams);

        TextView heading = text(title, 11, ACCENT, true);
        card.addView(heading, matchWrap());
        TextView supporting = text(description, 13, MUTED, false);
        supporting.setLineSpacing(dp(2), 1f);
        supporting.setPadding(0, dp(7), 0, dp(8));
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
            if (PhonePresenceService.sendRecorderAction(action)) {
                recorderControlStatus.setText(label + " command queued for the PC.");
                recorderControlStatus.setTextColor(ACCENT);
            } else {
                recorderControlStatus.setText("PC control command could not be sent.");
                recorderControlStatus.setTextColor(WARNING);
            }
        });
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
        super.onPause();
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        outState.putBoolean("capture_pending", capturePending);
        outState.putString("pending_host", pendingHost);
        outState.putInt("pending_port", pendingPort);
        outState.putString("pending_pin", pendingPin);
        super.onSaveInstanceState(outState);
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
                || MirrorService.isSessionActive());
        disconnectButton.setAlpha(disconnectButton.isEnabled() ? 1f : 0.55f);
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
                .setTitle("Connect and control your phone")
                .setMessage(
                        "1. Run adb-cam mirror on your computer.\n\n"
                        + "2. Enter its IP, port, and temporary PIN. Tap Connect in standby; "
                        + "the PIN isn't saved.\n\n"
                        + "3. Tap Start mirroring only when wanted and approve screen sharing. "
                        + "Declining audio permission only disables phone audio.\n\n"
                        + "4. Enable CAM_REC phone controls in Accessibility for taps, navigation, "
                        + "and typing. Enable desktop camera requests separately if desired; "
                        + "Android shows a camera indicator and an ongoing notification while streaming.\n\n"
                        + "Stop sharing without disconnecting, or use Disconnect to end standby too. "
                        + "The background connection uses a small amount of battery and network data."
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
            return;
        }
        try {
            PhonePresenceService.start(
                    this, settings.host, PhonePresenceService.PORT, settings.pin,
                    getSharedPreferences(CAMERA_PREFERENCES, MODE_PRIVATE)
                            .getBoolean(CAMERA_REQUESTS_ENABLED, false)
            );
            refreshSessionState();
            setStatus("Connecting in standby. You can start screen sharing separately.", true);
        } catch (RuntimeException error) {
            setStatus("Could not connect in standby: " + error.getMessage(), false);
        }
    }

    private void disconnectFromComputer() {
        if (MirrorService.isSessionActive()) {
            MirrorService.requestStop(this);
        }
        PhonePresenceService.disconnect(this);
        refreshSessionState();
        setStatus("Disconnecting from the computer.", true);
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
            pinInput.setError("Enter the six-digit PIN");
            setStatus("The pairing PIN must contain exactly six digits.", false);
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
