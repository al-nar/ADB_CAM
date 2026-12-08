package org.camrec.directmirror;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Bundle;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaFormat;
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

import java.io.ByteArrayOutputStream;
import java.io.BufferedReader;
import java.io.DataOutputStream;
import java.io.InputStreamReader;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.ByteBuffer;

public final class MirrorService extends Service {
    private static final String TAG = "CamRecMirror";
    private static final String CHANNEL_ID = "direct_mirror";
    private static final int NOTIFICATION_ID = 4102;
    private static final String ACTION_STOP = "org.camrec.directmirror.STOP";
    private static final int MAX_DIMENSION = 1280;
    private static final int FRAME_RATE = 30;

    static final String EXTRA_HOST = "host";
    static final String EXTRA_PORT = "port";
    static final String EXTRA_PIN = "pin";
    static final String EXTRA_RESULT_CODE = "result_code";
    static final String EXTRA_RESULT_DATA = "result_data";

    private volatile boolean running;
    private volatile Socket socket;
    private MediaProjection projection;
    private VirtualDisplay virtualDisplay;
    private MediaCodec encoder;
    private DataOutputStream streamOutput;

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null || ACTION_STOP.equals(intent.getAction())) {
            stopSelf();
            return START_NOT_STICKY;
        }

        startForeground(
                NOTIFICATION_ID,
                buildNotification(),
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
        );
        String host = intent.getStringExtra(EXTRA_HOST);
        int port = intent.getIntExtra(EXTRA_PORT, 28743);
        String pin = intent.getStringExtra(EXTRA_PIN);
        int resultCode = intent.getIntExtra(EXTRA_RESULT_CODE, android.app.Activity.RESULT_CANCELED);
        Intent resultData = (Intent) intent.getParcelableExtra(EXTRA_RESULT_DATA);
        if (host == null || pin == null || resultData == null
            || resultCode != android.app.Activity.RESULT_OK) {
            stopSelf();
            return START_NOT_STICKY;
        }

        running = true;
        new Thread(() -> streamScreen(host, port, pin, resultCode, resultData), "mirror-stream")
                .start();
        return START_NOT_STICKY;
    }

    private Notification buildNotification() {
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
                .setContentText("Tap Stop to end the direct mirror session.")
                .setOngoing(true)
                .addAction(android.R.drawable.ic_media_pause, "Stop", stopPending)
                .build();
    }

    private void streamScreen(String host, int port, String pin, int resultCode, Intent resultData) {
        try {
            socket = new Socket();
            socket.connect(new InetSocketAddress(host, port), 10000);
            socket.setTcpNoDelay(true);
            socket.setSoTimeout(10000);
            socket.getOutputStream().write(("CAMREC/1 " + pin + "\n").getBytes("US-ASCII"));
            socket.getOutputStream().flush();
            byte[] acknowledgement = new byte[3];
            int ackLength = 0;
            while (ackLength < acknowledgement.length) {
                int received = socket.getInputStream().read(
                        acknowledgement, ackLength, acknowledgement.length - ackLength
                );
                if (received < 0) {
                    throw new IOException("Receiver closed before confirming the PIN.");
                }
                ackLength += received;
            }
            if (!"OK\n".equals(new String(acknowledgement, "US-ASCII"))) {
                throw new IOException("Receiver rejected the address or pairing PIN.");
            }
            socket.setSoTimeout(0);
            streamOutput = new DataOutputStream(socket.getOutputStream());
            Thread controlThread = new Thread(this::readControls, "mirror-controls");
            controlThread.setDaemon(true);
            controlThread.start();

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
                    "CAM_REC Direct Mirror", width, height, metrics.densityDpi,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
                    inputSurface, null, null
            );
            if (virtualDisplay == null) {
                throw new IOException("Android could not create a virtual display.");
            }

            drainEncoder();
        } catch (Exception error) {
            Log.e(TAG, "Screen mirror stopped", error);
        } finally {
            running = false;
            releaseCapture();
            stopSelf();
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
                writeCodecData(outputFormat, "csd-0");
                writeCodecData(outputFormat, "csd-1");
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

    private void writeCodecData(MediaFormat format, String key) throws IOException {
        if (!format.containsKey(key)) {
            return;
        }
        ByteBuffer data = format.getByteBuffer(key);
        if (data == null) {
            return;
        }
        ByteBuffer copy = data.duplicate();
        byte[] bytes = new byte[copy.remaining()];
        copy.get(bytes);
        writeVideoPacket(toAnnexB(bytes));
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

    private void readControls() {
        try (BufferedReader reader = new BufferedReader(
                new InputStreamReader(socket.getInputStream(), "US-ASCII"))) {
            String command;
            while (running && (command = reader.readLine()) != null) {
                if (command.startsWith("QUALITY ")) {
                    updateBitrate(command.substring("QUALITY ".length()));
                    continue;
                }
                if (!PhoneControlService.dispatch(command)) {
                    Log.w(TAG, "Ignored phone control; enable CAM_REC Accessibility controls first.");
                }
            }
        } catch (IOException error) {
            if (running) {
                Log.e(TAG, "Control connection stopped", error);
            }
        }
    }

    private void updateBitrate(String value) {
        try {
            int bitrate = Integer.parseInt(value);
            if (encoder == null || bitrate < 400_000 || bitrate > 8_000_000) {
                return;
            }
            Bundle parameters = new Bundle();
            parameters.putInt(MediaCodec.PARAMETER_KEY_VIDEO_BITRATE, bitrate);
            encoder.setParameters(parameters);
        } catch (IllegalArgumentException | IllegalStateException error) {
            Log.w(TAG, "Could not change mirror bitrate", error);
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

    private void releaseCapture() {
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
        Socket activeSocket = socket;
        socket = null;
        if (activeSocket != null) {
            try {
                activeSocket.close();
            } catch (IOException ignored) {
            }
        }
    }

    @Override
    public void onDestroy() {
        running = false;
        releaseCapture();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}