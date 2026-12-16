package org.camrec.directmirror;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.util.Base64;
import android.util.Log;

import org.json.JSONObject;
import org.json.JSONException;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.atomic.AtomicBoolean;

public final class PhonePresenceService extends Service {
    private static final String TAG = "CamRecPresence";
    private static final String CHANNEL_ID = "phone_presence";
    private static final int NOTIFICATION_ID = 4103;
    private static final String ACTION_CONNECT = "org.camrec.directmirror.PRESENCE_CONNECT";
    private static final String ACTION_DISCONNECT = "org.camrec.directmirror.PRESENCE_DISCONNECT";
    private static final String ACTION_FORGET = "org.camrec.directmirror.PRESENCE_FORGET";
    private static final String ACTION_CAMERA_CONFIG = "org.camrec.directmirror.CAMERA_CONFIG";
    static final String ACTION_MANUAL_DISCONNECT =
            "org.camrec.directmirror.MANUAL_DISCONNECT";
    static final int PORT = 28745;
    private static final long HEARTBEAT_INTERVAL_MS = 5000;
    private static final long RECONNECT_DELAY_MS = 2000;
    private static final long MAX_RECONNECT_DELAY_MS = 15000;
    private static final ExecutorService PHONE_MESSAGE_EXECUTOR =
            Executors.newSingleThreadExecutor(runnable -> {
                Thread thread = new Thread(runnable, "camrec-phone-messages");
                thread.setDaemon(true);
                return thread;
            });
    private static volatile boolean connected;
    private static volatile String status = "Not connected to a computer.";

    static boolean isConnected() {
        return connected;
    }

    private void handleFileRequest(String requestId, String encodedRequest) {
        if (!requestId.matches("[0-9a-f]{32}")
                || encodedRequest.length() > 90000) {
            sendFileResponse(requestId, errorResponse("Invalid file request."));
            return;
        }
        if (!fileOperationActive.compareAndSet(false, true)) {
            sendFileResponse(requestId, errorResponse("Another file operation is still running."));
            return;
        }
        Thread operation = new Thread(() -> {
            try {
                byte[] requestBytes = Base64.decode(encodedRequest, Base64.DEFAULT);
                JSONObject request = new JSONObject(
                        new String(requestBytes, StandardCharsets.UTF_8)
                );
                String action = request.optString("operation", "");
                if ("upload".equals(action) || "download".equals(action)
                        || "install-apk".equals(action)) {
                    PhoneFileAccess.Transfer transfer =
                            PhoneFileAccess.prepareTransfer(this, request, requestId);
                    sendFileResponse(requestId, transfer.readyResponse());
                    PhoneFileAccess.transfer(this, transfer);
                    if (transfer.isInstallApk()) {
                        notifyInstallApkReady(transfer.name);
                    }
                    sendFileResponse(requestId, new JSONObject().put("ok", true));
                } else {
                    sendFileResponse(requestId, PhoneFileAccess.execute(this, request));
                }
            } catch (Exception error) {
                Log.w(TAG, "AL-LINK file operation failed.", error);
                sendFileResponse(requestId, errorResponse(error.getMessage()));
            } finally {
                fileOperationActive.set(false);
            }
        }, "camrec-phone-files");
        operation.start();
    }

    private JSONObject errorResponse(String message) {
        String safeMessage = message == null || message.trim().isEmpty()
                ? "Phone file operation failed." : message;
        JSONObject response = new JSONObject();
        try {
            response.put("ok", false);
            response.put("error", safeMessage);
            return response;
        } catch (JSONException error) {
            throw new IllegalStateException("Could not encode a file-operation error.", error);
        }
    }

    private void sendFileResponse(String requestId, JSONObject response) {
        OutputStream output = activeOutput;
        if (output == null) {
            return;
        }
        try {
            String encoded = Base64.encodeToString(
                    response.toString().getBytes(StandardCharsets.UTF_8), Base64.NO_WRAP
            );
            synchronized (output) {
                output.write(("FILE_RESPONSE " + requestId + " " + encoded + "\n")
                        .getBytes(StandardCharsets.US_ASCII));
                output.flush();
            }
        } catch (IOException error) {
            Log.w(TAG, "Could not return a phone file operation result.", error);
        }
    }

    private void handleCameraRequest(String command) {
        String[] parts = command.split(" ", -1);
        String requestToken = parts.length == 4 ? parts[3] : "0";
        if (parts.length != 4 || !parts[2].matches("[0-9]{1,5}")
                || !parts[3].matches("[0-9a-f]{32}")) {
            sendCameraStatus(requestToken, "ERROR invalid camera request");
            return;
        }
        int cameraPort;
        try {
            cameraPort = Integer.parseInt(parts[2]);
        } catch (NumberFormatException error) {
            sendCameraStatus(requestToken, "ERROR invalid camera port");
            return;
        }
        SharedPreferences preferences = getSharedPreferences(
                MainActivity.CAMERA_PREFERENCES, MODE_PRIVATE
        );
        boolean enabled = cameraRequestsEnabled
                && preferences.getBoolean(MainActivity.CAMERA_REQUESTS_ENABLED, false)
                && checkSelfPermission(android.Manifest.permission.CAMERA)
                == android.content.pm.PackageManager.PERMISSION_GRANTED;
        if (!enabled) {
            sendCameraStatus(requestToken,
                    "ERROR enable camera requests and grant Camera permission in AL-LINK");
            return;
        }
        try {
            CameraStreamService.start(this, parts[1], cameraPort, requestToken);
            sendCameraStatus(requestToken, "STARTING");
        } catch (RuntimeException error) {
            sendCameraStatus(requestToken, "ERROR " + error.getMessage());
            Log.e(TAG, "Could not start the phone camera stream.", error);
        }
    }

    static boolean isRunning() {
        return currentService != null && currentService.running;
    }

    static boolean sendRecorderAction(String action) {
        if (action == null
                || !action.matches(
                        "start_phone_circle|start_phone_fullscreen|start_pc_circle|"
                                + "start_pc_fullscreen|start_none|stop_save|stop_discard|"
                                + "pause|rotate|switch|layout|zoom_in|zoom_out|zoom_reset"
                )) {
            return false;
        }
        PhonePresenceService service = currentService;
        OutputStream output = service == null ? null : service.activeOutput;
        if (output == null || !connected) {
            return false;
        }
        return queuePhoneMessage(output, "RECORDER_ACTION " + action);
    }

    static String getStatus() {
        return status;
    }

    static void start(Context context, String host, String pin, boolean cameraEnabled) {
        Intent intent = new Intent(context, PhonePresenceService.class)
                .setAction(ACTION_CONNECT)
                .putExtra("host", host)
                .putExtra("pin", pin)
                .putExtra("camera_enabled", cameraEnabled);
        context.startForegroundService(intent);
    }

    static void sendCameraStatus(String message) {
        sendCameraStatus("0", message);
    }

    static void sendCameraStatus(String token, String message) {
        PhonePresenceService service = currentService;
        OutputStream output = service == null ? null : service.activeOutput;
        if (output == null) {
            return;
        }
        String safeMessage = message.replaceAll("[\\r\\n]", " ");
        if (safeMessage.length() > 180) {
            safeMessage = safeMessage.substring(0, 180);
        }
        queuePhoneMessage(output, "CAMERA_STATUS " + token + " " + safeMessage);
    }

    private static boolean queuePhoneMessage(OutputStream output, String message) {
        try {
            PHONE_MESSAGE_EXECUTOR.execute(() -> {
                try {
                    synchronized (output) {
                        output.write((message + "\n").getBytes(StandardCharsets.US_ASCII));
                        output.flush();
                    }
                } catch (IOException error) {
                    Log.w(TAG, "Could not send a message to the computer.", error);
                }
            });
            return true;
        } catch (RejectedExecutionException error) {
            Log.e(TAG, "Could not queue a message for the computer.", error);
            return false;
        }
    }

    static void disconnect(Context context) {
        Intent intent = new Intent(context, PhonePresenceService.class)
                .setAction(ACTION_DISCONNECT);
        context.startService(intent);
    }

    static void forget(Context context) {
        Intent intent = new Intent(context, PhonePresenceService.class)
                .setAction(ACTION_FORGET);
        context.startService(intent);
    }

    static void updateCameraAccess(Context context, boolean enabled) {
        PhonePresenceService service = currentService;
        if (service == null || !service.running) {
            return;
        }
        Intent intent = new Intent(context, PhonePresenceService.class)
                .setAction(ACTION_CAMERA_CONFIG)
                .putExtra("camera_enabled", enabled);
        context.startService(intent);
    }

    private volatile boolean running;
    private volatile Socket socket;
    private String host;
    private String pin;
    private boolean cameraRequestsEnabled;
    private volatile OutputStream activeOutput;
    private final AtomicBoolean fileOperationActive = new AtomicBoolean();
    private Thread connectionThread;
    private volatile long connectionGeneration;
    private static volatile PhonePresenceService currentService;

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        currentService = this;
        if (intent != null && ACTION_CAMERA_CONFIG.equals(intent.getAction())) {
            cameraRequestsEnabled = intent.getBooleanExtra("camera_enabled", false);
            if (!cameraRequestsEnabled) {
                stopService(new Intent(this, CameraStreamService.class));
            }
            if (running) {
                try {
                    startForeground(
                            NOTIFICATION_ID,
                            buildNotification(cameraRequestsEnabled
                                    ? "Connected; desktop camera requests enabled"
                                    : "Connected in standby"),
                            foregroundServiceTypes()
                    );
                } catch (RuntimeException error) {
                    status = "Could not update camera access: " + error.getMessage();
                    Log.e(TAG, status, error);
                    sendCameraStatus("ERROR " + status);
                }
            }
            return START_STICKY;
        }
        if (intent != null && (ACTION_DISCONNECT.equals(intent.getAction())
                || ACTION_FORGET.equals(intent.getAction()))) {
            boolean forgetRequested = ACTION_FORGET.equals(intent.getAction());
            RuntimeException clearFailure = null;
            if (forgetRequested) {
                try {
                    ConnectionStore.clearPhoneConnection(this);
                } catch (RuntimeException error) {
                    clearFailure = error;
                    Log.e(TAG, "Could not clear saved phone pairing data.", error);
                }
            }
            stopService(new Intent(this, CameraStreamService.class));
            MirrorService.requestStop(this);
            connectionGeneration++;
            running = false;
            closeSocket();
            connected = false;
            status = !forgetRequested
                    ? "Disconnected. Saved pairing kept for reconnect."
                    : clearFailure == null
                            ? "Disconnected. Saved phone pairing forgotten."
                            : "Disconnected, but saved pairing could not be forgotten.";
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf(startId);
            sendBroadcast(new Intent(ACTION_MANUAL_DISCONNECT)
                    .setPackage(getPackageName())
                    .putExtra("forget_requested", forgetRequested)
                    .putExtra("saved_data_cleared", forgetRequested && clearFailure == null));
            return START_NOT_STICKY;
        }
        if (intent == null) {
            try {
                ConnectionStore.Credentials credentials = ConnectionStore.load(this);
                if (credentials == null) {
                    stopSelf(startId);
                    return START_NOT_STICKY;
                }
                host = credentials.host;
                pin = credentials.pin;
                cameraRequestsEnabled = getSharedPreferences(
                        MainActivity.CAMERA_PREFERENCES, MODE_PRIVATE
                ).getBoolean(MainActivity.CAMERA_REQUESTS_ENABLED, false);
            } catch (RuntimeException error) {
                status = "Saved PC connection could not be restored: " + error.getMessage();
                Log.e(TAG, status, error);
                stopSelf(startId);
                return START_NOT_STICKY;
            }
        } else if (!ACTION_CONNECT.equals(intent.getAction())) {
            stopSelf(startId);
            return START_NOT_STICKY;
        } else {
            String nextHost = intent.getStringExtra("host");
            String nextPin = intent.getStringExtra("pin");
            boolean switchingComputer = running
                    && (!java.util.Objects.equals(host, nextHost)
                    || !java.util.Objects.equals(pin, nextPin));
            if (running && !switchingComputer) {
                return START_STICKY;
            }
            if (switchingComputer) {
                connectionGeneration++;
                running = false;
                connected = false;
                closeSocket();
            }
            host = nextHost;
            pin = nextPin;
            cameraRequestsEnabled = intent.getBooleanExtra("camera_enabled", false);
        }

        if (host == null || pin == null || !pin.matches("[0-9]{6}")
                || host.trim().isEmpty()) {
            status = "Invalid computer address or pairing PIN.";
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(
                        NOTIFICATION_ID,
                        buildNotification("Connecting to " + host + ":" + PORT),
                        foregroundServiceTypes()
                );
            } else {
                startForeground(NOTIFICATION_ID, buildNotification("Connecting to computer"));
            }

        } catch (RuntimeException error) {
            status = "Could not keep the computer connection active: " + error.getMessage();
            Log.e(TAG, status, error);
            stopSelf(startId);
            return START_NOT_STICKY;
        }

        running = true;
        connected = false;
        status = "Connecting to " + host + ":" + PORT + "…";
        long generation = ++connectionGeneration;
        String connectionHost = host;
        String connectionPin = pin;
        connectionThread = new Thread(
                () -> connectLoop(generation, connectionHost, connectionPin),
                "phone-presence"
        );
        connectionThread.start();
        return START_STICKY;
    }

    private int foregroundServiceTypes() {
        int serviceTypes = ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && cameraRequestsEnabled
                && checkSelfPermission(android.Manifest.permission.CAMERA)
                == android.content.pm.PackageManager.PERMISSION_GRANTED) {
            serviceTypes |= ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA;
        }
        return serviceTypes;
    }

    private Notification buildNotification(String message) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(new NotificationChannel(
                    CHANNEL_ID, "Computer connection", NotificationManager.IMPORTANCE_LOW
            ));
        }
        Intent disconnect = new Intent(this, PhonePresenceService.class)
                .setAction(ACTION_DISCONNECT);
        PendingIntent disconnectPending = PendingIntent.getService(
                this, 2, disconnect,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
        Intent openApp = new Intent(this, MainActivity.class);
        PendingIntent contentPending = PendingIntent.getActivity(
                this, 3, openApp,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
        Notification.Builder builder = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(this, CHANNEL_ID)
                : new Notification.Builder(this);
        return builder
                .setSmallIcon(android.R.drawable.ic_menu_view)
                .setContentTitle("AL-LINK connected mode")
                .setContentText(message)
                .setOngoing(true)
                .setContentIntent(contentPending)
                .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Disconnect", disconnectPending)
                .build();
    }

    private void notifyInstallApkReady(String name) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        String channelId = "apk_install_requests";
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(new NotificationChannel(
                    channelId, "APK install requests", NotificationManager.IMPORTANCE_DEFAULT
            ));
        }
        Intent review = new Intent(this, AndroidToolsActivity.class)
                .putExtra(AndroidToolsActivity.EXTRA_REVIEW_TERMINAL_APK, true);
        PendingIntent reviewPending = PendingIntent.getActivity(
                this, 4104, review,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
        Notification.Builder builder = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(this, channelId)
                : new Notification.Builder(this);
        try {
            manager.notify(4104, builder
                    .setSmallIcon(android.R.drawable.stat_sys_download_done)
                    .setContentTitle("APK ready to install")
                    .setContentText(name + " is ready. Tap to review and install.")
                    .setAutoCancel(true)
                    .setContentIntent(reviewPending)
                    .build());
        } catch (SecurityException error) {
            Log.w(TAG, "APK is ready, but Android blocked the install notification.", error);
        }
    }

    private void connectLoop(long generation, String connectionHost, String connectionPin) {
        long delay = RECONNECT_DELAY_MS;
        while (isCurrentConnection(generation)) {
            boolean pairingRejected = false;
            try (Socket connection = new Socket()) {
                if (!isCurrentConnection(generation)) {
                    continue;
                }
                socket = connection;
                if (!isCurrentConnection(generation)) {
                    continue;
                }
                connection.connect(new InetSocketAddress(connectionHost, PORT), 10000);
                connection.setSoTimeout((int) (HEARTBEAT_INTERVAL_MS * 3));
                connection.setTcpNoDelay(true);
                OutputStream output = connection.getOutputStream();
                if (!isCurrentConnection(generation)) {
                    continue;
                }
                activeOutput = output;
                String model = Base64.encodeToString(
                        Build.MODEL.getBytes(StandardCharsets.UTF_8), Base64.NO_WRAP
                );
                output.write(("CAMREC-PRESENCE/1 " + connectionPin + " " + model + "\n")
                        .getBytes(StandardCharsets.US_ASCII));
                output.flush();
                BufferedReader reader = new BufferedReader(
                        new InputStreamReader(connection.getInputStream(), StandardCharsets.US_ASCII)
                );
                String pairingResponse = reader.readLine();
                if (!isCurrentConnection(generation)) {
                    continue;
                }
                if (!"OK".equals(pairingResponse)) {
                    pairingRejected = true;
                    status = pairingResponse == null
                            ? "Computer closed the standby connection during pairing."
                            : "Pairing rejected (" + pairingResponse
                                    + "). Check the PIN and receiver.";
                    throw new IOException(status);
                }
                if (!isCurrentConnection(generation)) {
                    continue;
                }
                delay = RECONNECT_DELAY_MS;
                connected = true;
                status = "Connected to " + connectionHost + " · mirroring is off.";
                publishStatus(status);
                while (isCurrentConnection(generation) && !connection.isClosed()) {
                    synchronized (output) {
                        output.write("PING\n".getBytes(StandardCharsets.US_ASCII));
                        output.flush();
                    }
                    String response = reader.readLine();
                    if (response != null && response.startsWith("CAMERA_REQUEST ")) {
                        handleCameraRequest(response);
                        continue;
                    }
                    if ("CAMERA_TOGGLE".equals(response)) {
                        CameraStreamService.requestFacingToggle();
                        continue;
                    }
                    if (response != null && response.startsWith("FILE_REQUEST ")) {
                        String[] parts = response.split(" ", 3);
                        if (parts.length == 3) {
                            handleFileRequest(parts[1], parts[2]);
                        } else {
                            sendFileResponse("0", errorResponse("Invalid file request."));
                        }
                        continue;
                    }
                    if (!"PONG".equals(response)) {
                        throw new IOException("The computer stopped responding.");
                    }
                    try {
                        Thread.sleep(HEARTBEAT_INTERVAL_MS);
                    } catch (InterruptedException error) {
                        Thread.currentThread().interrupt();
                        if (isCurrentConnection(generation)) {
                            running = false;
                        }
                    }
                }
            } catch (SocketTimeoutException error) {
                if (isCurrentConnection(generation)) {
                    status = "Computer connection timed out; reconnecting…";
                    Log.w(TAG, status, error);
                }
            } catch (IOException error) {
                if (isCurrentConnection(generation)) {
                    if (!pairingRejected) {
                        status = "Computer unavailable; reconnecting…";
                    }
                    Log.w(TAG, status + " " + error.getMessage());
                }
            } finally {
                if (isCurrentConnection(generation)) {
                    connected = false;
                    socket = null;
                    activeOutput = null;
                }
            }
            if (isCurrentConnection(generation)) {
                publishStatus(status);
                try {
                    Thread.sleep(delay);
                } catch (InterruptedException error) {
                    Thread.currentThread().interrupt();
                    if (isCurrentConnection(generation)) {
                        running = false;
                    }
                }
                delay = Math.min(MAX_RECONNECT_DELAY_MS, delay * 2);
            }
        }
    }

    private boolean isCurrentConnection(long generation) {
        return running && connectionGeneration == generation;
    }

    private void publishStatus(String message) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.notify(NOTIFICATION_ID, buildNotification(message));
    }

    private void closeSocket() {
        Socket active = socket;
        socket = null;
        if (active != null) {
            try {
                active.close();
            } catch (IOException error) {
                Log.w(TAG, "Could not close the computer presence connection.", error);
            }
        }
        Thread activeThread = connectionThread;
        if (activeThread != null) {
            activeThread.interrupt();
        }
    }

    @Override
    public void onDestroy() {
        connectionGeneration++;
        running = false;
        connected = false;
        if (currentService == this) {
            currentService = null;
        }
        closeSocket();
        stopService(new Intent(this, CameraStreamService.class));
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
