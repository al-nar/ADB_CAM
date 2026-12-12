package org.camrec.directmirror;

import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.database.Cursor;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Environment;
import android.os.StatFs;
import android.provider.DocumentsContract;
import android.util.DisplayMetrics;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.IOException;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.zip.ZipFile;

final class PhoneFileAccess {
    static final String PREFERENCES = "camrec_shared_files";
    static final String TREE_URI = "tree_uri";
    private static final long MAX_TRANSFER_BYTES = 2L * 1024 * 1024 * 1024;
    private static final int LIST_PAGE_SIZE = 200;

    static final class Transfer {
        final Uri uri;
        final boolean upload;
        final String host;
        final int port;
        final String requestId;
        final String token;
        final long size;
        final String name;
        final File installFile;

        Transfer(
                Uri uri, boolean upload, String host, int port, String requestId,
                String token, long size, String name
        ) {
            this(uri, upload, host, port, requestId, token, size, name, null);
        }

        Transfer(
                Uri uri, boolean upload, String host, int port, String requestId,
                String token, long size, String name, File installFile
        ) {
            this.uri = uri;
            this.upload = upload;
            this.host = host;
            this.port = port;
            this.requestId = requestId;
            this.token = token;
            this.size = size;
            this.name = name;
            this.installFile = installFile;
        }

        boolean isInstallApk() {
            return installFile != null;
        }

        JSONObject readyResponse() throws Exception {
            return new JSONObject()
                    .put("ok", true)
                    .put("status", "ready")
                    .put("size", size)
                    .put("name", name);
        }
    }

    private PhoneFileAccess() {
    }

    static File terminalInstallFile(Context context) {
        return new File(context.getCacheDir(), "camrec-terminal-install.apk");
    }

    static boolean hasFolderAccess(Context context) {
        return context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
                .contains(TREE_URI);
    }

    static void saveFolderAccess(Context context, Uri treeUri) {
        context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
                .edit()
                .putString(TREE_URI, treeUri.toString())
                .apply();
    }

    static JSONObject execute(Context context, JSONObject request) throws Exception {
        String action = request.optString("operation", "");
        switch (action) {
            case "info":
                return deviceInfo(context);
            case "list":
                return list(context, request);
            case "mkdir":
                return createFolder(context, request);
            case "delete":
                return delete(context, request);
            case "rename":
                return rename(context, request);
            case "copy":
            case "move":
                return copyOrMove(context, request, action);
            default:
                throw new IOException("Unsupported phone-file action.");
        }
    }

    static Transfer prepareTransfer(
            Context context, JSONObject request, String requestId
    ) throws Exception {
        String operation = request.optString("operation", "");
        String host = request.getString("host");
        int port = request.getInt("port");
        String token = request.getString("token");
        if (port != 28747 || !token.matches("[0-9a-f]{48}")) {
            throw new IOException("Invalid file-transfer endpoint.");
        }
        if ("install-apk".equals(operation)) {
            String name = checkedName(request.getString("name"));
            if (!name.toLowerCase(Locale.ROOT).endsWith(".apk")) {
                throw new IOException("Choose a file with the .apk extension.");
            }
            long size = request.getLong("size");
            if (size <= 0 || size > 250L * 1024 * 1024) {
                throw new IOException("APK must be between 1 byte and 250 MiB.");
            }
            File installFile = terminalInstallFile(context);
            String expectedParent = context.getCacheDir().getCanonicalPath();
            if (!expectedParent.equals(installFile.getCanonicalFile().getParent())) {
                throw new IOException("APK destination is outside app storage.");
            }
            return new Transfer(
                    null, true, host, port, requestId, token, size, name, installFile
            );
        }
        Uri tree = requireTreeUri(context);
        if ("upload".equals(operation)) {
            String name = checkedName(request.getString("name"));
            long size = request.getLong("size");
            if (size < 0 || size > MAX_TRANSFER_BYTES) {
                throw new IOException("File is too large to transfer.");
            }
            String mime = request.optString("mime", "application/octet-stream");
            String parentId = request.getString("parentId");
            Uri parent = documentUri(tree, parentId);
            if (findChild(context, tree, parentId, name) != null) {
                throw new IOException("A file with that name already exists in this folder.");
            }
            Uri created = DocumentsContract.createDocument(
                    context.getContentResolver(), parent, mime, name
            );
            if (created == null) {
                throw new IOException("Android could not create the destination file.");
            }
            return new Transfer(created, true, host, port, requestId, token, size, name);
        }
        if ("download".equals(operation)) {
            Uri document = documentUri(tree, request.getString("documentId"));
            JSONObject metadata = documentMetadata(context, document);
            long size = metadata.optLong("size", -1);
            if (size < 0 || size > MAX_TRANSFER_BYTES) {
                throw new IOException("The phone did not provide a supported file size.");
            }
            return new Transfer(
                    document, false, host, port, requestId, token, size,
                    metadata.getString("name")
            );
        }
        throw new IOException("Unsupported file-transfer operation.");
    }

    static void transfer(Context context, Transfer transfer) throws Exception {
        try {
            try (Socket socket = new Socket()) {
                socket.connect(new InetSocketAddress(transfer.host, transfer.port), 10000);
                socket.setSoTimeout(30000);
                socket.setTcpNoDelay(true);
                OutputStream networkOutput = socket.getOutputStream();
                String handshake = "CAMREC-FILE/1 " + transfer.requestId + " "
                        + transfer.token + "\n";
                networkOutput.write(handshake.getBytes(StandardCharsets.US_ASCII));
                networkOutput.flush();
                byte[] response = new byte[3];
                int offset = 0;
                while (offset < response.length) {
                    int count = socket.getInputStream().read(
                            response, offset, response.length - offset
                    );
                    if (count < 0) {
                        throw new IOException("Desktop closed the file transfer.");
                    }
                    offset += count;
                }
                if (!"OK\n".equals(new String(response, StandardCharsets.US_ASCII))) {
                    throw new IOException("Desktop rejected the file transfer.");
                }
                if (transfer.upload) {
                    OutputStream target = transfer.isInstallApk()
                            ? new FileOutputStream(transfer.installFile, false)
                            : context.getContentResolver().openOutputStream(transfer.uri, "w");
                    try (InputStream input = socket.getInputStream();
                         OutputStream file = target) {
                        if (file == null) {
                            throw new IOException("Android could not write the destination file.");
                        }
                        copyExact(input, file, transfer.size);
                    }
                    if (transfer.isInstallApk()) {
                        validateApk(transfer.installFile);
                    }
                } else {
                    try (InputStream file = context.getContentResolver()
                                 .openInputStream(transfer.uri);
                         OutputStream output = networkOutput) {
                        if (file == null) {
                            throw new IOException("Android could not read the selected file.");
                        }
                        copyExact(file, output, transfer.size);
                        output.flush();
                    }
                }
            }
        } catch (Exception error) {
            if (transfer.isInstallApk()) {
                if (transfer.installFile.exists() && !transfer.installFile.delete()) {
                    error.addSuppressed(new IOException("Could not remove incomplete APK."));
                }
            } else if (transfer.upload) {
                try {
                    DocumentsContract.deleteDocument(
                            context.getContentResolver(), transfer.uri
                    );
                } catch (Exception cleanupError) {
                    error.addSuppressed(cleanupError);
                }
            }

            throw error;
        }
    }

    private static void validateApk(File apk) throws IOException {
        try (ZipFile archive = new ZipFile(apk)) {
            if (archive.getEntry("AndroidManifest.xml") == null) {
                throw new IOException("The selected file is not a valid Android APK.");
            }
        } catch (IOException error) {
            if (apk.exists() && !apk.delete()) {
                error.addSuppressed(new IOException("Could not remove invalid APK."));
            }
            throw error;
        }
    }

    private static void copyExact(InputStream input, OutputStream output, long size)
            throws IOException {
        byte[] buffer = new byte[64 * 1024];
        long remaining = size;
        while (remaining > 0) {
            int count = input.read(buffer, 0, (int) Math.min(buffer.length, remaining));
            if (count < 0) {
                throw new IOException("File ended before the advertised size.");
            }
            output.write(buffer, 0, count);
            remaining -= count;
        }
        output.flush();
    }

    private static JSONObject list(Context context, JSONObject request) throws Exception {
        Uri tree = requireTreeUri(context);
        String rootId = DocumentsContract.getTreeDocumentId(tree);
        String parentId = request.optString("parentId", rootId);
        int offset = Math.max(0, request.optInt("offset", 0));
        Uri children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, parentId);
        JSONArray entries = new JSONArray();
        int total = 0;
        boolean hasMore = false;
        try (Cursor cursor = context.getContentResolver().query(
                children,
                new String[]{
                        DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                        DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                        DocumentsContract.Document.COLUMN_MIME_TYPE,
                        DocumentsContract.Document.COLUMN_SIZE,
                        DocumentsContract.Document.COLUMN_LAST_MODIFIED,
                        DocumentsContract.Document.COLUMN_FLAGS
                },
                null,
                null,
                null
        )) {
            if (cursor == null) {
                throw new IOException("Android could not list this folder.");
            }
            while (cursor.moveToNext()) {
                if (total++ < offset) {
                    continue;
                }
                if (entries.length() >= LIST_PAGE_SIZE) {
                    hasMore = true;
                    break;
                }
                String mime = cursor.getString(2);
                entries.put(new JSONObject()
                        .put("id", cursor.getString(0))
                        .put("name", cursor.getString(1))
                        .put("mime", mime)
                        .put("directory", DocumentsContract.Document.MIME_TYPE_DIR.equals(mime))
                        .put("size", cursor.isNull(3) ? -1 : cursor.getLong(3))
                        .put("modified", cursor.isNull(4) ? 0 : cursor.getLong(4))
                        .put("flags", cursor.isNull(5) ? 0 : cursor.getInt(5)));
            }
        }
        return new JSONObject()
                .put("ok", true)
                .put("parentId", parentId)
                .put("rootId", rootId)
                .put("entries", entries)
                .put("nextOffset", offset + entries.length())
                .put("hasMore", hasMore);
    }

    private static JSONObject createFolder(Context context, JSONObject request)
            throws Exception {
        Uri tree = requireTreeUri(context);
        String parentId = request.getString("parentId");
        String name = checkedName(request.getString("name"));
        if (findChild(context, tree, parentId, name) != null) {
            throw new IOException("A folder or file with that name already exists.");
        }
        Uri created = DocumentsContract.createDocument(
                context.getContentResolver(),
                documentUri(tree, parentId),
                DocumentsContract.Document.MIME_TYPE_DIR,
                name
        );
        if (created == null) {
            throw new IOException("Android could not create the folder.");
        }
        return new JSONObject().put("ok", true)
                .put("id", DocumentsContract.getDocumentId(created));
    }

    private static JSONObject delete(Context context, JSONObject request) throws Exception {
        Uri document = documentUri(
                requireTreeUri(context), request.getString("documentId")
        );
        if (!DocumentsContract.deleteDocument(context.getContentResolver(), document)) {
            throw new IOException("Android could not delete the selected item.");
        }
        return new JSONObject().put("ok", true);
    }

    private static JSONObject rename(Context context, JSONObject request) throws Exception {
        Uri document = documentUri(
                requireTreeUri(context), request.getString("documentId")
        );
        Uri renamed = DocumentsContract.renameDocument(
                context.getContentResolver(),
                document,
                checkedName(request.getString("name"))
        );
        if (renamed == null) {
            throw new IOException("Android could not rename the selected item.");
        }
        return new JSONObject().put("ok", true)
                .put("id", DocumentsContract.getDocumentId(renamed));
    }

    private static JSONObject copyOrMove(
            Context context, JSONObject request, String action
    ) throws Exception {
        Uri tree = requireTreeUri(context);
        Uri source = documentUri(tree, request.getString("documentId"));
        Uri sourceParent = documentUri(tree, request.getString("sourceParentId"));
        Uri destination = documentUri(tree, request.getString("destinationParentId"));
        Uri result = "copy".equals(action)
                ? DocumentsContract.copyDocument(context.getContentResolver(), source, destination)
                : DocumentsContract.moveDocument(
                        context.getContentResolver(), source, sourceParent, destination
                );
        if (result == null) {
            throw new IOException("Android could not " + action + " the selected item.");
        }
        return new JSONObject().put("ok", true)
                .put("id", DocumentsContract.getDocumentId(result));
    }

    private static Uri findChild(Context context, Uri tree, String parentId, String name)
            throws Exception {
        Uri children = DocumentsContract.buildChildDocumentsUriUsingTree(tree, parentId);
        try (Cursor cursor = context.getContentResolver().query(
                children,
                new String[]{
                        DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                        DocumentsContract.Document.COLUMN_DISPLAY_NAME
                },
                null,
                null,
                null
        )) {
            if (cursor == null) {
                throw new IOException("Android could not inspect the destination folder.");
            }
            while (cursor.moveToNext()) {
                if (name.equals(cursor.getString(1))) {
                    return documentUri(tree, cursor.getString(0));
                }
            }
        }
        return null;
    }

    private static Uri requireTreeUri(Context context) throws IOException {
        String value = context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE)
                .getString(TREE_URI, null);
        if (value == null) {
            throw new IOException("Choose a shared-storage folder in CAM_REC first.");
        }
        return Uri.parse(value);
    }

    private static Uri documentUri(Uri tree, String documentId) {
        if (documentId == null || documentId.length() > 4096) {
            throw new IllegalArgumentException("Invalid document identifier.");
        }
        return DocumentsContract.buildDocumentUriUsingTree(tree, documentId);
    }

    private static String checkedName(String name) throws IOException {
        if (name == null || name.trim().isEmpty() || name.length() > 255
                || name.contains("/") || name.contains("\\")
                || name.equals(".") || name.equals("..")) {
            throw new IOException("Enter a valid file or folder name.");
        }
        return name;
    }

    private static JSONObject documentMetadata(Context context, Uri document)
            throws Exception {
        try (Cursor cursor = context.getContentResolver().query(
                document,
                new String[]{
                        DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                        DocumentsContract.Document.COLUMN_SIZE,
                        DocumentsContract.Document.COLUMN_MIME_TYPE
                },
                null,
                null,
                null
        )) {
            if (cursor == null || !cursor.moveToFirst()) {
                throw new IOException("Android could not find the selected file.");
            }
            return new JSONObject()
                    .put("name", cursor.getString(0))
                    .put("size", cursor.isNull(1) ? -1 : cursor.getLong(1))
                    .put("mime", cursor.getString(2));
        }
    }

    private static JSONObject deviceInfo(Context context) throws Exception {
        DisplayMetrics display = context.getResources().getDisplayMetrics();
        StatFs storage = new StatFs(Environment.getExternalStorageDirectory().getPath());
        Intent battery = context.registerReceiver(
                null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED)
        );
        int batteryLevel = -1;
        String batteryState = "unknown";
        if (battery != null) {
            int level = battery.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
            int scale = battery.getIntExtra(BatteryManager.EXTRA_SCALE, -1);
            if (level >= 0 && scale > 0) {
                batteryLevel = Math.round(level * 100f / scale);
            }
            int status = battery.getIntExtra(BatteryManager.EXTRA_STATUS, -1);
            if (status == BatteryManager.BATTERY_STATUS_CHARGING
                    || status == BatteryManager.BATTERY_STATUS_FULL) {
                batteryState = "charging";
            } else if (status == BatteryManager.BATTERY_STATUS_DISCHARGING) {
                batteryState = "discharging";
            }
        }
        String network = "offline";
        ConnectivityManager connectivity = context.getSystemService(ConnectivityManager.class);
        if (connectivity != null) {
            Network active = connectivity.getActiveNetwork();
            NetworkCapabilities capabilities =
                    active == null ? null : connectivity.getNetworkCapabilities(active);
            if (capabilities != null) {
                if (capabilities.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) {
                    network = "VPN";
                } else if (capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) {
                    network = "Wi-Fi";
                } else if (capabilities.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)) {
                    network = "mobile data";
                } else {
                    network = "connected";
                }
            }
        }
        long totalBytes = storage.getBlockSizeLong() * storage.getBlockCountLong();
        long availableBytes = storage.getBlockSizeLong() * storage.getAvailableBlocksLong();
        return new JSONObject()
                .put("manufacturer", Build.MANUFACTURER)
                .put("model", Build.MODEL)
                .put("android", Build.VERSION.RELEASE)
                .put("sdk", Build.VERSION.SDK_INT)
                .put("resolution", display.widthPixels + "x" + display.heightPixels)
                .put("density", String.format(Locale.ROOT, "%.2f", display.density))
                .put("storageTotal", totalBytes)
                .put("storageAvailable", availableBytes)
                .put("battery", batteryLevel)
                .put("batteryState", batteryState)
                .put("network", network)
                .put("ok", true);
    }
}
