package org.camrec.directmirror;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.content.res.Configuration;
import android.os.BatteryManager;
import android.os.PowerManager;
import android.os.Bundle;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioPlaybackCaptureConfiguration;
import android.media.AudioRecord;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
import android.media.MediaRecorder;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.util.DisplayMetrics;
import android.util.Log;
import android.view.Surface;
import android.view.WindowManager;
import android.net.wifi.WifiManager;

import java.io.ByteArrayOutputStream;
import java.io.BufferedReader;
import java.io.DataOutputStream;
import java.io.InputStreamReader;
import java.io.IOException;
import java.net.ConnectException;
import java.net.InetSocketAddress;
import java.net.NoRouteToHostException;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;

public final class MirrorService extends Service {
    private static final String TAG = "CamRecMirror";
    private static final String CHANNEL_ID = "direct_mirror";
    private static final int NOTIFICATION_ID = 4102;
    private static final String ACTION_STOP = "org.camrec.directmirror.STOP";
    private static final int MAX_DIMENSION = 1280;
    private static final int FRAME_RATE = 30;
    private static final int AUDIO_SAMPLE_RATE = 48000;
    private static final int AUDIO_FRAME_SAMPLES = 1024;
    private static final int STOP_PACKET_MARKER = -3;
    private static final int AUDIO_PACKET_MARKER = -2;
    private static final int AUDIO_MICROPHONE = 1;
    private static final int AUDIO_PLAYBACK = 2;
    private static final long RECONNECT_DELAY_MS = 2000;
    private static final long MAX_RECONNECT_DELAY_MS = 15000;
    static final String STATE_IDLE = "IDLE";
    static final String STATE_STARTING = "STARTING";
    static final String STATE_CONNECTING = "CONNECTING";
    static final String STATE_CONNECTED = "CONNECTED";
    static final String STATE_RECONNECTING = "RECONNECTING";
    static final String STATE_STOPPING = "STOPPING";
    static final String STATE_STOPPED = "STOPPED";
    static final String STATE_ERROR = "ERROR";
    private static volatile String sessionState = STATE_IDLE;
    private static volatile String sessionMessage =
            "Ready to connect. Pairing PIN isn't saved.";
    private static volatile MirrorService currentSession;

    static boolean isSessionActive() {
        return STATE_STARTING.equals(sessionState)
                || STATE_CONNECTING.equals(sessionState)
                || STATE_CONNECTED.equals(sessionState)
                || STATE_RECONNECTING.equals(sessionState)
                || STATE_STOPPING.equals(sessionState);
    }

    static String getSessionState() {
        return sessionState;
    }

    static String getSessionMessage() {
        return sessionMessage;
    }

    private static void setSessionState(String state, String message) {
        sessionState = state;
        sessionMessage = message;
    }

    private void updateSessionState(String state, String message) {
        if (currentSession == this) {
            setSessionState(state, message);
        }
    }

    static void requestStop(Context context) {
        if (!isSessionActive() || STATE_STOPPING.equals(sessionState)) {
            return;
        }
        setSessionState(STATE_STOPPING, "Stopping screen sharing…");
        MirrorService session = currentSession;
        Context appContext = context.getApplicationContext();
        new Thread(() -> {
            if (session != null) {
                session.notifyReceiverStopped();
                session.running = false;
            }
            appContext.stopService(new Intent(appContext, MirrorService.class));
        }, "AL-Link-mirror-stop").start();
    }

    static final String EXTRA_HOST = "host";
    static final String EXTRA_PORT = "port";
    static final String EXTRA_PIN = "pin";
    static final String EXTRA_KEEP_AWAKE = "keep_awake";
    static final String EXTRA_INCLUDE_AUDIO = "include_audio";
    static final String EXTRA_RESULT_CODE = "result_code";
    static final String EXTRA_RESULT_DATA = "result_data";

    private volatile boolean running;
    private volatile Socket socket;
    private volatile Socket pendingSocket;
    private final Object connectionLock = new Object();
    private boolean captureReleased;
    private boolean includePhoneAudio;
    private MediaProjection projection;
    private VirtualDisplay virtualDisplay;
    private MediaCodec encoder;
    private AudioRecord microphoneRecord;
    private AudioRecord playbackRecord;
    private MediaCodec microphoneAudioEncoder;
    private MediaCodec playbackAudioEncoder;
    private volatile Thread microphoneAudioThread;
    private volatile Thread playbackAudioThread;
    private volatile boolean audioRunning;
    private volatile boolean audioNegotiated;
    private volatile boolean audioWriteErrorLogged;
    private DataOutputStream streamOutput;
    private PowerManager.WakeLock cpuWakeLock;
    private WifiManager.WifiLock wifiWakeLock;
    private volatile byte[] codecConfig0;
    private volatile byte[] codecConfig1;
    private PowerManager.WakeLock screenWakeLock;

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        currentSession = this;
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            requestStop(this);
            return START_NOT_STICKY;
        }
        if (intent == null) {
            running = false;
            updateSessionState(STATE_STOPPED, "Screen sharing stopped.");
            stopSelf(startId);
            return START_NOT_STICKY;
        }

        includePhoneAudio = intent.getBooleanExtra(EXTRA_INCLUDE_AUDIO, false);
        updateSessionState(STATE_STARTING, "Starting screen sharing…");
        try {
            int foregroundTypes = ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION;
            if (includePhoneAudio && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R
                    && checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)
                            == android.content.pm.PackageManager.PERMISSION_GRANTED) {
                foregroundTypes |= ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE;
            }
            startForeground(
                    NOTIFICATION_ID,
                    buildNotification(),
                    foregroundTypes
            );
        } catch (RuntimeException error) {
            updateSessionState(
                    STATE_ERROR, "Android could not start screen sharing: " + readableError(error)
            );
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        String host = intent.getStringExtra(EXTRA_HOST);
        int port = intent.getIntExtra(EXTRA_PORT, 28743);
        String pin = intent.getStringExtra(EXTRA_PIN);
        boolean keepAwake = intent.getBooleanExtra(EXTRA_KEEP_AWAKE, false);
        int resultCode = intent.getIntExtra(EXTRA_RESULT_CODE, android.app.Activity.RESULT_CANCELED);
        Intent resultData = (Intent) intent.getParcelableExtra(EXTRA_RESULT_DATA);
        if (host == null || pin == null || resultData == null
                || port < 1 || port > 65535
                || resultCode != android.app.Activity.RESULT_OK) {
            updateSessionState(
                    STATE_ERROR, "Screen sharing could not start. Check the connection details."
            );
            stopSelf(startId);
            return START_NOT_STICKY;
        }

        running = true;
        updateSessionState(STATE_CONNECTING, "Connecting to " + host + ":" + port + "…");
        PowerManager powerManager = (PowerManager) getSystemService(POWER_SERVICE);
        cpuWakeLock = powerManager.newWakeLock(
                PowerManager.PARTIAL_WAKE_LOCK, "CAM_REC:MirrorStreaming"
        );
        cpuWakeLock.setReferenceCounted(false);
        cpuWakeLock.acquire();
        WifiManager wifiManager = (WifiManager) getApplicationContext()
                .getSystemService(WIFI_SERVICE);
        if (wifiManager != null) {
            wifiWakeLock = wifiManager.createWifiLock(
                    WifiManager.WIFI_MODE_FULL, "CAM_REC:MirrorNetwork"
            );
            wifiWakeLock.setReferenceCounted(false);
            wifiWakeLock.acquire();
        }
        if (keepAwake) {
            screenWakeLock = powerManager.newWakeLock(
                    PowerManager.SCREEN_DIM_WAKE_LOCK, "CAM_REC:MirrorScreen"
            );
            screenWakeLock.setReferenceCounted(false);
            screenWakeLock.acquire();
        }
        new Thread(() -> streamScreen(host, port, pin, resultCode, resultData), "mirror-stream")
                .start();
        return START_NOT_STICKY;
    }

    private Notification buildNotification() {
        return buildNotification("Connected session remains active with the phone locked.");
    }

    private Notification buildNotification(String contentText) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(new NotificationChannel(
                    CHANNEL_ID, "Direct screen mirror", NotificationManager.IMPORTANCE_LOW
            ));
        }
        Intent stop = new Intent(this, MirrorService.class).setAction(ACTION_STOP);
        PendingIntent stopPending = PendingIntent.getService(
                this, 0, stop, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
        Notification.Builder builder = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(this, CHANNEL_ID)
                : new Notification.Builder(this);
        return builder
                .setSmallIcon(android.R.drawable.ic_menu_view)
                .setContentTitle("Screen is being shared")
                .setContentText(contentText)
                .setOngoing(true)
                .setContentIntent(PendingIntent.getActivity(
                        this,
                        1,
                        new Intent(this, MainActivity.class),
                        PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
                ))
                .addAction(android.R.drawable.ic_media_pause, "Stop", stopPending)
                .build();
    }

    private void streamScreen(String host, int port, String pin, int resultCode, Intent resultData) {
        boolean connectedOnce = false;
        try {
            MediaProjectionManager manager =
                    (MediaProjectionManager) getSystemService(Context.MEDIA_PROJECTION_SERVICE);
            projection = manager.getMediaProjection(resultCode, resultData);
            if (projection == null) {
                throw new IOException("Android did not create a screen capture session.");
            }
            projection.registerCallback(new MediaProjection.Callback() {
                @Override
                public void onStop() {
                    stopSelf();
                }
            }, new Handler(Looper.getMainLooper()));

            DisplayMetrics metrics = new DisplayMetrics();
            WindowManager windowManager = (WindowManager) getSystemService(WINDOW_SERVICE);
            windowManager.getDefaultDisplay().getRealMetrics(metrics);
            int width = metrics.widthPixels;
            int height = metrics.heightPixels;
            float scale = Math.min(1f, (float) MAX_DIMENSION / Math.max(width, height));
            width = Math.max(2, ((int) (width * scale)) & ~1);
            height = Math.max(2, ((int) (height * scale)) & ~1);

            MediaFormat format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, width, height);
            format.setInteger(MediaFormat.KEY_COLOR_FORMAT,
                    MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface);
            format.setInteger(MediaFormat.KEY_BIT_RATE, 1_500_000);
            format.setInteger(MediaFormat.KEY_FRAME_RATE, FRAME_RATE);
            format.setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 2);

            encoder = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC);
            encoder.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
            Surface inputSurface = encoder.createInputSurface();
            encoder.start();
            virtualDisplay = projection.createVirtualDisplay(
                    "AL-LINK Direct Mirror", width, height, metrics.densityDpi,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                    inputSurface, null, null
            );
            if (virtualDisplay == null) {
                throw new IOException("Android could not create a virtual display.");
            }
            long reconnectDelay = RECONNECT_DELAY_MS;
            while (running) {
                try {
                    if (connectedOnce) {
                        updateSessionState(STATE_RECONNECTING,
                                "Connection lost. Trying to reconnect to " + host + ":" + port + "…");
                    } else {
                        updateSessionState(STATE_CONNECTING,
                                "Connecting to " + host + ":" + port + "…");
                    }
                    connectReceiver(host, port, pin);
                    connectedOnce = true;
                    reconnectDelay = RECONNECT_DELAY_MS;
                    updateSessionState(STATE_CONNECTED, "Connected · screen sharing is live.");
                    publishConnectionState("Connected · mirror is active");
                    writeCodecConfig();
                    requestSyncFrame();
                    drainEncoder();
                } catch (PairingException error) {
                    if (!running) {
                        break;
                    }
                    Log.w(TAG, "Mirror pairing failed", error);
                    running = false;
                    updateSessionState(STATE_ERROR, error.getMessage());
                    break;
                } catch (ConnectException error) {
                    if (!running) {
                        break;
                    }
                    Log.w(TAG, "Could not reach the mirror receiver", error);
                    running = false;
                    updateSessionState(STATE_ERROR,
                            "No mirror receiver at " + host + ":" + port
                                    + ". Check the computer address, port, and that its mirror app is running.");
                    break;
                } catch (UnknownHostException error) {
                    if (!running) {
                        break;
                    }
                    Log.w(TAG, "Invalid mirror receiver address", error);
                    running = false;
                    updateSessionState(STATE_ERROR,
                            "Could not find " + host + ". Check the computer IP address.");
                    break;
                } catch (NoRouteToHostException error) {
                    if (!running) {
                        break;
                    }
                    Log.w(TAG, "No network route to mirror receiver", error);
                    running = false;
                    updateSessionState(STATE_ERROR,
                            "The computer is unreachable. Check that both devices are on the same network.");
                    break;
                } catch (SocketTimeoutException error) {
                    if (!running) {
                        break;
                    }
                    Log.w(TAG, "Mirror receiver connection timed out", error);
                    if (!connectedOnce) {
                        running = false;
                        updateSessionState(STATE_ERROR,
                                "No response from " + host + ":" + port
                                        + ". Check the mirror port, computer, and network.");
                        break;
                    }
                    updateSessionState(STATE_RECONNECTING,
                            "Connection timed out. Check the computer and port; retrying…");
                    disconnectReceiver();
                    sleepBeforeReconnect(reconnectDelay);
                    reconnectDelay = Math.min(MAX_RECONNECT_DELAY_MS, reconnectDelay * 2);
                } catch (IOException error) {
                    if (!running) {
                        break;
                    }
                    if (!connectedOnce) {
                        Log.w(TAG, "Could not connect to the mirror receiver", error);
                        running = false;
                        updateSessionState(STATE_ERROR,
                                "Could not connect to " + host + ":" + port + ". "
                                        + readableError(error) + " Check the address and mirror port.");
                        break;
                    }
                    Log.w(TAG, "Mirror connection lost; reconnecting", error);
                    disconnectReceiver();
                    updateSessionState(STATE_RECONNECTING,
                            "Connection lost. Trying to reconnect…");
                    publishConnectionState("Connection lost · reconnecting");
                    sleepBeforeReconnect(reconnectDelay);
                    reconnectDelay = Math.min(MAX_RECONNECT_DELAY_MS, reconnectDelay * 2);
                }
            }
        } catch (Exception error) {
            Log.e(TAG, "Screen mirror stopped", error);
            if (running) {
                updateSessionState(STATE_ERROR, "Screen sharing stopped: " + readableError(error));
            }
        } finally {
            running = false;
            releaseCapture();
            if (!STATE_ERROR.equals(sessionState) && !STATE_STOPPED.equals(sessionState)) {
                updateSessionState(STATE_STOPPED, "Screen sharing stopped.");
            }
            stopSelf();
        }
    }

    private void connectReceiver(String host, int port, String pin) throws IOException {
        Socket newSocket = new Socket();
        synchronized (connectionLock) {
            if (!running) {
                throw new IOException("Screen sharing was stopped.");
            }

            pendingSocket = newSocket;
        }
        try {
            newSocket.connect(new InetSocketAddress(host, port), 10000);
            newSocket.setTcpNoDelay(true);
            newSocket.setKeepAlive(true);
            newSocket.setSoTimeout(10000);
            newSocket.getOutputStream().write(("CAMREC/1 " + pin + "\n").getBytes("US-ASCII"));
            newSocket.getOutputStream().flush();
            String acknowledgement;
            try {
                acknowledgement = readHandshakeLine(newSocket);
            } catch (SocketTimeoutException error) {
                throw new PairingException(
                        "No response from " + host + ":" + port
                                + ". Check the mirror port and that the desktop app is running."
                );
            }
            if (!"OK".equals(acknowledgement)) {
                if ("ERR PIN".equals(acknowledgement)) {
                    throw new PairingException("The computer rejected the PIN. Check it and try again.");
                }
                if ("ERR PROTOCOL".equals(acknowledgement)) {
                    throw new PairingException(
                            "This port is not a compatible AL-LINK mirror receiver. Check the port."
                    );
                }
                if (acknowledgement.startsWith("HTTP/")) {
                    throw new PairingException(
                            "This port is serving a web page, not phone mirroring. Check the mirror port."
                    );
                }
                throw new PairingException(
                        "The computer returned an invalid response. Check the address and mirror port."
                );
            }
            newSocket.setSoTimeout(0);
            DataOutputStream output = new DataOutputStream(newSocket.getOutputStream());
            synchronized (connectionLock) {
                if (!running) {
                    throw new IOException("Screen sharing was stopped.");
                }
                socket = newSocket;
                pendingSocket = null;
                streamOutput = output;
                audioNegotiated = false;
                audioWriteErrorLogged = false;
            }
            Thread controlThread = new Thread(
                    () -> readControls(newSocket, output), "mirror-controls"
            );
            controlThread.setDaemon(true);
            controlThread.start();
        } catch (IOException error) {
            if (pendingSocket == newSocket) {
                pendingSocket = null;
            }
            try {
                newSocket.close();
            } catch (IOException closeError) {
                error.addSuppressed(closeError);
            }
            throw error;
        }
    }

    private synchronized void startAudioCapture() {
        if (audioRunning || !includePhoneAudio) {
            return;
        }
        if (checkSelfPermission(android.Manifest.permission.RECORD_AUDIO)
                != android.content.pm.PackageManager.PERMISSION_GRANTED) {
            Log.i(TAG, "Phone audio capture is disabled because microphone permission was denied.");
            return;
        }
        try {
            int minimumBufferSize = AudioRecord.getMinBufferSize(
                    AUDIO_SAMPLE_RATE,
                    AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT
            );
            if (minimumBufferSize <= 0) {
                throw new IllegalStateException("Android could not determine the audio buffer size.");
            }
            int bufferSize = Math.max(minimumBufferSize, AUDIO_FRAME_SAMPLES * 4);
            AudioFormat audioFormat = new AudioFormat.Builder()
                    .setSampleRate(AUDIO_SAMPLE_RATE)
                    .setChannelMask(AudioFormat.CHANNEL_IN_MONO)
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .build();
            microphoneRecord = new AudioRecord.Builder()
                    .setAudioSource(MediaRecorder.AudioSource.MIC)
                    .setAudioFormat(audioFormat)
                    .setBufferSizeInBytes(bufferSize)
                    .build();
            AudioPlaybackCaptureConfiguration playbackConfig =
                    new AudioPlaybackCaptureConfiguration.Builder(projection)
                            .addMatchingUsage(AudioAttributes.USAGE_MEDIA)
                            .addMatchingUsage(AudioAttributes.USAGE_GAME)
                            .addMatchingUsage(AudioAttributes.USAGE_UNKNOWN)
                            .build();
            playbackRecord = new AudioRecord.Builder()
                    .setAudioPlaybackCaptureConfig(playbackConfig)
                    .setAudioFormat(audioFormat)
                    .setBufferSizeInBytes(bufferSize)
                    .build();
            if (microphoneRecord.getState() != AudioRecord.STATE_INITIALIZED
                    || playbackRecord.getState() != AudioRecord.STATE_INITIALIZED) {
                throw new IllegalStateException("Android could not initialize phone audio capture.");
            }
            microphoneAudioEncoder = createAudioEncoder();
            playbackAudioEncoder = createAudioEncoder();
            microphoneRecord.startRecording();
            playbackRecord.startRecording();
            audioRunning = true;
            microphoneAudioThread = new Thread(
                    () -> streamAudio(
                            microphoneRecord, microphoneAudioEncoder, AUDIO_MICROPHONE
                    ),
                    "mirror-microphone-audio"
            );
            microphoneAudioThread.setDaemon(true);
            microphoneAudioThread.start();
            playbackAudioThread = new Thread(
                    () -> streamAudio(playbackRecord, playbackAudioEncoder, AUDIO_PLAYBACK),
                    "mirror-playback-audio"
            );
            playbackAudioThread.setDaemon(true);
            playbackAudioThread.start();
        } catch (IOException | IllegalArgumentException | IllegalStateException
                 | SecurityException error) {
            Log.e(TAG, "Phone audio capture could not start; screen mirroring remains active.", error);
            audioRunning = false;
            releaseAudioCapture();
            publishConnectionState("Phone audio unavailable · screen sharing remains active");
        }
    }

    private MediaCodec createAudioEncoder() throws IOException {
        MediaFormat format = MediaFormat.createAudioFormat(
                MediaFormat.MIMETYPE_AUDIO_AAC, AUDIO_SAMPLE_RATE, 1
        );
        format.setInteger(
                MediaFormat.KEY_AAC_PROFILE, MediaCodecInfo.CodecProfileLevel.AACObjectLC
        );
        format.setInteger(MediaFormat.KEY_BIT_RATE, 96000);
        format.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, AUDIO_FRAME_SAMPLES * 2);
        MediaCodec audioEncoder = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_AAC);
        try {
            audioEncoder.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE);
            audioEncoder.start();
            return audioEncoder;
        } catch (IllegalArgumentException | IllegalStateException error) {
            audioEncoder.release();
            throw error;
        }
    }

    private void streamAudio(AudioRecord record, MediaCodec audioEncoder, int track) {
        short[] samples = new short[AUDIO_FRAME_SAMPLES];
        while (running && audioRunning) {
            try {
                int sampleCount = record.read(
                        samples, 0, samples.length, AudioRecord.READ_BLOCKING
                );
                if (sampleCount == AUDIO_FRAME_SAMPLES) {
                    encodeAudioSamples(audioEncoder, samples, track);
                } else if (sampleCount < 0) {
                    audioRunning = false;
                    Log.e(TAG, "Phone audio source returned error " + sampleCount + ".");
                    releaseAudioCapture();
                    return;
                }
            } catch (IllegalStateException error) {
                if (running && audioRunning) {
                    audioRunning = false;
                    Log.e(TAG, "Phone audio capture stopped unexpectedly.", error);
                }
                releaseAudioCapture();
                return;
            } catch (IOException error) {
                if (running && !audioWriteErrorLogged) {
                    audioWriteErrorLogged = true;
                    Log.e(TAG, "Could not send phone audio to the desktop.", error);
                }
            }
        }
    }

    private void encodeAudioSamples(MediaCodec audioEncoder, short[] samples, int track)
            throws IOException {
        if (audioEncoder == null) {
            return;
        }
        int inputIndex = audioEncoder.dequeueInputBuffer(10000);
        if (inputIndex >= 0) {
            ByteBuffer input = audioEncoder.getInputBuffer(inputIndex);
            if (input == null || input.capacity() < samples.length * 2) {
                audioEncoder.queueInputBuffer(inputIndex, 0, 0, 0, 0);
                throw new IOException("Android provided an undersized audio encoder buffer.");
            }
            input.clear();
            input.order(ByteOrder.LITTLE_ENDIAN);
            for (short sample : samples) {
                input.putShort(sample);
            }
            audioEncoder.queueInputBuffer(inputIndex, 0, samples.length * 2, 0, 0);
        }
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        int outputIndex;
        while ((outputIndex = audioEncoder.dequeueOutputBuffer(info, 0)) >= 0) {
            try {
                if (info.size > 0
                        && (info.flags & MediaCodec.BUFFER_FLAG_CODEC_CONFIG) == 0) {
                    ByteBuffer output = audioEncoder.getOutputBuffer(outputIndex);
                    if (output != null) {
                        output.position(info.offset);
                        output.limit(info.offset + info.size);
                        byte[] payload = new byte[info.size];
                        output.get(payload);
                        writeAudioPacket(track, addAacAdtsHeader(payload));
                    }
                }
            } finally {
                audioEncoder.releaseOutputBuffer(outputIndex, false);
            }
        }
    }

    private byte[] addAacAdtsHeader(byte[] payload) {
        int frameLength = payload.length + 7;
        byte[] frame = new byte[frameLength];
        frame[0] = (byte) 0xff;
        frame[1] = (byte) 0xf1;
        frame[2] = (byte) 0x4c;
        frame[3] = (byte) (0x40 | ((frameLength >> 11) & 0x03));
        frame[4] = (byte) ((frameLength >> 3) & 0xff);
        frame[5] = (byte) (((frameLength & 0x07) << 5) | 0x1f);
        frame[6] = (byte) 0xfc;
        System.arraycopy(payload, 0, frame, 7, payload.length);
        return frame;
    }

    private void writeAudioPacket(int track, byte[] bytes) throws IOException {
        if (!audioNegotiated) {
            return;
        }
        DataOutputStream output = streamOutput;
        if (output == null) {
            return;
        }
        synchronized (output) {
            output.writeInt(AUDIO_PACKET_MARKER);
            output.writeInt(track);
            output.writeInt(bytes.length);
            output.write(bytes);
            output.flush();
        }
    }

    private synchronized void releaseAudioCapture() {
        audioRunning = false;
        audioNegotiated = false;
        Thread activeMicrophoneThread = microphoneAudioThread;
        microphoneAudioThread = null;
        if (activeMicrophoneThread != null) {
            activeMicrophoneThread.interrupt();
        }
        Thread activePlaybackThread = playbackAudioThread;
        playbackAudioThread = null;
        if (activePlaybackThread != null) {
            activePlaybackThread.interrupt();
        }
        AudioRecord activeMicrophone = microphoneRecord;
        microphoneRecord = null;
        stopAndRelease(activeMicrophone);
        AudioRecord activePlayback = playbackRecord;
        playbackRecord = null;
        stopAndRelease(activePlayback);
        joinAudioThread(activeMicrophoneThread);
        joinAudioThread(activePlaybackThread);
        releaseEncoder(microphoneAudioEncoder);
        microphoneAudioEncoder = null;
        releaseEncoder(playbackAudioEncoder);
        playbackAudioEncoder = null;
    }

    private void joinAudioThread(Thread thread) {
        if (thread == null || thread == Thread.currentThread()) {
            return;
        }
        try {
            thread.join(500);
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
        }
    }

    private void stopAndRelease(AudioRecord record) {
        if (record == null) {
            return;
        }
        try {
            if (record.getRecordingState() == AudioRecord.RECORDSTATE_RECORDING) {
                record.stop();
            }
        } catch (IllegalStateException error) {
            Log.w(TAG, "Could not stop a phone audio capture source.", error);
        }
        record.release();
    }

    private void releaseEncoder(MediaCodec activeEncoder) {
        if (activeEncoder == null) {
            return;
        }
        try {
            activeEncoder.stop();
        } catch (IllegalStateException error) {
            Log.w(TAG, "Could not stop a phone audio encoder.", error);
        }
        activeEncoder.release();
    }

    private String readHandshakeLine(Socket connection) throws IOException {
        StringBuilder line = new StringBuilder();
        while (line.length() < 128) {
            int value = connection.getInputStream().read();
            if (value < 0) {
                if (line.length() == 0) {
                    throw new PairingException(
                            "The computer closed the connection. Check the mirror port and PIN."
                    );
                }
                break;
            }
            if (value == '\n') {
                return line.toString().replace("\r", "");
            }
            line.append((char) value);
        }
        throw new PairingException(
                "The computer returned an invalid pairing response. Check the mirror port."
        );
    }

    private String readableError(Exception error) {
        String message = error.getMessage();
        return message == null || message.trim().isEmpty()
                ? error.getClass().getSimpleName() : message;
    }

    private static final class PairingException extends IOException {
        PairingException(String message) {
            super(message);
        }
    }

    private void drainEncoder() throws IOException {
        MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
        while (running) {
            int index = encoder.dequeueOutputBuffer(info, 10000);
            if (index == MediaCodec.INFO_TRY_AGAIN_LATER) {
                continue;
            }
            if (index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                MediaFormat outputFormat = encoder.getOutputFormat();
                codecConfig0 = codecData(outputFormat, "csd-0");
                codecConfig1 = codecData(outputFormat, "csd-1");
                writeCodecConfig();
                continue;
            }
            if (index < 0) {
                continue;
            }
            try {
                if (info.size > 0) {
                    ByteBuffer output = encoder.getOutputBuffer(index);
                    if (output != null) {
                        output.position(info.offset);
                        output.limit(info.offset + info.size);
                        byte[] bytes = new byte[info.size];
                        output.get(bytes);
                        writeVideoPacket(toAnnexB(bytes));
                    }
                }
                if ((info.flags & MediaCodec.BUFFER_FLAG_END_OF_STREAM) != 0) {
                    break;
                }
            } finally {
                encoder.releaseOutputBuffer(index, false);
            }
        }
    }

    private byte[] codecData(MediaFormat format, String key) throws IOException {
        if (!format.containsKey(key)) {
            return null;
        }
        ByteBuffer data = format.getByteBuffer(key);
        if (data == null) {
            return null;
        }
        ByteBuffer copy = data.duplicate();
        byte[] bytes = new byte[copy.remaining()];
        copy.get(bytes);
        return toAnnexB(bytes);
    }

    private void writeCodecConfig() throws IOException {
        byte[] config0 = codecConfig0;
        byte[] config1 = codecConfig1;
        if (config0 != null) {
            writeVideoPacket(config0);
        }
        if (config1 != null) {
            writeVideoPacket(config1);
        }
    }

    private void requestSyncFrame() {
        MediaCodec activeEncoder = encoder;
        if (activeEncoder == null) {
            return;
        }
        Bundle parameters = new Bundle();
        parameters.putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0);
        try {
            activeEncoder.setParameters(parameters);
        } catch (IllegalArgumentException | IllegalStateException error) {
            Log.w(TAG, "Could not request a sync frame after reconnect", error);
        }
    }

    private void sleepBeforeReconnect(long delayMillis) {
        try {
            Thread.sleep(delayMillis);
        } catch (InterruptedException error) {
            Thread.currentThread().interrupt();
            running = false;
        }
    }

    private void publishConnectionState(String message) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.notify(NOTIFICATION_ID, buildNotification(message));
    }

    private void writeVideoPacket(byte[] bytes) throws IOException {
        DataOutputStream output = streamOutput;
        if (output == null) {
            throw new IOException("Mirror stream is closed.");
        }
        synchronized (output) {
            output.writeInt(bytes.length);
            output.write(bytes);
            output.flush();
        }
    }

    private void readControls(Socket controlSocket, DataOutputStream controlOutput) {
        boolean statusNegotiated = false;
        try (BufferedReader reader = new BufferedReader(
                new InputStreamReader(controlSocket.getInputStream(), "US-ASCII"))) {
            String command;
            while (running && (command = reader.readLine()) != null) {
                if ("DISCONNECT".equals(command)) {
                    Log.i(TAG, "Mirror disconnected by the desktop viewer.");
                    running = false;
                    updateSessionState(STATE_STOPPED, "The computer stopped screen sharing.");
                    stopSelf();
                    return;
                }
                if ("HELLO 1".equals(command)) {
                    statusNegotiated = true;
                    writeStatusPacket(controlOutput, phoneStatus());
                    continue;
                }
                if ("PING".equals(command)) {
                    if (statusNegotiated) {
                        writeStatusPacket(controlOutput, phoneStatus());
                    }
                    continue;
                }
                if ("AUDIO 1".equals(command)) {
                    audioNegotiated = true;
                    startAudioCapture();
                    continue;
                }
                if (command.startsWith("QUALITY ")) {
                    boolean changed = updateBitrate(command.substring("QUALITY ".length()));
                    if (statusNegotiated) {
                        writeStatusPacket(controlOutput, "ACK QUALITY " + (changed ? "1" : "0"));
                        writeStatusPacket(controlOutput, phoneStatus());
                    }
                    continue;
                }
                boolean accepted = PhoneControlService.dispatch(command);
                if (!accepted) {
                    Log.w(TAG, "Phone control was not accepted; check Accessibility settings.");
                }
                if (statusNegotiated) {
                    String action = command.contains(" ")
                            ? command.substring(0, command.indexOf(' ')) : command;
                    if (!"TEXT".equals(action) || !accepted) {
                        writeStatusPacket(controlOutput, "ACK " + action + " " + (accepted ? "1" : "0"));
                        writeStatusPacket(controlOutput, phoneStatus());
                    }
                }
            }
        } catch (IOException error) {
            if (running) {
                Log.w(TAG, "Control connection closed", error);
            }
        } finally {
            synchronized (connectionLock) {
                if (socket == controlSocket) {
                    disconnectReceiver();
                }
            }
        }
    }

    private String phoneStatus() {
        BatteryManager battery = (BatteryManager) getSystemService(BATTERY_SERVICE);
        int batteryPercent = battery.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);
        if (batteryPercent < 0 || batteryPercent > 100) {
            batteryPercent = -1;
        }
        DisplayMetrics metrics = new DisplayMetrics();
        WindowManager windowManager = (WindowManager) getSystemService(WINDOW_SERVICE);
        windowManager.getDefaultDisplay().getRealMetrics(metrics);
        String orientation = getResources().getConfiguration().orientation
                == Configuration.ORIENTATION_LANDSCAPE ? "landscape" : "portrait";
        String batteryText = batteryPercent >= 0 ? Integer.toString(batteryPercent) : "?";
        return "STATUS controls=" + (PhoneControlService.isEnabled() ? "1" : "0")
                + " battery=" + batteryText
                + " orientation=" + orientation
                + " resolution=" + metrics.widthPixels + "x" + metrics.heightPixels;
    }

    private void writeStatusPacket(DataOutputStream output, String message) throws IOException {
        byte[] bytes = message.getBytes("UTF-8");
        synchronized (output) {
            output.writeInt(-1);
            output.writeInt(bytes.length);
            output.write(bytes);
            output.flush();
        }
    }

    private void notifyReceiverStopped() {
        DataOutputStream output = streamOutput;
        if (output == null) {
            return;
        }
        try {
            synchronized (output) {
                output.writeInt(STOP_PACKET_MARKER);
                output.flush();
            }
        } catch (IOException error) {
            Log.i(TAG, "Mirror receiver disconnected before stop notification.", error);
        }
    }

    private boolean updateBitrate(String value) {
        try {
            int bitrate = Integer.parseInt(value);
            if (encoder == null || bitrate < 400_000 || bitrate > 8_000_000) {
                return false;
            }
            Bundle parameters = new Bundle();
            parameters.putInt(MediaCodec.PARAMETER_KEY_VIDEO_BITRATE, bitrate);
            encoder.setParameters(parameters);
            return true;
        } catch (IllegalArgumentException | IllegalStateException error) {
            Log.w(TAG, "Could not change mirror bitrate", error);
            return false;
        }
    }

    private byte[] toAnnexB(byte[] source) throws IOException {
        if (source.length >= 4) {
            for (int i = 0; i < source.length - 3; i++) {
                if (source[i] == 0 && source[i + 1] == 0
                        && (source[i + 2] == 1 || (source[i + 2] == 0 && source[i + 3] == 1))) {
                    return source;
                }
            }
        }

        ByteArrayOutputStream converted = new ByteArrayOutputStream(source.length + 16);
        int offset = 0;
        while (offset + 4 <= source.length) {
            int size = ((source[offset] & 0xff) << 24)
                    | ((source[offset + 1] & 0xff) << 16)
                    | ((source[offset + 2] & 0xff) << 8)
                    | (source[offset + 3] & 0xff);
            if (size <= 0 || offset + 4 + size > source.length) {
                break;
            }
            converted.write(new byte[]{0, 0, 0, 1});
            converted.write(source, offset + 4, size);
            offset += size + 4;
        }
        if (offset == source.length && converted.size() > 0) {
            return converted.toByteArray();
        }
        return source;
    }

    private synchronized void releaseCapture() {
        if (captureReleased) {
            return;
        }
        captureReleased = true;
        disconnectReceiver();
        releaseAudioCapture();
        if (virtualDisplay != null) {
            virtualDisplay.release();
            virtualDisplay = null;
        }
        if (encoder != null) {
            try {
                encoder.stop();
            } catch (IllegalStateException ignored) {
            }
            encoder.release();
            encoder = null;
        }
        if (projection != null) {
            projection.stop();
            projection = null;
        }
        PowerManager.WakeLock wakeLock = screenWakeLock;
        screenWakeLock = null;
        if (wakeLock != null && wakeLock.isHeld()) {
            wakeLock.release();
        }
        PowerManager.WakeLock activeCpuWakeLock = cpuWakeLock;
        cpuWakeLock = null;
        if (activeCpuWakeLock != null && activeCpuWakeLock.isHeld()) {
            activeCpuWakeLock.release();
        }
        WifiManager.WifiLock activeWifiWakeLock = wifiWakeLock;
        wifiWakeLock = null;
        if (activeWifiWakeLock != null && activeWifiWakeLock.isHeld()) {
            activeWifiWakeLock.release();
        }
    }

    private void disconnectReceiver() {
        Socket activeSocket;
        Socket connectingSocket;
        synchronized (connectionLock) {
            activeSocket = socket;
            socket = null;
            connectingSocket = pendingSocket;
            pendingSocket = null;
            streamOutput = null;
            audioNegotiated = false;
        }
        closeSocket(activeSocket);
        if (connectingSocket != activeSocket) {
            closeSocket(connectingSocket);
        }
    }

    private void closeSocket(Socket target) {
        if (target != null) {
            try {
                target.close();
            } catch (IOException error) {
                Log.w(TAG, "Could not close the old receiver connection", error);
            }
        }
    }

    @Override
    public void onDestroy() {
        running = false;
        if (currentSession == this) {
            if (!STATE_ERROR.equals(sessionState) && !STATE_STOPPED.equals(sessionState)) {
                setSessionState(STATE_STOPPED, "Screen sharing stopped.");
            }
            currentSession = null;
        }
        releaseCapture();
        super.onDestroy();
    }

    @Override
    public void onTaskRemoved(Intent rootIntent) {
        Log.i(TAG, "App removed from Recents; keeping the foreground mirror session alive.");
        super.onTaskRemoved(rootIntent);
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}