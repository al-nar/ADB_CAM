package org.camrec.directmirror;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.StatFs;
import android.provider.OpenableColumns;
import android.provider.Settings;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.File;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class AndroidToolsActivity extends Activity {
    static final String EXTRA_REVIEW_TERMINAL_APK =
            "org.camrec.directmirror.REVIEW_TERMINAL_APK";
    private static final int REQUEST_APK = 7201;
    private static final int REQUEST_SHARED_FOLDER = 7202;
    private static final int REQUEST_UNKNOWN_SOURCES = 7203;
    private static final int DARK = 0xff0a121d;
    private static final int CARD = 0xff22243a;
    private static final int TEXT = 0xffedf4f6;
    private static final int MUTED = 0xff97aebe;
    private static final int ACCENT = 0xff48dacc;
    private static final int BLUE = 0xff39aaf6;
    private static final String PREFERENCES = "android_device_tools";
    private static final String HIDDEN_PACKAGES = "hidden_app_packages";

    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private LinearLayout content;
    private TextView status;
    private Uri pendingInstallUri;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        buildUi();
        if (getIntent().getBooleanExtra(EXTRA_REVIEW_TERMINAL_APK, false)) {
            reviewTerminalApk();
        }
    }

    private void buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackground(new GradientDrawable(
                GradientDrawable.Orientation.TOP_BOTTOM,
                new int[]{0xff0a302f, 0xff0f1d30, 0xff251335}
        ));
        root.setPadding(dp(18), dp(12), dp(18), dp(10));

        TextView heading = label("AL-LINK", 22, TEXT, true);
        root.addView(heading, matchWrap());
        TextView section = label("ANDROID DEVICE TOOLS", 10, ACCENT, true);
        section.setLetterSpacing(0.13f);
        root.addView(section, matchWrap());
        TextView note = label(
                "Uses Android’s standard prompts and permissions. No ADB or shell access.",
                13, MUTED, false
        );
        note.setPadding(0, dp(5), 0, dp(12));
        root.addView(note, matchWrap());

        ScrollView scroll = new ScrollView(this);
        root.addView(scroll, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 0, 1f
        ));
        content = new LinearLayout(this);
        content.setOrientation(LinearLayout.VERTICAL);
        scroll.addView(content, new ScrollView.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));

        addSection("INSTALL & BUILD");
        addButton("Install APK from a file", this::chooseApk);
        addButton("Review APK sent from computer", this::reviewTerminalApk);
        addButton("Build latest AL-LINK on PC & install", this::downloadLatestCamRec);
        addSection("APPS");
        addButton("Search, launch, or hide apps", () -> chooseInstalledApp(false));
        addButton("Search and uninstall a user app", () -> chooseInstalledApp(true));
        addSection("FILES & SCREEN");
        addButton("Choose shared phone folder", this::chooseSharedFolder);
        addButton("Open screen sharing controls", this::openScreenControls);
        addSection("DEVICE DIAGNOSTICS");
        addButton("Show device information", this::showDiagnostics);

        status = label("Ready.", 13, MUTED, false);
        status.setTextIsSelectable(true);
        status.setPadding(dp(3), dp(12), dp(3), dp(8));
        content.addView(status, matchWrap());
        Button close = button("Done");
        close.setOnClickListener(view -> finish());
        root.addView(close, matchWrap());
        FrameLayout appFrame = new FrameLayout(this);
        appFrame.addView(root, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT
        ));
        TextView watermark = label("@al-bert", 9, MUTED, true);
        watermark.setPadding(dp(6), dp(3), dp(6), dp(3));
        watermark.setBackground(rounded(DARK));
        watermark.setAlpha(0.86f);
        FrameLayout.LayoutParams watermarkParams = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM | Gravity.END
        );
        watermarkParams.setMargins(0, 0, dp(8), dp(8));
        appFrame.addView(watermark, watermarkParams);
        setContentView(appFrame);
    }

    private GradientDrawable rounded(int fill) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(fill);
        shape.setCornerRadius(dp(15));
        shape.setStroke(dp(1), Color.rgb(64, 86, 112));
        return shape;
    }

    private void addSection(String title) {
        TextView heading = label(title, 12, ACCENT, true);
        heading.setPadding(dp(2), dp(14), dp(2), dp(5));
        heading.setLetterSpacing(0.1f);
        content.addView(heading, matchWrap());
    }

    private void addButton(String title, Runnable action) {
        Button button = button(title);
        LinearLayout.LayoutParams params = matchWrap();
        params.bottomMargin = dp(7);
        content.addView(button, params);
        button.setOnClickListener(view -> action.run());
    }

    private Button button(String title) {
        Button button = new Button(this);
        button.setText(title);
        button.setTextColor(TEXT);
        button.setAllCaps(false);
        GradientDrawable background = new GradientDrawable(
                GradientDrawable.Orientation.LEFT_RIGHT,
                new int[]{Color.rgb(48, 62, 82), Color.rgb(35, 37, 59)}
        );
        background.setCornerRadius(dp(14));
        background.setStroke(dp(1), Color.rgb(64, 86, 112));
        button.setBackground(background);
        button.setMinHeight(dp(48));
        button.setElevation(dp(2));
        return button;
    }

    private TextView label(String value, int size, int color, boolean bold) {
        TextView text = new TextView(this);
        text.setText(value);
        text.setTextSize(size);
        text.setTextColor(color);
        text.setGravity(Gravity.CENTER_VERTICAL);
        if (bold) {
            text.setTypeface(null, android.graphics.Typeface.BOLD);
        }
        return text;
    }

    private LinearLayout.LayoutParams matchWrap() {
        return new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void chooseApk() {
        Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT)
                .addCategory(Intent.CATEGORY_OPENABLE)
                .setType("*/*")
                .putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                        "application/vnd.android.package-archive",
                        "application/octet-stream"
                });
        startActivityForResult(picker, REQUEST_APK);
    }

    private void reviewTerminalApk() {
        if (!PhoneFileAccess.terminalInstallFile(this).isFile()) {
            setStatus("There is no APK waiting from the computer.");
            return;
        }
        installApk(ApkInstallProvider.terminalInstallUri(this));
    }

    private void downloadLatestCamRec() {
        ConnectionStore.Credentials connection;
        String remotePin;
        String fingerprint;
        try {
            connection = ConnectionStore.load(this);
            remotePin = ConnectionStore.loadRemotePin(this);
            ConnectionStore.RemoteDraft remoteDraft = ConnectionStore.loadRemoteDraft(this);
            fingerprint = remoteDraft.fingerprint;
            if (connection == null || remotePin == null || remotePin.isEmpty()
                    || fingerprint == null || fingerprint.isEmpty()) {
                setStatus("Connect and authorize the secure PC screen once first.");
                return;
            }
        } catch (RuntimeException error) {
            setStatus(error.getMessage());
            return;
        }
        setStatus("Downloading the latest APK from the paired PC over the pinned connection…");
        executor.execute(() -> {
            File apk = new File(getCacheDir(), "camrec-update.apk");
            try {
                PcRemoteClient.downloadCamRecApk(
                        connection.host, fingerprint, remotePin, apk
                );
                runOnUiThread(() -> installApk(ApkInstallProvider.updateUri(this)));
            } catch (Exception error) {
                runOnUiThread(() -> setStatus(PcRemoteClient.userMessage(error)));
            }
        });
    }

    private void installApk(Uri uri) {
        if (uri == null) {
            setStatus("No APK was selected.");
            return;
        }
        pendingInstallUri = uri;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                && !getPackageManager().canRequestPackageInstalls()) {
            Intent settings = new Intent(
                    Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:" + getPackageName())
            );
            startActivityForResult(settings, REQUEST_UNKNOWN_SOURCES);
            setStatus("Allow AL-LINK to request APK installs, then return here.");
            return;
        }
        launchInstaller(uri);
    }

    private void launchInstaller(Uri uri) {
        Intent install = new Intent(Intent.ACTION_VIEW)
                .setDataAndType(uri, "application/vnd.android.package-archive")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        install.setClipData(ClipData.newRawUri("APK", uri));
        try {
            startActivity(install);
            setStatus("Android opened its installer. Review and confirm the install there.");
        } catch (android.content.ActivityNotFoundException error) {
            setStatus("Android could not open a package installer for this APK.");
        }
    }

    private void chooseSharedFolder() {
        Intent picker = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
        startActivityForResult(picker, REQUEST_SHARED_FOLDER);
    }

    private void openScreenControls() {
        startActivity(new Intent(this, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP)
                .putExtra("open_tab", 1));
    }

    private void chooseInstalledApp(boolean uninstall) {
        List<ResolveInfo> apps = launcherApps();
        if (uninstall) {
            apps.removeIf(info -> (info.activityInfo.applicationInfo.flags
                    & ApplicationInfo.FLAG_SYSTEM) != 0
                    || info.activityInfo.packageName.equals(getPackageName()));
        }
        if (apps.isEmpty()) {
            setStatus(uninstall
                    ? "No uninstallable launcher apps were found."
                    : "No launchable apps were found.");
            return;
        }
        showAppPicker(apps, uninstall);
    }

    private List<ResolveInfo> launcherApps() {
        Intent query = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
        List<ResolveInfo> queried = getPackageManager().queryIntentActivities(
                query, PackageManager.MATCH_DEFAULT_ONLY
        );
        Set<String> seenPackages = new HashSet<>();
        List<ResolveInfo> apps = new ArrayList<>();
        for (ResolveInfo info : queried) {
            if (info.activityInfo != null
                    && seenPackages.add(info.activityInfo.packageName)) {
                apps.add(info);
            }
        }
        apps.sort(Comparator.comparing(
                info -> info.loadLabel(getPackageManager()).toString()
                        .toLowerCase(Locale.ROOT)
        ));
        return apps;
    }

    private void showAppPicker(List<ResolveInfo> apps, boolean uninstall) {
        LinearLayout dialogContent = new LinearLayout(this);
        dialogContent.setOrientation(LinearLayout.VERTICAL);
        int padding = dp(18);
        dialogContent.setPadding(padding, dp(8), padding, 0);

        EditText search = new EditText(this);
        search.setSingleLine(true);
        search.setHint("Search app name or package");
        dialogContent.addView(search, matchWrap());

        final boolean[] showHidden = {false};
        Button hiddenToggle = button("Show hidden apps");
        LinearLayout.LayoutParams toggleParams = matchWrap();
        toggleParams.topMargin = dp(6);
        dialogContent.addView(hiddenToggle, toggleParams);

        ScrollView appScroll = new ScrollView(this);
        LinearLayout.LayoutParams scrollParams = matchWrap();
        scrollParams.topMargin = dp(6);
        dialogContent.addView(appScroll, scrollParams);
        LinearLayout appRows = new LinearLayout(this);
        appRows.setOrientation(LinearLayout.VERTICAL);
        appScroll.addView(appRows, new ScrollView.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT
        ));

        AlertDialog dialog = new AlertDialog.Builder(this)
                .setTitle(uninstall ? "Uninstall a user app" : "Phone apps")
                .setView(dialogContent)
                .setNegativeButton("Done", null)
                .create();

        Runnable refresh = () -> renderAppRows(
                apps, uninstall, search.getText().toString(), showHidden[0],
                appRows, hiddenToggle, dialog
        );
        hiddenToggle.setOnClickListener(view -> {
            showHidden[0] = !showHidden[0];
            refresh.run();
        });
        search.addTextChangedListener(new android.text.TextWatcher() {
            @Override
            public void beforeTextChanged(CharSequence value, int start, int count, int after) {}

            @Override
            public void onTextChanged(CharSequence value, int start, int before, int count) {
                refresh.run();
            }

            @Override
            public void afterTextChanged(android.text.Editable value) {}
        });
        dialog.setOnShowListener(ignored -> refresh.run());
        dialog.show();
    }

    private void renderAppRows(
            List<ResolveInfo> apps,
            boolean uninstall,
            String filter,
            boolean showHidden,
            LinearLayout rows,
            Button hiddenToggle,
            AlertDialog dialog
    ) {
        rows.removeAllViews();
        hiddenToggle.setText(showHidden ? "Hide hidden apps" : "Show hidden apps");
        Set<String> hiddenPackages = getHiddenPackages();
        String normalizedFilter = filter.trim().toLowerCase(Locale.ROOT);
        int matchingCount = 0;
        for (ResolveInfo info : apps) {
            String packageName = info.activityInfo.packageName;
            boolean hidden = hiddenPackages.contains(packageName);
            if (hidden != showHidden) {
                continue;
            }
            String appName = info.loadLabel(getPackageManager()).toString();
            if (!normalizedFilter.isEmpty()
                    && !appName.toLowerCase(Locale.ROOT).contains(normalizedFilter)
                    && !packageName.toLowerCase(Locale.ROOT).contains(normalizedFilter)) {
                continue;
            }
            matchingCount++;
            LinearLayout row = new LinearLayout(this);
            row.setOrientation(LinearLayout.HORIZONTAL);
            row.setGravity(Gravity.CENTER_VERTICAL);
            LinearLayout.LayoutParams rowParams = matchWrap();
            rowParams.topMargin = dp(3);
            rows.addView(row, rowParams);

            Button appButton = button(appName + "\n" + packageName);
            appButton.setGravity(Gravity.CENTER_VERTICAL | Gravity.START);
            row.addView(appButton, new LinearLayout.LayoutParams(0, dp(54), 1f));
            appButton.setOnClickListener(view -> {
                dialog.dismiss();
                if (uninstall) {
                    confirmUninstall(packageName, appName);
                } else {
                    launchApp(info);
                }
            });

            Button hideButton = button(hidden ? "Show" : "Hide");
            LinearLayout.LayoutParams hideParams =
                    new LinearLayout.LayoutParams(dp(76), dp(54));
            hideParams.leftMargin = dp(5);
            row.addView(hideButton, hideParams);
            hideButton.setOnClickListener(view -> {
                setAppHidden(packageName, !hidden);
                refreshAppRowsAfterHide(
                        apps, uninstall, filter, showHidden, rows, hiddenToggle, dialog
                );
            });
        }
        if (matchingCount == 0) {
            TextView empty = label(
                    normalizedFilter.isEmpty()
                            ? showHidden ? "No hidden apps." : "No matching apps."
                            : "No apps match this search.",
                    14, MUTED, false
            );
            empty.setPadding(dp(4), dp(16), dp(4), dp(16));
            rows.addView(empty, matchWrap());
        }
    }

    private void refreshAppRowsAfterHide(
            List<ResolveInfo> apps,
            boolean uninstall,
            String filter,
            boolean showHidden,
            LinearLayout rows,
            Button hiddenToggle,
            AlertDialog dialog
    ) {
        setStatus(showHidden ? "App restored to the AL-LINK list."
                : "App hidden from the AL-LINK list.");
        renderAppRows(
                apps, uninstall, filter, showHidden, rows, hiddenToggle, dialog
        );
    }

    private Set<String> getHiddenPackages() {
        return new HashSet<>(getSharedPreferences(PREFERENCES, MODE_PRIVATE)
                .getStringSet(HIDDEN_PACKAGES, java.util.Collections.emptySet()));
    }

    private void setAppHidden(String packageName, boolean hidden) {
        Set<String> hiddenPackages = getHiddenPackages();
        if (hidden) {
            hiddenPackages.add(packageName);
        } else {
            hiddenPackages.remove(packageName);
        }
        if (!getSharedPreferences(PREFERENCES, MODE_PRIVATE).edit()
                .putStringSet(HIDDEN_PACKAGES, hiddenPackages).commit()) {
            setStatus("Could not save the hidden-app setting.");
        }
    }

    private void launchApp(ResolveInfo info) {
        Intent launch = new Intent(Intent.ACTION_MAIN)
                .addCategory(Intent.CATEGORY_LAUNCHER)
                .setClassName(info.activityInfo.packageName, info.activityInfo.name)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        try {
            startActivity(launch);
            setStatus("Opened " + info.loadLabel(getPackageManager()) + ".");
        } catch (RuntimeException error) {
            setStatus("Android could not open that app: " + error.getMessage());
        }
    }

    private void confirmUninstall(String packageName, String label) {
        new AlertDialog.Builder(this)
                .setTitle("Uninstall " + label + "?")
                .setMessage("Android will ask you to confirm. System apps are not listed.")
                .setNegativeButton("Cancel", null)
                .setPositiveButton("Continue", (dialog, which) -> {
                    Intent uninstall = new Intent(
                            Intent.ACTION_DELETE, Uri.parse("package:" + packageName)
                    );
                    try {
                        startActivity(uninstall);
                    } catch (RuntimeException error) {
                        setStatus("Android could not open the uninstall confirmation.");
                    }
                })
                .show();
    }

    private void showDiagnostics() {
        StatFs storage = new StatFs(Environment.getDataDirectory().getPath());
        long available = storage.getAvailableBytes();
        long total = storage.getTotalBytes();
        android.app.ActivityManager.MemoryInfo memory =
                new android.app.ActivityManager.MemoryInfo();
        android.app.ActivityManager activityManager =
                getSystemService(android.app.ActivityManager.class);
        if (activityManager != null) {
            activityManager.getMemoryInfo(memory);
        }
        android.content.Intent battery = registerReceiver(
                null, new android.content.IntentFilter(Intent.ACTION_BATTERY_CHANGED)
        );
        String batteryStatus = battery == null ? "unknown"
                : battery.getIntExtra("level", -1) + "%";
        String appVersion;
        try {
            appVersion = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (PackageManager.NameNotFoundException error) {
            appVersion = "unknown";
        }
        String details = "Device: " + Build.MANUFACTURER + " " + Build.MODEL
                + "\nAndroid: " + Build.VERSION.RELEASE + " (API " + Build.VERSION.SDK_INT + ")"
                + "\nAL-LINK: " + appVersion
                + "\nStorage available: " + android.text.format.Formatter.formatFileSize(this, available)
                + " of " + android.text.format.Formatter.formatFileSize(this, total)
                + "\nMemory available: " + android.text.format.Formatter.formatFileSize(
                        this, memory.availMem)
                + "\nBattery: " + batteryStatus
                + "\nADB/shell access: not used";
        setStatus(details);
    }

    private void setStatus(String message) {
        if (status != null) {
            status.setText(message == null || message.isEmpty()
                    ? "The operation did not return a status." : message);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQUEST_UNKNOWN_SOURCES && pendingInstallUri != null) {
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O
                    || getPackageManager().canRequestPackageInstalls()) {
                launchInstaller(pendingInstallUri);
            } else {
                setStatus("Install permission is still disabled.");
            }
            return;
        }
        if (resultCode != RESULT_OK) {
            if (requestCode == REQUEST_APK) {
                setStatus("APK selection canceled.");
            } else if (requestCode == REQUEST_SHARED_FOLDER) {
                setStatus("Folder selection canceled.");
            }
            return;
        }
        if (requestCode == REQUEST_APK && data != null) {
            Uri uri = data.getData();
            if (uri != null && isApkName(uri)) {
                installApk(uri);
            } else {
                setStatus("Choose a file whose name ends in .apk.");
            }
        } else if (requestCode == REQUEST_SHARED_FOLDER && data != null) {
            Uri tree = data.getData();
            if (tree != null) {
                try {
                    getContentResolver().takePersistableUriPermission(
                            tree, Intent.FLAG_GRANT_READ_URI_PERMISSION
                                    | Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                    );
                    PhoneFileAccess.saveFolderAccess(this, tree);
                    setStatus("Shared folder permission saved.");
                } catch (RuntimeException error) {
                    setStatus("Could not save folder access: " + error.getMessage());
                }
            }
        }
    }

    private boolean isApkName(Uri uri) {
        try (android.database.Cursor cursor = getContentResolver().query(
                uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null
        )) {
            if (cursor != null && cursor.moveToFirst()) {
                String name = cursor.getString(0);
                return name != null && name.toLowerCase().endsWith(".apk");
            }
        } catch (RuntimeException error) {
            setStatus("Could not inspect the selected file: " + error.getMessage());
        }
        return false;
    }

    @Override
    protected void onDestroy() {
        executor.shutdownNow();
        super.onDestroy();
    }
}
