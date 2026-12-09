package org.camrec.directmirror;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.ImageFormat;
import android.hardware.camera2.CameraAccessException;
import android.hardware.camera2.CameraCaptureSession;
import android.hardware.camera2.CameraCharacteristics;
import android.hardware.camera2.CameraDevice;
import android.hardware.camera2.CameraManager;
import android.hardware.camera2.CaptureRequest;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.Build;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.util.Size;
import android.util.Range;
import android.view.Surface;

import java.io.DataOutputStream;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Comparator;
import java.util.concurrent.atomic.AtomicBoolean;

public final class CameraStreamService extends Service {
    private static final String CHANNEL_ID = "phone_camera_stream";
    private static final int NOTIFICATION_ID = 4104;
    private static final int STREAM_WIDTH = 1280;
    private static final int STREAM_HEIGHT = 720;
    private static final int SOCKET_BUFFER_SIZE = 128 * 1024;
    private static final String ACTION_START = "org.camrec.directmirror.CAMERA_START";
    private static final String ACTION_STOP = "org.camrec.directmirror.CAMERA_STOP";
    private static volatile CameraStreamService currentService;

    static void start(Service context, String host, int port, String token) {
        Intent intent = new Intent(context, CameraStreamService.class)
                .setAction(ACTION_START)
                .putExtra("host", host)
                .putExtra("port", port)
                .putExtra("token", token);
        context.startForegroundService(intent);
    }

    private final AtomicBoolean streaming = new AtomicBoolean();
    private HandlerThread cameraThread;
    private Handler cameraHandler;
    private CameraDevice camera;
    private CameraCaptureSession captureSession;
    private ImageReader imageReader;
    private Socket socket;
    private DataOutputStream output;
    private final Object frameLock = new Object();
    private byte[] pendingFrame;
    private Thread frameWriterThread;
    private String requestToken = "0";
    private CameraManager cameraManager;
    private Range<Integer> frameRateRange;
    private Size activeSize;
    private String requestedFacing = "back";
    private String activeFacing = "back";

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        currentService = this;
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (intent == null || !ACTION_START.equals(intent.getAction())) {
            stopSelf();
            return START_NOT_STICKY;
        }
        String host = intent.getStringExtra("host");
        String token = intent.getStringExtra("token");
        int port = intent.getIntExtra("port", 0);
        if (host == null || token == null || !token.matches("[0-9a-f]{32}")
                || port < 1 || port > 65535) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (!streaming.compareAndSet(false, true)) {
            PhonePresenceService.sendCameraStatus(token, "ERROR camera stream already active");
            return START_NOT_STICKY;
        }
        requestToken = token;
        try {
            startForeground(
                    NOTIFICATION_ID,
                    buildNotification("Connecting to desktop camera receiver"),
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA
            );
        } catch (RuntimeException error) {
            streaming.set(false);
            reportCameraStatus("ERROR camera service: " + error.getMessage());
            stopSelf();
            return START_NOT_STICKY;
        }
        cameraThread = new HandlerThread("camrec-camera-stream");
        cameraThread.start();
        cameraHandler = new Handler(cameraThread.getLooper());
        cameraHandler.post(() -> connectAndOpen(host, port, token));
        return START_NOT_STICKY;
    }

    private Notification buildNotification(String message) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(new NotificationChannel(
                    CHANNEL_ID, "Phone camera stream", NotificationManager.IMPORTANCE_LOW
            ));
        }
        Intent stop = new Intent(this, CameraStreamService.class).setAction(ACTION_STOP);
        PendingIntent stopPending = PendingIntent.getService(
                this, 4, stop,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
        Notification.Builder builder = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(this, CHANNEL_ID)
                : new Notification.Builder(this);
        return builder
                .setSmallIcon(android.R.drawable.ic_menu_camera)
                .setContentTitle("CAM_REC camera in use")
                .setContentText(message)
                .setOngoing(true)
                .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Stop camera", stopPending)
                .build();
    }

    private void connectAndOpen(String host, int port, String token) {
        try {
            socket = new Socket();
            socket.connect(new InetSocketAddress(host, port), 10000);
            socket.setSendBufferSize(SOCKET_BUFFER_SIZE);
            socket.setTcpNoDelay(true);
            socket.setSoTimeout(10000);
            DataOutputStream stream = new DataOutputStream(socket.getOutputStream());
            stream.write(("CAMREC-CAMERA/1 " + token + "\n")
                    .getBytes(StandardCharsets.US_ASCII));
            stream.flush();
            byte[] response = new byte[3];
            int offset = 0;
            while (offset < response.length) {
                int count = socket.getInputStream().read(response, offset, response.length - offset);
                if (count < 0) {
                    throw new IOException("Desktop closed the camera stream request.");
                }
                offset += count;
            }
            if (!Arrays.equals(response, "OK\n".getBytes(StandardCharsets.US_ASCII))) {
                throw new IOException("Desktop rejected the camera stream.");
            }
            socket.setSoTimeout(0);
            output = stream;
            frameWriterThread = new Thread(this::writePendingFrames, "camrec-camera-writer");
            frameWriterThread.setDaemon(true);
            frameWriterThread.start();
            openCamera();
        } catch (IOException | CameraAccessException | SecurityException error) {
            reportCameraStatus("ERROR " + error.getMessage());
            stopSelf();
        }
    }

    private void openCamera() throws CameraAccessException {
        cameraManager = getSystemService(CameraManager.class);
        if (cameraManager == null) {
            throw new CameraAccessException(CameraAccessException.CAMERA_ERROR,
                    "Camera service is unavailable.");
        }
        String selectedCamera = null;
        Size selectedSize = null;
        for (String id : cameraManager.getCameraIdList()) {
            CameraCharacteristics characteristics = cameraManager.getCameraCharacteristics(id);
            Integer lensFacing = characteristics.get(CameraCharacteristics.LENS_FACING);
            boolean matchesFacing = "front".equals(requestedFacing)
                    ? lensFacing != null
                            && lensFacing == CameraCharacteristics.LENS_FACING_FRONT
                    : lensFacing != null
                            && lensFacing == CameraCharacteristics.LENS_FACING_BACK;
            if (!matchesFacing) {
                continue;
            }
            StreamConfigurationMap map =
                    characteristics.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            if (map == null) {
                continue;
            }
            Size[] sizes = map.getOutputSizes(ImageFormat.JPEG);
            if (sizes == null || sizes.length == 0) {
                continue;
            }
            selectedCamera = id;
            Range<Integer>[] ranges =
                    characteristics.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES);
            frameRateRange = ranges == null ? null : Arrays.stream(ranges)
                    .filter(range -> range.getLower() <= 30 && range.getUpper() >= 30)
                    .min(Comparator.comparingInt(range -> range.getUpper()))
                    .orElseGet(() -> Arrays.stream(ranges)
                            .filter(range -> range.getLower() <= 15 && range.getUpper() >= 15)
                            .min(Comparator.comparingInt(range -> range.getUpper()))
                            .orElse(null));
            selectedSize = Arrays.stream(sizes)
                    .filter(size -> size.getWidth() <= STREAM_WIDTH
                            && size.getHeight() <= STREAM_HEIGHT)
                    .max(Comparator.comparingLong(size ->
                            (long) size.getWidth() * size.getHeight()))
                    .orElseGet(() -> Arrays.stream(sizes).min(Comparator.comparingLong(size ->
                            Math.abs((long) size.getWidth() * size.getHeight()
                                    - (long) STREAM_WIDTH * STREAM_HEIGHT)))
                            .orElse(sizes[0]));
            break;
        }
        if (selectedCamera == null || selectedSize == null) {
            throw new CameraAccessException(CameraAccessException.CAMERA_ERROR,
                    "No usable " + requestedFacing + " phone camera was found.");
        }
        activeFacing = requestedFacing;
        activeSize = selectedSize;
        imageReader = ImageReader.newInstance(
                selectedSize.getWidth(), selectedSize.getHeight(), ImageFormat.JPEG, 2
        );
        imageReader.setOnImageAvailableListener(this::sendLatestImage, cameraHandler);
        cameraManager.openCamera(selectedCamera, new CameraDevice.StateCallback() {
            @Override
            public void onOpened(CameraDevice device) {
                if (!streaming.get()) {
                    device.close();
                    return;
                }
                camera = device;
                createCaptureSession();
            }

            @Override
            public void onDisconnected(CameraDevice device) {
                device.close();
                stopSelf();
            }

            @Override
            public void onError(CameraDevice device, int error) {
                device.close();
                reportCameraStatus("ERROR phone camera error " + error);
                stopSelf();
            }
        }, cameraHandler);
    }

    private void createCaptureSession() {
        try {
            Size streamSize = activeSize;
            Surface surface = imageReader.getSurface();
            camera.createCaptureSession(
                    java.util.Collections.singletonList(surface),
                    new CameraCaptureSession.StateCallback() {
                        @Override
                        public void onConfigured(CameraCaptureSession session) {
                            if (!streaming.get()) {
                                session.close();
                                return;
                            }
                            captureSession = session;
                            try {
                                CaptureRequest.Builder request =
                                        camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
                                request.addTarget(surface);
                                request.set(CaptureRequest.CONTROL_MODE, CaptureRequest.CONTROL_MODE_AUTO);
                                request.set(CaptureRequest.JPEG_QUALITY, (byte) 70);
                                if (frameRateRange != null) {
                                    request.set(
                                            CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE,
                                            frameRateRange
                                    );
                                }

                                session.setRepeatingRequest(
                                        request.build(), null, cameraHandler
                                );
                                reportCameraStatus("READY " + streamSize.getWidth()
                                        + "x" + streamSize.getHeight());
                                updateNotification("Streaming "
                                        + streamSize.getWidth() + "x"
                                        + streamSize.getHeight() + " to CAM_REC");
                            } catch (CameraAccessException error) {
                                reportCameraStatus("ERROR " + error.getMessage());
                                stopSelf();
                            }
                        }

                        @Override
                        public void onConfigureFailed(CameraCaptureSession session) {
                            reportCameraStatus("ERROR camera session configuration failed");
                            stopSelf();
                        }
                    },
                    cameraHandler
            );
        } catch (CameraAccessException error) {
            reportCameraStatus("ERROR " + error.getMessage());
            stopSelf();
        }
    }

    static void requestFacingToggle() {
        CameraStreamService service = currentService;
        if (service == null) {
            PhonePresenceService.sendCameraStatus("Camera is not currently streaming.");
            return;
        }
        service.toggleFacing();
    }

    private void toggleFacing() {
        Handler handler = cameraHandler;
        if (handler == null || !streaming.get()) {
            PhonePresenceService.sendCameraStatus("Camera is not currently streaming.");
            return;
        }
        handler.post(() -> {
            String previousFacing = activeFacing;
            requestedFacing = "front".equals(activeFacing) ? "back" : "front";
            closeCameraResources();
            try {
                openCamera();
            } catch (CameraAccessException | SecurityException error) {
                requestedFacing = previousFacing;
                reportCameraStatus("ERROR could not switch camera: " + error.getMessage());
                try {
                    openCamera();
                } catch (CameraAccessException | SecurityException restoreError) {
                    reportCameraStatus("ERROR camera switch failed: "
                            + restoreError.getMessage());
                    stopSelf();
                }
            }
        });
    }

    private void closeCameraResources() {
        synchronized (frameLock) {
            pendingFrame = null;
        }
        if (captureSession != null) {
            captureSession.close();
            captureSession = null;
        }
        if (camera != null) {
            camera.close();
            camera = null;
        }
        if (imageReader != null) {
            imageReader.close();
            imageReader = null;
        }
        activeSize = null;
    }

    private void sendLatestImage(ImageReader reader) {
        try (Image image = reader.acquireLatestImage()) {
            if (image == null || output == null || !streaming.get()) {
                return;
            }
            ByteBuffer buffer = image.getPlanes()[0].getBuffer();
            int length = buffer.remaining();
            if (length <= 0 || length > 8 * 1024 * 1024) {
                return;
            }
            byte[] jpeg = new byte[length];
            buffer.get(jpeg);
            synchronized (frameLock) {
                pendingFrame = jpeg;
                frameLock.notifyAll();
            }
        }
    }

    private void writePendingFrames() {
        while (streaming.get()) {
            byte[] frame;
            synchronized (frameLock) {
                while (streaming.get() && pendingFrame == null) {
                    try {
                        frameLock.wait();
                    } catch (InterruptedException error) {
                        Thread.currentThread().interrupt();
                        return;
                    }
                }
                if (!streaming.get()) {
                    return;
                }
                frame = pendingFrame;
                pendingFrame = null;
            }
            try {
                DataOutputStream stream = output;
                if (stream == null) {
                    return;
                }
                synchronized (stream) {
                    stream.writeInt(frame.length);
                    stream.write(frame);
                    stream.flush();
                }
            } catch (IOException error) {
                if (streaming.get()) {
                    reportCameraStatus("ERROR stream disconnected");
                    stopSelf();
                }
                return;
            }
        }
    }

    private void updateNotification(String message) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.notify(NOTIFICATION_ID, buildNotification(message));
    }

    @Override
    public void onDestroy() {
        streaming.set(false);
        synchronized (frameLock) {
            pendingFrame = null;
            frameLock.notifyAll();
        }
        closeCameraResources();
        if (socket != null) {
            try {
                socket.close();
            } catch (IOException ignored) {
                // Closing the stream is best effort during service teardown.
            }
        }
        if (currentService == this) {
            currentService = null;
        }
        if (cameraThread != null) {
            cameraThread.quitSafely();
            cameraThread = null;
        }
        stopForeground(STOP_FOREGROUND_REMOVE);
        reportCameraStatus("STOPPED");
        super.onDestroy();
    }

    private void reportCameraStatus(String message) {
        PhonePresenceService.sendCameraStatus(requestToken, message);
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
