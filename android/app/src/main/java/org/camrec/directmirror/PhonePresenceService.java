package org.camrec.directmirror;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.IBinder;
import android.util.Base64;
import android.util.Log;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;

public final class PhonePresenceService extends Service {
    private static final String TAG = "CamRecPresence";
    private static final String CHANNEL_ID = "phone_presence";
    private static final int NOTIFICATION_ID = 4103;
    private static final String ACTION_CONNECT = "org.camrec.directmirror.PRESENCE_CONNECT";
    private static final String ACTION_DISCONNECT = "org.camrec.directmirror.PRESENCE_DISCONNECT";
    static final int PORT = 28745;
    private static final long HEARTBEAT_INTERVAL_MS = 5000;
    private static final long RECONNECT_DELAY_MS = 2000;
    private static final long MAX_RECONNECT_DELAY_MS = 15000;
    private static volatile boolean connected;
    private static volatile String status = "Not connected to a computer.";

    static boolean isConnected() {
        return connected;
    }

    static boolean isRunning() {
        return currentService != null && currentService.running;
    }

    static String getStatus() {
        return status;
    }

    static void start(Context context, String host, int port, String pin) {
        Intent intent = new Intent(context, PhonePresenceService.class)
                .setAction(ACTION_CONNECT)
                .putExtra("host", host)
                .putExtra("port", port)
                .putExtra("pin", pin);
        context.startForegroundService(intent);
    }

    static void disconnect(Context context) {
        Intent intent = new Intent(context, PhonePresenceService.class)
                .setAction(ACTION_DISCONNECT);
        context.startService(intent);
    }

    private volatile boolean running;
    private volatile Socket socket;
    private String host;
    private String pin;
    private int port;
    private Thread connectionThread;
    private static volatile PhonePresenceService currentService;

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        currentService = this;
        if (intent != null && ACTION_DISCONNECT.equals(intent.getAction())) {
            MirrorService.requestStop(this);
            running = false;
            closeSocket();
            connected = false;
            status = "Disconnected from computer.";
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        if (intent == null || !ACTION_CONNECT.equals(intent.getAction())) {
            stopSelf(startId);
            return START_NOT_STICKY;
        }

        host = intent.getStringExtra("host");
        port = intent.getIntExtra("port", PORT);
        pin = intent.getStringExtra("pin");
        if (host == null || pin == null || !pin.matches("[0-9]{6}")
                || port < 1 || port > 65535) {
            status = "Invalid computer address, port, or pairing PIN.";
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        if (running) {
            return START_NOT_STICKY;
        }

        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(
                        NOTIFICATION_ID,
                        buildNotification("Connecting to " + host + ":" + port),
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE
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
        status = "Connecting to " + host + ":" + port + "…";
        connectionThread = new Thread(this::connectLoop, "phone-presence");
        connectionThread.start();
        return START_NOT_STICKY;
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
                .setContentTitle("CAM_REC connected mode")
                .setContentText(message)
                .setOngoing(true)
                .setContentIntent(contentPending)
                .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Disconnect", disconnectPending)
                .build();
    }

    private void connectLoop() {
        long delay = RECONNECT_DELAY_MS;
        while (running) {
            boolean pairingRejected = false;
            try (Socket connection = new Socket()) {
                socket = connection;
                connection.connect(new InetSocketAddress(host, port), 10000);
                connection.setSoTimeout((int) (HEARTBEAT_INTERVAL_MS * 3));
                connection.setTcpNoDelay(true);
                OutputStream output = connection.getOutputStream();
                String model = Base64.encodeToString(
                        Build.MODEL.getBytes(StandardCharsets.UTF_8), Base64.NO_WRAP
                );
                output.write(("CAMREC-PRESENCE/1 " + pin + " " + model + "\n")
                        .getBytes(StandardCharsets.US_ASCII));
                output.flush();
                BufferedReader reader = new BufferedReader(
                        new InputStreamReader(connection.getInputStream(), StandardCharsets.US_ASCII)
                );
                String pairingResponse = reader.readLine();
                if (!"OK".equals(pairingResponse)) {
                    pairingRejected = true;
                    status = pairingResponse == null
                            ? "Computer closed the standby connection during pairing."
                            : "Pairing rejected (" + pairingResponse
                                    + "). Check the PIN and receiver.";
                    throw new IOException(status);
                }
                delay = RECONNECT_DELAY_MS;
                connected = true;
                status = "Connected to " + host + " · mirroring is off.";
                publishStatus(status);
                while (running && !connection.isClosed()) {
                    output.write("PING\n".getBytes(StandardCharsets.US_ASCII));
                    output.flush();
                    String response = reader.readLine();
                    if (!"PONG".equals(response)) {
                        throw new IOException("The computer stopped responding.");
                    }
                    try {
                        Thread.sleep(HEARTBEAT_INTERVAL_MS);
                    } catch (InterruptedException error) {
                        Thread.currentThread().interrupt();
                        running = false;
                    }
                }
            } catch (SocketTimeoutException error) {
                status = "Computer connection timed out; reconnecting…";
                Log.w(TAG, status, error);
            } catch (IOException error) {
                if (running) {
                    if (!pairingRejected) {
                        status = "Computer unavailable; reconnecting…";
                    }
                    Log.w(TAG, status + " " + error.getMessage());
                }
            } finally {
                connected = false;
                socket = null;
            }
            if (running) {
                publishStatus(status);
                try {
                    Thread.sleep(delay);
                } catch (InterruptedException error) {
                    Thread.currentThread().interrupt();
                    running = false;
                }
                delay = Math.min(MAX_RECONNECT_DELAY_MS, delay * 2);
            }
        }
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
        running = false;
        connected = false;
        if (currentService == this) {
            currentService = null;
        }
        closeSocket();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
