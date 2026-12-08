package org.camrec.directmirror;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.util.Base64;
import android.graphics.Path;
import android.util.DisplayMetrics;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityEvent;

import java.util.Locale;

public final class PhoneControlService extends AccessibilityService {
    private static volatile PhoneControlService instance;

    static boolean dispatch(String message) {
        PhoneControlService service = instance;
        return service != null && service.handleCommand(message);
    }

    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        instance = this;
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
    }

    @Override
    public void onInterrupt() {
    }

    @Override
    public boolean onUnbind(android.content.Intent intent) {
        if (instance == this) {
            instance = null;
        }
        return super.onUnbind(intent);
    }

    @Override
    public void onDestroy() {
        if (instance == this) {
            instance = null;
        }
        super.onDestroy();
    }

    private boolean handleCommand(String message) {
        String[] parts = message.trim().split("\\s+");
        if (parts.length == 0) {
            return false;
        }
        switch (parts[0].toUpperCase(Locale.ROOT)) {
            case "BACK":
                return performGlobalAction(GLOBAL_ACTION_BACK);
            case "HOME":
                return performGlobalAction(GLOBAL_ACTION_HOME);
            case "RECENTS":
                return performGlobalAction(GLOBAL_ACTION_RECENTS);
            case "TAP":
                return parts.length == 3 && dispatchTap(parts[1], parts[2]);
            case "SWIPE":
                return parts.length == 6 && dispatchSwipe(
                        parts[1], parts[2], parts[3], parts[4], parts[5]
                );
            case "SCROLL":
                return parts.length == 2 && dispatchScroll(parts[1]);
            case "CLIPBOARD":
                return parts.length == 2 && setClipboard(parts[1]);
            case "TYPE":
                return parts.length == 2 && typeIntoFocusedField(parts[1]);
            default:
                return false;
        }
    }

    private boolean typeIntoFocusedField(String encoded) {
        if (encoded.length() > 24000) {
            return false;
        }
        try {
            byte[] bytes = Base64.decode(encoded, Base64.DEFAULT);
            if (bytes.length > 16000) {
                return false;
            }
            String text = new String(bytes, "UTF-8");
            android.view.accessibility.AccessibilityNodeInfo root = getRootInActiveWindow();
            if (root == null) {
                return false;
            }
            android.view.accessibility.AccessibilityNodeInfo focused =
                    root.findFocus(android.view.accessibility.AccessibilityNodeInfo.FOCUS_INPUT);
            if (focused == null) {
                return false;
            }
            ClipboardManager clipboard = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
            clipboard.setPrimaryClip(ClipData.newPlainText("Computer keyboard", text));
            return focused.performAction(
                    android.view.accessibility.AccessibilityNodeInfo.ACTION_PASTE
            );
        } catch (IllegalArgumentException | java.io.UnsupportedEncodingException error) {
            return false;
        }
    }

    private boolean setClipboard(String encoded) {
        try {
            String text = new String(Base64.decode(encoded, Base64.DEFAULT), "UTF-8");
            ClipboardManager clipboard = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
            clipboard.setPrimaryClip(ClipData.newPlainText("PC clipboard", text));
            return true;
        } catch (IllegalArgumentException | java.io.UnsupportedEncodingException error) {
            return false;
        }
    }

    private boolean dispatchTap(String x, String y) {
        try {
            float[] point = normalizedPoint(x, y);
            Path path = new Path();
            path.moveTo(point[0], point[1]);
            GestureDescription gesture = new GestureDescription.Builder()
                    .addStroke(new GestureDescription.StrokeDescription(path, 0, 90))
                    .build();
            return dispatchGesture(gesture, null, null);
        } catch (IllegalArgumentException error) {
            return false;
        }
    }

    private boolean dispatchSwipe(String x1, String y1, String x2, String y2, String durationText) {
        try {
            float[] start = normalizedPoint(x1, y1);
            float[] end = normalizedPoint(x2, y2);
            long duration = Math.max(100, Math.min(1500, Long.parseLong(durationText)));
            Path path = new Path();
            path.moveTo(start[0], start[1]);
            path.lineTo(end[0], end[1]);
            GestureDescription gesture = new GestureDescription.Builder()
                    .addStroke(new GestureDescription.StrokeDescription(path, 0, duration))
                    .build();
            return dispatchGesture(gesture, null, null);
        } catch (IllegalArgumentException error) {
            return false;
        }
    }

    private boolean dispatchScroll(String direction) {
        if (!"UP".equalsIgnoreCase(direction) && !"DOWN".equalsIgnoreCase(direction)) {
            return false;
        }
        DisplayMetrics metrics = new DisplayMetrics();
        ((WindowManager) getSystemService(WINDOW_SERVICE))
                .getDefaultDisplay().getRealMetrics(metrics);
        float centerX = metrics.widthPixels / 2f;
        float fromY = "UP".equalsIgnoreCase(direction)
                ? metrics.heightPixels * 0.75f : metrics.heightPixels * 0.25f;
        float toY = "UP".equalsIgnoreCase(direction)
                ? metrics.heightPixels * 0.25f : metrics.heightPixels * 0.75f;
        Path path = new Path();
        path.moveTo(centerX, fromY);
        path.lineTo(centerX, toY);
        GestureDescription gesture = new GestureDescription.Builder()
                .addStroke(new GestureDescription.StrokeDescription(path, 0, 350))
                .build();
        return dispatchGesture(gesture, null, null);
    }

    private float[] normalizedPoint(String xText, String yText) {
        int x = Integer.parseInt(xText);
        int y = Integer.parseInt(yText);
        if (x < 0 || x > 10000 || y < 0 || y > 10000) {
            throw new IllegalArgumentException("Invalid normalized screen coordinate.");
        }
        DisplayMetrics metrics = new DisplayMetrics();
        ((WindowManager) getSystemService(WINDOW_SERVICE))
                .getDefaultDisplay().getRealMetrics(metrics);
        return new float[]{
                metrics.widthPixels * x / 10000f,
                metrics.heightPixels * y / 10000f,
        };
    }
}