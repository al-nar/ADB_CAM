package org.camrec.directmirror;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.Build;
import android.os.IBinder;
import android.util.Log;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;

public final class PhoneAudioService extends Service {
    private static final String TAG = "CamRecPhoneAudio";
    private static final String CHANNEL_ID = "phone_microphone";
    private static final int NOTIFICATION_ID = 4110;
    private static final int PC_AUDIO_PORT = 28750;
    private static final String ACTION_START = "org.camrec.directmirror.PHONE_AUDIO_START";
    private static final String ACTION_STOP = "org.camrec.directmirror.PHONE_AUDIO_STOP";
    private volatile boolean running;
    private volatile Socket socket;
    private Thread audioThread;
    private static volatile PhoneAudioService currentService;

    static boolean isRunning() {
        PhoneAudioService service = currentService;
        return service != null && service.running;
    }

    static void start(Context context, String host, String pin) {
        Intent intent = new Intent(context, PhoneAudioService.class)
                .setAction(ACTION_START)
                .putExtra("host", host)
                .putExtra("pin", pin);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            context.startForegroundService(intent);
        } else {
            context.startService(intent);
        }
    }

    static void stop(Context context) {
        context.startService(new Intent(context, PhoneAudioService.class).setAction(ACTION_STOP));
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            stopAudio();
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        if (intent == null || !ACTION_START.equals(intent.getAction())) {
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        String host = intent.getStringExtra("host");
        String pin = intent.getStringExtra("pin");
        if (host == null || host.trim().isEmpty() || pin == null || !pin.matches("[0-9]{6}")) {
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        if (running) {
            return START_NOT_STICKY;
        }
        if (checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)
                != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(
                        NOTIFICATION_ID,
                        buildNotification("Waiting for the PC recorder"),
                        ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
                );
            } else {
                startForeground(NOTIFICATION_ID, buildNotification("Waiting for the PC recorder"));
            }
        } catch (RuntimeException error) {
            Log.e(TAG, "Could not start the phone microphone notification.", error);
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        running = true;
        currentService = this;
        audioThread = new Thread(() -> streamMicrophone(host.trim(), pin), "camrec-phone-audio");
        audioThread.start();
        return START_NOT_STICKY;
    }

    private void streamMicrophone(String host, String pin) {
        int minimumBuffer;
        try {
            minimumBuffer = AudioRecord.getMinBufferSize(
                    16_000,
                    AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT
            );
        } catch (IllegalArgumentException error) {
            updateNotification("Phone microphone is unavailable");
            stopAudio();
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf();
            return;
        }
        if (minimumBuffer <= 0) {
            updateNotification("Phone microphone is unavailable");
            stopAudio();
            stopForeground(STOP_FOREGROUND_REMOVE);
            stopSelf();
            return;
        }
        byte[] audio = new byte[Math.max(minimumBuffer, 4096)];
        while (running) {
            AudioRecord recorder = null;
            try (Socket connection = new Socket()) {
                socket = connection;
                connection.connect(new InetSocketAddress(host, PC_AUDIO_PORT), 5000);
                connection.setTcpNoDelay(true);
                OutputStream output = connection.getOutputStream();
                output.write(("CAMREC-AUDIO/1 " + pin + "\n").getBytes(StandardCharsets.US_ASCII));
                output.flush();
                BufferedReader response = new BufferedReader(new InputStreamReader(
                        connection.getInputStream(), StandardCharsets.US_ASCII
                ));
                if (!"OK".equals(response.readLine())) {
                    throw new IOException("The PC rejected the phone microphone connection.");
                }
                if (!"START".equals(response.readLine())) {
                    throw new IOException("The PC recorder did not start phone audio capture.");
                }

                recorder = new AudioRecord(
                        MediaRecorder.AudioSource.MIC,
                        16_000,
                        AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT,
                        audio.length * 2
                );
                if (recorder.getState() != AudioRecord.STATE_INITIALIZED) {
                    throw new IOException("Android could not initialize the microphone.");
                }
                recorder.startRecording();
                updateNotification("Phone microphone is streaming to the PC");
                while (running && !connection.isClosed()) {
                    int count = recorder.read(audio, 0, audio.length);
                    if (count < 0) {
                        throw new IOException("Android stopped capturing microphone audio.");
                    }
                    if (count > 0) {
                        output.write(audio, 0, count);
                        output.flush();
                    }
                }
            } catch (IOException | SecurityException error) {
                if (running) {
                    String message = error.getMessage() == null ? "" : error.getMessage();
                    boolean terminalFailure = error instanceof SecurityException
                            || message.startsWith("Android ")
                            || message.startsWith("The PC rejected");
                    if (terminalFailure) {
                        updateNotification("Microphone error: " + message);
                        running = false;
                    } else {
                        updateNotification("Waiting for the PC recorder");
                    }
                    Log.w(TAG, "Phone microphone stream ended: " + message);
                }
            } catch (RuntimeException error) {
                if (running) {
                    updateNotification("Microphone error: " + error.getMessage());
                    Log.e(TAG, "Phone microphone capture failed.", error);
                    running = false;
                }
            } finally {
                if (recorder != null) {
                    try {
                        recorder.stop();
                    } catch (IllegalStateException ignored) {
                    }
                    recorder.release();
                }
                socket = null;
            }
            if (running) {
                try {
                    Thread.sleep(1000);
                } catch (InterruptedException error) {
                    Thread.currentThread().interrupt();
                    running = false;
                }
            }
        }
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }

    private Notification buildNotification(String message) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(new NotificationChannel(
                    CHANNEL_ID, "Phone microphone sharing", NotificationManager.IMPORTANCE_LOW
            ));
        }
        Intent stop = new Intent(this, PhoneAudioService.class).setAction(ACTION_STOP);
        PendingIntent stopPending = PendingIntent.getService(
                this, 4110, stop,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
        Notification.Builder builder = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(this, CHANNEL_ID)
                : new Notification.Builder(this);
        return builder
                .setSmallIcon(android.R.drawable.ic_btn_speak_now)
                .setContentTitle("AL-LINK phone microphone")
                .setContentText(message)
                .setOngoing(true)
                .addAction(android.R.drawable.ic_menu_close_clear_cancel,
                        "Stop sharing", stopPending)
                .build();
    }

    private void updateNotification(String message) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.notify(NOTIFICATION_ID, buildNotification(message));
    }

    private void stopAudio() {
        running = false;
        Socket active = socket;
        socket = null;
        if (active != null) {
            try {
                active.close();
            } catch (IOException error) {
                Log.w(TAG, "Could not close the phone microphone connection.", error);
            }
        }
        if (currentService == this) {
            currentService = null;
        }
    }

    @Override
    public void onDestroy() {
        stopAudio();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
