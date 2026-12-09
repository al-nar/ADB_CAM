package org.camrec.directmirror;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.media.AudioManager;
import android.os.Build;
import android.os.Bundle;
import android.util.Base64;
import android.graphics.Path;
import android.util.DisplayMetrics;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityWindowInfo;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.accessibility.AccessibilityEvent;

import java.util.List;
import java.util.Locale;

public final class PhoneControlService extends AccessibilityService {
    private static volatile PhoneControlService instance;

    static boolean dispatch(String message) {
        PhoneControlService service = instance;
        return service != null && service.handleCommand(message);
    }

    static boolean isEnabled() {
        return instance != null;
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
            case "VOLUME_UP":
                return adjustMediaVolume(AudioManager.ADJUST_RAISE);
            case "VOLUME_DOWN":
                return adjustMediaVolume(AudioManager.ADJUST_LOWER);
            case "LOCK_SCREEN":
                return performGlobalAction(GLOBAL_ACTION_LOCK_SCREEN);
            case "TAP":
                return parts.length == 3 && dispatchTap(parts[1], parts[2]);
            case "SWIPE":
                return parts.length == 6 && dispatchSwipe(
                        parts[1], parts[2], parts[3], parts[4], parts[5]
                );
            case "SCROLL":
                if (parts.length == 4) {
                    return dispatchScroll(parts[1], parts[2], parts[3]);
                }
                return parts.length == 2
                        && dispatchScroll("5000", "5000", parts[1]);
            case "CLIPBOARD":
                return parts.length == 2 && setClipboard(parts[1]);
            case "TEXT":
                return parts.length == 2 && typeIntoFocusedField(parts[1]);
            case "EDIT_BACKSPACE":
                return editFocusedText("", EditAction.BACKSPACE);
            case "EDIT_DELETE":
                return editFocusedText("", EditAction.DELETE);
            case "EDIT_ENTER":
                return performFocusedImeAction();
            case "EDIT_NEWLINE":
                return editFocusedText("\n", EditAction.INSERT);
            case "SELECT_ALL":
                return selectFocusedText(0, -1);
            default:
                return false;
        }
    }

    private boolean adjustMediaVolume(int direction) {
        AudioManager audioManager = getSystemService(AudioManager.class);
        if (audioManager == null) {
            return false;
        }
        audioManager.adjustStreamVolume(
                AudioManager.STREAM_MUSIC,
                direction,
                AudioManager.FLAG_SHOW_UI
        );
        return true;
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
            return editFocusedText(new String(bytes, "UTF-8"), EditAction.INSERT);
        } catch (IllegalArgumentException | java.io.UnsupportedEncodingException error) {
            return false;
        }
    }

    private enum EditAction {
        INSERT,
        BACKSPACE,
        DELETE
    }

    private boolean editFocusedText(String insertion, EditAction action) {
        AccessibilityNodeInfo focused = focusedEditable();
        if (focused == null) {
            return false;
        }
        CharSequence current = focused.getText();
        String text = current == null ? "" : current.toString();
        int start = focused.getTextSelectionStart();
        int end = focused.getTextSelectionEnd();
        if (start < 0 || end < 0 || start > text.length() || end > text.length()) {
            start = end = text.length();
        }
        if (start > end) {
            int swap = start;
            start = end;
            end = swap;
        }

        if (action == EditAction.BACKSPACE && start == end && start > 0) {
            start = text.offsetByCodePoints(start, -1);
        } else if (action == EditAction.DELETE && start == end && end < text.length()) {
            end = text.offsetByCodePoints(end, 1);
        }
        String updated = text.substring(0, start) + insertion + text.substring(end);
        Bundle arguments = new Bundle();
        arguments.putCharSequence(
                AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, updated
        );
        if (!focused.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, arguments)) {
            return false;
        }
        selectFocusedText(start + insertion.length(), start + insertion.length());
        return true;
    }

    private boolean performFocusedImeAction() {
        AccessibilityNodeInfo focused = focusedEditable();
        if (focused == null) {
            return false;
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            int imeEnterAction =
                    AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.getId();
            if (focused.getActionList().stream().anyMatch(action -> action.getId() == imeEnterAction)) {
                return focused.performAction(imeEnterAction);
            }
        }
        return editFocusedText("\n", EditAction.INSERT);
    }

    private boolean selectFocusedText(int start, int end) {
        AccessibilityNodeInfo focused = focusedEditable();
        if (focused == null) {
            return false;
        }
        CharSequence text = focused.getText();
        int length = text == null ? 0 : text.length();
        if (end < 0) {
            end = length;
        }
        Bundle arguments = new Bundle();
        arguments.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, start);
        arguments.putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, end);
        return focused.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION, arguments);
    }

    private AccessibilityNodeInfo focusedEditable() {
        AccessibilityNodeInfo editable = findFocusedEditable(getRootInActiveWindow());
        if (editable != null) {
            return editable;
        }
        List<AccessibilityWindowInfo> windows = getWindows();
        for (AccessibilityWindowInfo window : windows) {
            if (!window.isFocused()) {
                continue;
            }
            editable = findFocusedEditable(window.getRoot());
            if (editable != null) {
                return editable;
            }
        }
        return null;
    }

    private AccessibilityNodeInfo findFocusedEditable(AccessibilityNodeInfo root) {
        if (root == null) {
            return null;
        }
        AccessibilityNodeInfo focused =
                root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT);
        if (isTextEntry(focused)) {
            return focused;
        }
        return findFocusedEditable(root, 0, new int[]{0});
    }

    private AccessibilityNodeInfo findFocusedEditable(
            AccessibilityNodeInfo node, int depth, int[] visited
    ) {
        if (node == null || depth > 20 || visited[0]++ > 500) {
            return null;
        }
        if (node.isFocused() && isTextEntry(node)) {
            return node;
        }
        for (int index = 0; index < node.getChildCount(); index++) {
            AccessibilityNodeInfo editable =
                    findFocusedEditable(node.getChild(index), depth + 1, visited);
            if (editable != null) {
                return editable;
            }
        }
        return null;
    }

    private boolean isTextEntry(AccessibilityNodeInfo node) {
        return node != null && (node.isEditable()
                || node.getActionList().stream().anyMatch(
                        action -> action.getId() == AccessibilityNodeInfo.ACTION_SET_TEXT
                ));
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

    private boolean dispatchScroll(String xText, String yText, String direction) {
        if (!"UP".equalsIgnoreCase(direction) && !"DOWN".equalsIgnoreCase(direction)) {
            return false;
        }
        float[] point;
        try {
            point = normalizedPoint(xText, yText);
        } catch (IllegalArgumentException error) {
            return false;
        }
        DisplayMetrics metrics = new DisplayMetrics();
        ((WindowManager) getSystemService(WINDOW_SERVICE))
                .getDefaultDisplay().getRealMetrics(metrics);
        float centerX = Math.max(metrics.widthPixels * 0.05f,
                Math.min(metrics.widthPixels * 0.95f, point[0]));
        float centerY = Math.max(metrics.heightPixels * 0.25f,
                Math.min(metrics.heightPixels * 0.75f, point[1]));
        float halfDistance = metrics.heightPixels * 0.18f;
        float fromY = centerY + ("UP".equalsIgnoreCase(direction) ? halfDistance : -halfDistance);
        float toY = centerY + ("UP".equalsIgnoreCase(direction) ? -halfDistance : halfDistance);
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