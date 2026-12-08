package org.camrec.directmirror;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.ComponentName;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.accessibilityservice.AccessibilityServiceInfo;
import android.view.accessibility.AccessibilityManager;
import android.media.projection.MediaProjectionManager;
import android.os.Bundle;
import android.provider.Settings;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

public final class MainActivity extends Activity {
    private static final int REQUEST_CAPTURE = 4101;

    private EditText hostInput;
    private EditText portInput;
    private EditText pinInput;
    private TextView status;
    private TextView controlsStatus;
    private Button enableControls;
    private CheckBox keepAwake;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(Color.rgb(15, 24, 31));
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setPadding(dp(24), dp(28), dp(24), dp(24));
        scroll.addView(layout);

        TextView eyebrow = new TextView(this);
        eyebrow.setText("CAM_REC  /  DIRECT CONNECTION");
        eyebrow.setTextColor(Color.rgb(81, 211, 190));
        eyebrow.setTextSize(12);
        layout.addView(eyebrow, matchWrap());

        TextView title = new TextView(this);
        title.setText("Phone mirror");
        title.setTextColor(Color.rgb(242, 247, 248));
        title.setTextSize(30);
        title.setPadding(0, dp(6), 0, dp(8));
        layout.addView(title, matchWrap());

        TextView instructions = new TextView(this);
        instructions.setText("Enter the IP, port, and PIN from adb-cam mirror. Use Tailscale IP remotely.");
        instructions.setTextColor(Color.rgb(177, 194, 201));
        instructions.setTextSize(15);
        instructions.setPadding(0, 0, 0, dp(24));
        layout.addView(instructions, matchWrap());

        Button setupGuide = new Button(this);
        setupGuide.setText("First-time setup");
        setupGuide.setOnClickListener(view -> showSetupGuide());
        styleButton(setupGuide, Color.rgb(29, 44, 56), Color.rgb(226, 238, 241));
        layout.addView(setupGuide, matchWrap());

        addSectionTitle(layout, "RECEIVER");
        android.content.SharedPreferences saved = getPreferences(MODE_PRIVATE);
        hostInput = addField(layout, "Computer IP address", saved.getString("host", ""));
        portInput = addField(layout, "Port", saved.getString("port", "28743"));
        portInput.setInputType(android.text.InputType.TYPE_CLASS_NUMBER);
        pinInput = addField(layout, "Six-digit pairing PIN", "");
        pinInput.setInputType(android.text.InputType.TYPE_CLASS_NUMBER);

        addSectionTitle(layout, "PHONE NAVIGATION");
        TextView controlsHelp = new TextView(this);
        controlsHelp.setText("Enable phone controls for taps, swipes, Back, Home, and Recents.");
        controlsHelp.setTextColor(Color.rgb(177, 194, 201));
        controlsHelp.setTextSize(14);
        controlsHelp.setPadding(0, 0, 0, dp(8));
        layout.addView(controlsHelp, matchWrap());

        controlsStatus = new TextView(this);
        controlsStatus.setTextColor(Color.rgb(177, 194, 201));
        controlsStatus.setTextSize(14);
        controlsStatus.setPadding(0, 0, 0, dp(8));
        layout.addView(controlsStatus, matchWrap());

        enableControls = new Button(this);
        enableControls.setText("Enable phone controls");
        enableControls.setOnClickListener(view -> startActivity(
            new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
        ));
        styleButton(enableControls, Color.rgb(38, 57, 65), Color.rgb(226, 238, 241));
        layout.addView(enableControls, matchWrap());

        keepAwake = new CheckBox(this);
        keepAwake.setText("Keep phone screen awake while mirroring (uses more battery)");
        keepAwake.setTextColor(Color.rgb(177, 194, 201));
        keepAwake.setButtonTintList(android.content.res.ColorStateList.valueOf(
                Color.rgb(81, 211, 190)
        ));
        keepAwake.setChecked(getPreferences(MODE_PRIVATE)
                .getBoolean("keep_awake", false));
        keepAwake.setOnCheckedChangeListener((button, checked) ->
                getPreferences(MODE_PRIVATE).edit().putBoolean("keep_awake", checked).apply());
        layout.addView(keepAwake, matchWrap());

        Button start = new Button(this);
        start.setText("Start mirroring");
        start.setOnClickListener(view -> requestScreenCapture());
        styleButton(start, Color.rgb(45, 193, 167), Color.rgb(7, 29, 32));
        LinearLayout.LayoutParams startParams = matchWrap();
        startParams.topMargin = dp(12);
        layout.addView(start, startParams);

        Button stop = new Button(this);
        stop.setText("Stop mirroring");
        stop.setOnClickListener(view -> {
            stopService(new Intent(this, MirrorService.class));
            status.setText("Mirror stopped.");
        });
        styleButton(stop, Color.rgb(38, 48, 55), Color.rgb(226, 238, 241));
        layout.addView(stop, matchWrap());

        status = new TextView(this);
        status.setText("Screen sharing requires your approval each session. The PIN is temporary and is never saved.");
        status.setTextSize(14);
        status.setTextColor(Color.rgb(177, 194, 201));
        status.setPadding(0, dp(16), 0, dp(10));
        layout.addView(status, matchWrap());

        setContentView(scroll);
        refreshControlsState();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (controlsStatus != null) {
            refreshControlsState();
        }
    }

    private void refreshControlsState() {
        boolean enabled = isPhoneControlsEnabled();
        controlsStatus.setText(enabled
                ? "Phone navigation and typing: enabled"
                : "Phone navigation and typing: disabled. Mirroring still works, but remote controls need this service.");
        controlsStatus.setTextColor(enabled
                ? Color.rgb(81, 211, 190)
                : Color.rgb(242, 190, 113));
        enableControls.setText(enabled ? "Phone controls enabled · manage" : "Enable phone controls");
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
                        "1. On your computer, run adb-cam mirror and keep it open.\n\n"
                        + "2. Enter the computer address, port, and temporary PIN shown there. "
                        + "The app remembers only the address and port; it never stores the PIN.\n\n"
                        + "3. Approve Android's screen-sharing prompt. Stop sharing any time from "
                        + "the persistent notification. Once started, the foreground session is "
                        + "designed to continue if this setup screen is closed or swiped from Recents. "
                        + "It keeps CPU and Wi-Fi active with the display locked, which uses battery. "
                        + "For long sessions, allow CAM_REC background activity/autostart and set its "
                        + "battery use to Unrestricted if your phone offers those settings.\n\n"
                        + "4. For taps, swipes, navigation, and typing, enable CAM_REC Phone controls "
                        + "in Accessibility settings. This permission allows the paired viewer to "
                        + "perform those actions and edit the focused text field when you type "
                        + "normally on the computer keyboard.\n\n"
                        + "The optional keep-awake setting can prevent the phone display from "
                        + "sleeping during a mirror session and uses extra battery.\n\n"
                        + "If the network drops, the session retries the receiver using the current PIN. "
                        + "Keep the receiver running; it will reopen the viewer when the phone reconnects. "
                        + "Android force-stop, reboot, or revoking screen sharing ends the session and "
                        + "requires starting it again with Android's approval. Close the desktop "
                        + "mirror window or tap the notification's Stop action to disconnect deliberately."
                )
                .setPositiveButton("Got it", null)
                .show();
    }

    private EditText addField(LinearLayout parent, String hint, String value) {
        EditText field = new EditText(this);
        field.setSingleLine(true);
        field.setHint(hint);
        field.setText(value);
        field.setTextColor(Color.rgb(242, 247, 248));
        field.setHintTextColor(Color.rgb(132, 151, 160));
        field.setPadding(dp(14), dp(10), dp(14), dp(10));
        field.setBackgroundTintList(android.content.res.ColorStateList.valueOf(
                Color.rgb(81, 211, 190)
        ));
        parent.addView(field, matchWrap());
        return field;
    }

    private void addSectionTitle(LinearLayout parent, String text) {
        TextView label = new TextView(this);
        label.setText(text);
        label.setTextColor(Color.rgb(81, 211, 190));
        label.setTextSize(12);
        label.setGravity(Gravity.CENTER_VERTICAL);
        label.setPadding(0, dp(10), 0, dp(4));
        parent.addView(label, matchWrap());
    }

    private void styleButton(Button button, int background, int foreground) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(background);
        shape.setCornerRadius(dp(10));
        button.setBackground(shape);
        button.setTextColor(foreground);
        button.setAllCaps(false);
        button.setTextSize(16);
        button.setPadding(dp(14), dp(12), dp(14), dp(12));
    }

    private void requestScreenCapture() {
        String host = hostInput.getText().toString().trim();
        String pin = pinInput.getText().toString().trim();
        int port;
        try {
            port = Integer.parseInt(portInput.getText().toString().trim());
        } catch (NumberFormatException error) {
            status.setText("Enter a valid port number.");
            return;
        }
        if (host.isEmpty() || pin.length() != 6 || port < 1 || port > 65535) {
            status.setText("Enter the computer IP, valid port, and six-digit PIN.");
            return;
        }
        getPreferences(MODE_PRIVATE).edit()
            .putString("host", host)
            .putString("port", Integer.toString(port))
            .apply();

        MediaProjectionManager manager =
                (MediaProjectionManager) getSystemService(Context.MEDIA_PROJECTION_SERVICE);
        startActivityForResult(manager.createScreenCaptureIntent(), REQUEST_CAPTURE);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQUEST_CAPTURE) {
            return;
        }
        if (resultCode != RESULT_OK || data == null) {
            status.setText("Screen sharing was not approved.");
            return;
        }

        Intent service = new Intent(this, MirrorService.class);
        service.putExtra(MirrorService.EXTRA_HOST, hostInput.getText().toString().trim());
        service.putExtra(MirrorService.EXTRA_PORT, Integer.parseInt(portInput.getText().toString().trim()));
        service.putExtra(MirrorService.EXTRA_PIN, pinInput.getText().toString().trim());
        service.putExtra(
                MirrorService.EXTRA_KEEP_AWAKE,
                getPreferences(MODE_PRIVATE).getBoolean("keep_awake", false)
        );
        service.putExtra(MirrorService.EXTRA_RESULT_CODE, resultCode);
        service.putExtra(MirrorService.EXTRA_RESULT_DATA, data);
        startForegroundService(service);
        status.setText("Starting mirror. Use the notification to stop sharing.");
    }

    private LinearLayout.LayoutParams matchWrap() {
        return new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
        );
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }
}