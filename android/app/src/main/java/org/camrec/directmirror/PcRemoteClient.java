package org.camrec.directmirror;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.content.ContentResolver;
import android.net.Uri;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.net.URL;
import java.net.ConnectException;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.Locale;
import java.util.Arrays;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentMap;
import java.util.concurrent.TimeUnit;
import java.util.function.BooleanSupplier;
import java.util.function.Consumer;

import org.json.JSONObject;

import javax.net.ssl.HostnameVerifier;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSession;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

final class PcRemoteClient {
    private static final int REMOTE_PORT = 28748;
    private static final int LOGIN_PORT = 28749;
    private static final ConcurrentMap<String, String> FINGERPRINT_ALIASES =
            new ConcurrentHashMap<>();

    private PcRemoteClient() {}

    static void streamScreen(
            String host,
            String fingerprint,
            String pin,
            BooleanSupplier active,
            Consumer<Bitmap> onFrame
    ) throws Exception {
        streamMjpeg(host, fingerprint, pin, "/v1/screen-stream", active, onFrame);
    }

    static void streamCamera(
            String host,
            String fingerprint,
            String pin,
            BooleanSupplier active,
            Consumer<Bitmap> onFrame
    ) throws Exception {
        streamMjpeg(host, fingerprint, pin, "/v1/camera-stream", active, onFrame);
    }

    private static void streamMjpeg(
            String host,
            String fingerprint,
            String pin,
            String endpoint,
            BooleanSupplier active,
            Consumer<Bitmap> onFrame
    ) throws Exception {
        HttpsURLConnection connection = open(host, fingerprint, pin, endpoint);
        try {
            connection.setRequestMethod("GET");
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw new IOException(readError(connection, status));
            }
            try (BufferedInputStream input =
                    new BufferedInputStream(connection.getInputStream())) {
                while (active.getAsBoolean()) {
                    String boundary = readLine(input);
                    if (boundary == null || !boundary.equals("--frame")) {
                        throw new IOException("The PC returned an invalid screen stream.");
                    }
                    int frameSize = -1;
                    String header;
                    while ((header = readLine(input)) != null && !header.isEmpty()) {
                        if (header.regionMatches(true, 0, "Content-Length:", 0, 15)) {
                            frameSize = Integer.parseInt(header.substring(15).trim());
                        }
                    }
                    if (frameSize <= 0 || frameSize > 8 * 1024 * 1024) {
                        throw new IOException("The PC returned an invalid screen frame size.");
                    }
                    byte[] frame = readExact(input, frameSize);
                    Bitmap bitmap = BitmapFactory.decodeByteArray(frame, 0, frame.length);
                    if (bitmap == null) {
                        throw new IOException("The PC returned an invalid screen image.");
                    }
                    onFrame.accept(bitmap);
                    readLine(input);
                }
            }
        } finally {
            connection.disconnect();
        }
    }

    static String sendAction(
            String host, String fingerprint, String pin, JSONObject request
    ) throws Exception {
        return sendJson(host, fingerprint, pin, "/v1/action", request)
                .optString("message", "PC action completed.");
    }

    static JSONObject getWakeInfo(String host, String fingerprint, String pin)
            throws Exception {
        HttpsURLConnection connection = open(host, fingerprint, pin, "/v1/wake-info");
        connection.setRequestMethod("GET");
        connection.setReadTimeout((int) TimeUnit.SECONDS.toMillis(6));
        try {
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw new IOException(readError(connection, status));
            }
            try (InputStream input = connection.getInputStream();
                    ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[1024];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    output.write(buffer, 0, count);
                }
                return new JSONObject(output.toString(StandardCharsets.UTF_8));
            } catch (org.json.JSONException error) {
                throw new IOException("The PC returned invalid wake information.", error);
            }
        } finally {
            connection.disconnect();
        }
    }

    static void sendWakePacket(String macAddress, String broadcastAddress)
            throws IOException {
        if (macAddress == null || !macAddress.matches("(?i)([0-9a-f]{2}:){5}[0-9a-f]{2}")) {
            throw new IllegalArgumentException("The saved PC Wi-Fi MAC address is invalid.");
        }
        String[] octets = broadcastAddress == null ? new String[0]
                : broadcastAddress.split("\\.", -1);
        if (octets.length != 4) {
            throw new IllegalArgumentException("The saved local broadcast address is invalid.");
        }
        byte[] addressBytes = new byte[4];
        for (int index = 0; index < octets.length; index++) {
            try {
                int octet = Integer.parseInt(octets[index]);
                if (octet < 0 || octet > 255) {
                    throw new NumberFormatException();
                }
                addressBytes[index] = (byte) octet;
            } catch (NumberFormatException error) {
                throw new IllegalArgumentException(
                        "The saved local broadcast address is invalid.", error
                );
            }
        }

        byte[] mac = new byte[6];
        String[] macOctets = macAddress.split(":");
        for (int index = 0; index < mac.length; index++) {
            mac[index] = (byte) Integer.parseInt(macOctets[index], 16);
        }
        byte[] packetBytes = new byte[6 + 16 * mac.length];
        Arrays.fill(packetBytes, 0, 6, (byte) 0xff);
        for (int repeat = 0; repeat < 16; repeat++) {
            System.arraycopy(mac, 0, packetBytes, 6 + repeat * mac.length, mac.length);
        }

        InetAddress broadcast = InetAddress.getByAddress(addressBytes);
        try (DatagramSocket socket = new DatagramSocket()) {
            socket.setBroadcast(true);
            DatagramPacket packet = new DatagramPacket(
                    packetBytes, packetBytes.length, broadcast, 9
            );
            for (int attempt = 0; attempt < 3; attempt++) {
                socket.send(packet);
                if (attempt < 2) {
                    try {
                        Thread.sleep(100);
                    } catch (InterruptedException error) {
                        Thread.currentThread().interrupt();
                        throw new IOException("PC wake was interrupted.", error);
                    }
                }
            }
        }
    }

    static String runDiagnostic(
            String host, String fingerprint, String pin, String action
    ) throws Exception {
        JSONObject request = new JSONObject().put("action", action);
        return sendJson(host, fingerprint, pin, "/v1/diagnostics", request)
                .optString("output", "No diagnostic output.");
    }

    static String unlockPc(
            String host, String fingerprint, String pin, char[] password
    ) throws Exception {
        JSONObject request = new JSONObject();
        try {
            request.put("password", new String(password));
            return sendJson(
                    host, fingerprint, pin, "/v1/unlock", request,
                    (int) TimeUnit.SECONDS.toMillis(30)
            )
                    .optString("message", "Unlock request sent to the PC.");
        } finally {
            Arrays.fill(password, '\0');
            request.remove("password");
        }
    }

    static String loginAtLightdm(
            String host, String fingerprint, String pin, String username, char[] password
    ) throws Exception {
        JSONObject request = new JSONObject();
        try {
            request.put("username", username);
            request.put("password", new String(password));
            return sendJson(
                    host, fingerprint, pin, "/v1/login", request,
                    (int) TimeUnit.SECONDS.toMillis(35), LOGIN_PORT
            ).optString("message", "Login request sent to LightDM.");
        } finally {
            Arrays.fill(password, '\0');
            request.remove("username");
            request.remove("password");
        }
    }

    static String changePcPassword(
            String host,
            String fingerprint,
            String pin,
            char[] currentPassword,
            char[] newPassword,
            char[] confirmation
    ) throws Exception {
        JSONObject request = new JSONObject();
        try {
            request.put("current_password", new String(currentPassword));
            request.put("new_password", new String(newPassword));
            request.put("confirm_password", new String(confirmation));
            return sendJson(
                    host, fingerprint, pin, "/v1/password/change", request,
                    (int) TimeUnit.SECONDS.toMillis(75)
            )
                    .optString("message", "The PC account password was changed.");
        } finally {
            Arrays.fill(currentPassword, '\0');
            Arrays.fill(newPassword, '\0');
            Arrays.fill(confirmation, '\0');
            request.remove("current_password");
            request.remove("new_password");
            request.remove("confirm_password");
        }
    }

    static File downloadCamRecApk(
            String host, String fingerprint, String pin, File destination
    ) throws Exception {
        HttpsURLConnection connection = open(host, fingerprint, pin, "/v1/apk");
        connection.setRequestMethod("GET");
        connection.setReadTimeout((int) TimeUnit.SECONDS.toMillis(75));
        File temporary = new File(destination.getParentFile(), destination.getName() + ".part");
        Exception failure = null;
        try {
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw new IOException(readError(connection, status));
            }
            long advertisedSize = connection.getContentLengthLong();
            long maximumSize = 250L * 1024 * 1024;
            if (advertisedSize <= 0 || advertisedSize > maximumSize) {
                throw new IOException("The PC returned an invalid APK size.");
            }
            try (InputStream input = connection.getInputStream();
                    FileOutputStream output = new FileOutputStream(temporary)) {
                byte[] buffer = new byte[32 * 1024];
                long total = 0;
                int count;
                while ((count = input.read(buffer)) != -1) {
                    total += count;
                    if (total > maximumSize || total > advertisedSize) {
                        throw new IOException("The APK download exceeded its expected size.");
                    }
                    output.write(buffer, 0, count);
                }
                output.getFD().sync();
                if (total != advertisedSize) {
                    throw new IOException("The APK download was incomplete.");
                }
            }
            try (FileInputStream input = new FileInputStream(temporary)) {
                if (input.read() != 'P' || input.read() != 'K') {
                    throw new IOException("The PC response is not an APK archive.");
                }
            }
            Files.move(
                    temporary.toPath(), destination.toPath(),
                    StandardCopyOption.REPLACE_EXISTING
            );
            return destination;
        } catch (Exception error) {
            failure = error;
            throw error;
        } finally {
            connection.disconnect();
            if (temporary.exists() && !temporary.delete()) {
                IOException cleanupError =
                        new IOException("Could not remove the temporary APK download.");
                if (failure != null) {
                    failure.addSuppressed(cleanupError);
                } else {
                    throw cleanupError;
                }
            }
        }
    }

    static JSONObject getApps(
            String host, String fingerprint, String pin, String query
    ) throws Exception {
        String encodedQuery = URLEncoder.encode(query, StandardCharsets.UTF_8);
        HttpsURLConnection connection = open(
                host, fingerprint, pin, "/v1/apps?q=" + encodedQuery
        );
        try {
            connection.setRequestMethod("GET");
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw new IOException(readError(connection, status));
            }
            try (InputStream input = connection.getInputStream();
                    ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[2048];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    output.write(buffer, 0, count);
                }
                return new JSONObject(output.toString(StandardCharsets.UTF_8));
            } catch (org.json.JSONException error) {
                throw new IOException("The PC returned an invalid app list.", error);
            }
        } finally {
            connection.disconnect();
        }
    }

    static JSONObject getPcLocation(
            String host, String fingerprint, String pin
    ) throws Exception {
        HttpsURLConnection connection = open(host, fingerprint, pin, "/v1/location");
        try {
            connection.setRequestMethod("GET");
            connection.setReadTimeout((int) TimeUnit.SECONDS.toMillis(30));
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw new IOException(readError(connection, status));
            }
            try (InputStream input = connection.getInputStream();
                    ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[2048];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    output.write(buffer, 0, count);
                }
                JSONObject response = new JSONObject(output.toString(StandardCharsets.UTF_8));
                JSONObject location = response.optJSONObject("location");
                if (location == null) {
                    throw new IOException("The PC returned an invalid location response.");
                }
                return location;
            } catch (org.json.JSONException error) {
                throw new IOException("The PC returned an invalid location response.", error);
            }
        } finally {
            connection.disconnect();
        }
    }

    static JSONObject getPcFiles(
            String host, String fingerprint, String pin, String path, int offset
    ) throws Exception {
        String query = "?path=" + URLEncoder.encode(path, "UTF-8")
                + "&offset=" + offset;
        return getPcFileListing(host, fingerprint, pin, "/v1/files" + query);
    }

    static String createPcFolder(
            String host, String fingerprint, String pin, String parent, String name
    ) throws Exception {
        JSONObject request = new JSONObject().put("parent", parent).put("name", name);
        return mutatePcFiles(host, fingerprint, pin, "/v1/files/mkdir", request);
    }

    static String deletePcFile(
            String host, String fingerprint, String pin, String path
    ) throws Exception {
        JSONObject request = new JSONObject().put("path", path);
        return mutatePcFiles(host, fingerprint, pin, "/v1/files/delete", request);
    }

    static String uninstallPcApp(
            String host, String fingerprint, String pin, String appId
    ) throws Exception {
        JSONObject request = new JSONObject().put("id", appId);
        return mutatePcFiles(host, fingerprint, pin, "/v1/apps/uninstall", request);
    }

    private static String mutatePcFiles(
            String host, String fingerprint, String pin, String endpoint,
            JSONObject request
    ) throws Exception {
        return sendJson(host, fingerprint, pin, endpoint, request)
                .optString("message", "PC operation completed.");
    }

    static JSONObject searchPcFiles(
            String host, String fingerprint, String pin, String query, int offset
    ) throws Exception {
        String encodedQuery = "?q=" + URLEncoder.encode(query, "UTF-8")
                + "&offset=" + offset;
        return getPcFileListing(
                host, fingerprint, pin, "/v1/files/search" + encodedQuery
        );
    }

    private static JSONObject getPcFileListing(
            String host, String fingerprint, String pin, String path
    ) throws Exception {
        HttpsURLConnection connection = open(host, fingerprint, pin, path);
        try {
            connection.setRequestMethod("GET");
            connection.setReadTimeout((int) TimeUnit.SECONDS.toMillis(30));
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw new IOException(readError(connection, status));
            }
            try (InputStream input = connection.getInputStream();
                    ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[4096];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    output.write(buffer, 0, count);
                }
                return new JSONObject(output.toString(StandardCharsets.UTF_8));
            } catch (org.json.JSONException error) {
                throw new IOException("The PC returned an invalid file list.", error);
            }
        } finally {
            connection.disconnect();
        }
    }

    static long downloadPcFile(
            String host, String fingerprint, String pin, String path,
            ContentResolver resolver, Uri destination
    ) throws Exception {
        String query = "?path=" + URLEncoder.encode(path, "UTF-8");
        HttpsURLConnection connection = open(
                host, fingerprint, pin, "/v1/files/download" + query
        );
        try {
            connection.setRequestMethod("GET");
            connection.setReadTimeout((int) TimeUnit.MINUTES.toMillis(5));
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw new IOException(readError(connection, status));
            }
            long expectedLength = connection.getContentLengthLong();
            long maxDownloadSize = 2L * 1024 * 1024 * 1024;
            if (expectedLength > maxDownloadSize) {
                throw new IOException("This PC file is larger than the 2 GB download limit.");
            }
            try (InputStream input = connection.getInputStream();
                    OutputStream output = resolver.openOutputStream(destination, "w")) {
                if (output == null) {
                    throw new IOException("Android could not open the selected save location.");
                }
                byte[] buffer = new byte[64 * 1024];
                long total = 0;
                int count;
                while ((count = input.read(buffer)) != -1) {
                    total += count;
                    if (total > maxDownloadSize) {
                        throw new IOException("This PC file is larger than the 2 GB download limit.");
                    }
                    output.write(buffer, 0, count);
                }
                if (expectedLength >= 0 && total != expectedLength) {
                    throw new IOException("The PC file download was incomplete.");
                }
                return total;
            }
        } finally {
            connection.disconnect();
        }
    }

    static JSONObject uploadPhoneFile(
            String host, String fingerprint, String pin, String directory,
            ContentResolver resolver, Uri source
    ) throws Exception {
        String name = null;
        long size = -1;
        try (android.database.Cursor cursor = resolver.query(
                source,
                new String[]{
                        android.provider.OpenableColumns.DISPLAY_NAME,
                        android.provider.OpenableColumns.SIZE
                },
                null, null, null
        )) {
            if (cursor != null && cursor.moveToFirst()) {
                int nameColumn = cursor.getColumnIndex(
                        android.provider.OpenableColumns.DISPLAY_NAME
                );
                int sizeColumn = cursor.getColumnIndex(
                        android.provider.OpenableColumns.SIZE
                );
                if (nameColumn >= 0) {
                    name = cursor.getString(nameColumn);
                }
                if (sizeColumn >= 0 && !cursor.isNull(sizeColumn)) {
                    size = cursor.getLong(sizeColumn);
                }
            }
        }
        if (name == null || name.trim().isEmpty()) {
            throw new IOException("Android could not read the selected file name.");
        }
        name = name.trim().replace('/', '_').replace('\\', '_');
        if (name.startsWith(".")) {
            name = "_" + name;
        }
        if (size < 0) {
            throw new IOException(
                    "This Android file provider does not report the file size; choose another file."
            );
        }
        long maxUploadSize = 2L * 1024 * 1024 * 1024;
        if (size > maxUploadSize) {
            throw new IOException("Phone-to-PC uploads are limited to 2 GB per file.");
        }
        String query = "?directory=" + URLEncoder.encode(directory, "UTF-8")
                + "&name=" + URLEncoder.encode(name, "UTF-8");
        HttpsURLConnection connection = open(
                host, fingerprint, pin, "/v1/files/upload" + query
        );
        try {
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setReadTimeout((int) TimeUnit.MINUTES.toMillis(5));
            connection.setRequestProperty("Content-Type", "application/octet-stream");
            connection.setFixedLengthStreamingMode(size);
            try (InputStream input = resolver.openInputStream(source);
                    OutputStream output = connection.getOutputStream()) {
                if (input == null) {
                    throw new IOException("Android could not open the selected phone file.");
                }
                byte[] buffer = new byte[64 * 1024];
                long remaining = size;
                while (remaining > 0) {
                    int count = input.read(buffer, 0, (int) Math.min(buffer.length, remaining));
                    if (count < 0) {
                        throw new IOException("The phone file changed during upload.");
                    }
                    output.write(buffer, 0, count);
                    remaining -= count;
                }
                if (input.read() != -1) {
                    throw new IOException("The phone file changed during upload.");
                }
            }
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw new IOException(readError(connection, status));
            }
            try (InputStream input = connection.getInputStream();
                    ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[2048];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    output.write(buffer, 0, count);
                }
                return new JSONObject(output.toString(StandardCharsets.UTF_8));
            } catch (org.json.JSONException error) {
                throw new IOException("The PC returned an invalid upload response.", error);
            }
        } finally {
            connection.disconnect();
        }
    }

    static String launchApp(
            String host, String fingerprint, String pin, String appId
    ) throws Exception {
        JSONObject request = new JSONObject().put("id", appId);
        return sendJson(host, fingerprint, pin, "/v1/apps/launch", request)
                .optString("message", "App launched on the PC.");
    }

    static JSONObject getWindows(
            String host, String fingerprint, String pin
    ) throws Exception {
        HttpsURLConnection connection = open(host, fingerprint, pin, "/v1/windows");
        try {
            connection.setRequestMethod("GET");
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw new IOException(readError(connection, status));
            }
            try (InputStream input = connection.getInputStream();
                    ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[2048];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    output.write(buffer, 0, count);
                }
                return new JSONObject(output.toString(StandardCharsets.UTF_8));
            } catch (org.json.JSONException error) {
                throw new IOException("The PC returned an invalid open-window list.", error);
            }
        } finally {
            connection.disconnect();
        }
    }

    static String closeWindow(
            String host, String fingerprint, String pin, String windowId
    ) throws Exception {
        JSONObject request = new JSONObject().put("id", windowId);
        return sendJson(host, fingerprint, pin, "/v1/windows/close", request)
                .optString("message", "Close requested on the PC.");
    }

    static String userMessage(Exception error) {
        if (error instanceof UnknownHostException) {
            return "PC address could not be found. Check the IP address and network.";
        }
        if (error instanceof ConnectException) {
            return "Can't reach the PC remote service. Check that AL-LINK is running and "
                    + "port 28748 is allowed through the firewall.";
        }
        if (error instanceof SocketTimeoutException) {
            return "The PC did not respond in time. Check the connection and try again.";
        }
        String message = error.getMessage();
        if (message != null && message.contains("PC pairing PIN was rejected")) {
            return "PC session PIN rejected. Enter the saved PC remote PIN shown by "
                    + "the receiver.";
        }
        if (message != null && message.contains("fingerprint mismatch")) {
            return "PC certificate fingerprint mismatch. Verify the fingerprint directly on the PC.";
        }
        if (message != null && message.contains("screen stream is already active")) {
            return "Another phone screen stream is active. Stop it before opening this live view.";
        }
        return message == null || message.isBlank()
                ? "PC remote request failed. Check the PC connection and try again."
                : message;
    }

    static String loginUserMessage(Exception error) {
        if (error instanceof ConnectException || error instanceof UnknownHostException) {
            return "Can't reach the startup-login service. Check that it is installed "
                    + "and TCP port 28749 is allowed through the PC firewall.";
        }
        if (error instanceof SocketTimeoutException) {
            return "The PC login screen did not respond in time. Check the PC and try again.";
        }
        return userMessage(error);
    }

    static boolean isRetryable(Exception error) {
        if (error instanceof ConnectException || error instanceof SocketTimeoutException
                || error instanceof UnknownHostException) {
            return true;
        }
        if (error instanceof IOException) {
            String message = error.getMessage();
            return message != null && (message.contains("screen stream ended")
                    || message.contains("frame was truncated")
                    || message.contains("timed out"));
        }
        return false;
    }

    private static JSONObject sendJson(
            String host, String fingerprint, String pin, String path, JSONObject request
    ) throws Exception {
        return sendJson(
                host, fingerprint, pin, path, request,
                (int) TimeUnit.SECONDS.toMillis(6)
        );
    }

    private static JSONObject sendJson(
            String host,
            String fingerprint,
            String pin,
            String path,
            JSONObject request,
            int readTimeoutMillis
    ) throws Exception {
        return sendJson(host, fingerprint, pin, path, request, readTimeoutMillis, REMOTE_PORT);
    }

    private static JSONObject sendJson(
            String host,
            String fingerprint,
            String pin,
            String path,
            JSONObject request,
            int readTimeoutMillis,
            int port
    ) throws Exception {
        HttpsURLConnection connection = open(host, fingerprint, pin, path, port);
        connection.setReadTimeout(readTimeoutMillis);
        try {
            byte[] body = request.toString().getBytes(StandardCharsets.UTF_8);
            connection.setRequestMethod("POST");
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            connection.setFixedLengthStreamingMode(body.length);
            try (OutputStream output = connection.getOutputStream()) {
                output.write(body);
            } finally {
                Arrays.fill(body, (byte) 0);
            }
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw new IOException(readError(connection, status));
            }
            try (InputStream input = connection.getInputStream();
                    ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[2048];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    output.write(buffer, 0, count);
                }
                return new JSONObject(output.toString(StandardCharsets.UTF_8));
            } catch (org.json.JSONException error) {
                throw new IOException("The PC returned an invalid response.", error);
            }
        } finally {
            connection.disconnect();
        }
    }

    static String normalizeFingerprint(String input) {
        return input.replace(":", "").replace(" ", "").trim().toLowerCase(Locale.ROOT);
    }

    private static HttpsURLConnection open(
            String host, String fingerprint, String pin, String path
    ) throws Exception {
        return open(host, fingerprint, pin, path, REMOTE_PORT);
    }

    private static HttpsURLConnection open(
            String host, String fingerprint, String pin, String path, int port
    ) throws Exception {
        String normalized = normalizeFingerprint(fingerprint);
        if (normalized.matches("[a-z]{5}")) {
            normalized = resolveFingerprintAlias(host, normalized, pin, port);
        }
        if (!normalized.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException(
                    "Enter the short PC code printed by the receiver."
            );
        }
        if (!pin.matches("[0-9]{6}")) {
            throw new IllegalArgumentException("Enter the six-digit PC remote session PIN.");
        }
        SSLContext context = SSLContext.getInstance("TLS");
        context.init(null, new TrustManager[]{new FingerprintTrustManager(normalized)}, null);
        HttpsURLConnection connection = (HttpsURLConnection)
                new URL("https://" + host + ":" + port + path).openConnection();
        connection.setSSLSocketFactory(context.getSocketFactory());
        connection.setHostnameVerifier(new PinnedHostnameVerifier());
        connection.setConnectTimeout((int) TimeUnit.SECONDS.toMillis(5));
        connection.setReadTimeout((int) TimeUnit.SECONDS.toMillis(6));
        connection.setRequestProperty("X-CAMREC-PIN", pin);
        connection.setRequestProperty("Cache-Control", "no-store");
        return connection;
    }

    private static String resolveFingerprintAlias(
            String host, String alias, String pin, int port
    ) throws Exception {
        if (!pin.matches("[0-9]{6}")) {
            throw new IllegalArgumentException("Enter the six-digit PC remote session PIN.");
        }
        String cacheKey = host + ":" + alias;
        String cachedFingerprint = FINGERPRINT_ALIASES.get(cacheKey);
        if (cachedFingerprint != null) {
            return cachedFingerprint;
        }

        SSLContext context = SSLContext.getInstance("TLS");
        context.init(null, new TrustManager[]{new X509TrustManager() {
            @Override
            public void checkClientTrusted(X509Certificate[] chain, String authType)
                    throws CertificateException {
                throw new CertificateException("Client certificates are not used.");
            }

            @Override
            public void checkServerTrusted(X509Certificate[] chain, String authType)
                    throws CertificateException {
                if (chain == null || chain.length == 0) {
                    throw new CertificateException("The PC did not provide a TLS certificate.");
                }
            }

            @Override
            public X509Certificate[] getAcceptedIssuers() {
                return new X509Certificate[0];
            }
        }}, null);

        HttpsURLConnection connection = (HttpsURLConnection) new URL(
                "https://" + host + ":" + port + "/v1/fingerprint/" + alias
        ).openConnection();
        connection.setSSLSocketFactory(context.getSocketFactory());
        connection.setHostnameVerifier((ignoredHost, session) -> true);
        connection.setInstanceFollowRedirects(false);
        connection.setConnectTimeout((int) TimeUnit.SECONDS.toMillis(5));
        connection.setReadTimeout((int) TimeUnit.SECONDS.toMillis(8));
        connection.setRequestProperty("X-CAMREC-PIN", pin);
        connection.setRequestProperty("Cache-Control", "no-store");
        try {
            int status = connection.getResponseCode();
            if (status < 200 || status >= 300) {
                throw new IOException(readError(connection, status));
            }
            byte[] encodedCertificate = connection.getServerCertificates()[0].getEncoded();
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(encodedCertificate);
            StringBuilder presentedFingerprint = new StringBuilder(64);
            for (byte value : digest) {
                presentedFingerprint.append(String.format(Locale.ROOT, "%02x", value & 0xff));
            }
            try (InputStream input = connection.getInputStream();
                    ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[1024];
                int count;
                while ((count = input.read(buffer)) != -1) {
                    if (output.size() + count > 4096) {
                        throw new IOException("The PC returned an oversized fingerprint response.");
                    }
                    output.write(buffer, 0, count);
                }
                JSONObject response = new JSONObject(output.toString(StandardCharsets.UTF_8));
                String resolvedAlias = response.optString("alias", "");
                String fingerprint = response.optString("fingerprint", "");
                if (!alias.equals(resolvedAlias)
                        || !fingerprint.matches("[0-9a-f]{64}")
                        || !MessageDigest.isEqual(
                                fingerprint.getBytes(StandardCharsets.US_ASCII),
                                presentedFingerprint.toString()
                                        .getBytes(StandardCharsets.US_ASCII)
                        )) {
                    throw new IOException(
                            "The PC fingerprint code did not match its presented certificate."
                    );
                }
                FINGERPRINT_ALIASES.put(cacheKey, fingerprint);
                return fingerprint;
            } catch (org.json.JSONException error) {
                throw new IOException("The PC returned an invalid fingerprint response.", error);
            }
        } finally {
            connection.disconnect();
        }
    }

    private static String readError(HttpsURLConnection connection, int status) {
        InputStream input = connection.getErrorStream();
        if (input == null) {
            return "PC remote request failed with HTTP " + status + ".";
        }
        try (InputStream error = input; ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[2048];
            int count;
            while ((count = error.read(buffer)) != -1) {
                output.write(buffer, 0, count);
            }
            JSONObject response = new JSONObject(
                    output.toString(StandardCharsets.UTF_8)
            );
            return response.optString("error", "PC remote request failed.");
        } catch (IOException | org.json.JSONException error) {
            return "PC remote request failed with HTTP " + status + ".";
        }
    }

    private static String readLine(InputStream input) throws IOException {
        ByteArrayOutputStream line = new ByteArrayOutputStream();
        int value;
        while ((value = input.read()) != -1) {
            if (value == '\n') {
                byte[] bytes = line.toByteArray();
                int length = bytes.length > 0 && bytes[bytes.length - 1] == '\r'
                        ? bytes.length - 1 : bytes.length;
                return new String(bytes, 0, length, StandardCharsets.US_ASCII);
            }
            if (line.size() >= 1024) {
                throw new IOException("The PC screen stream header was too long.");
            }
            line.write(value);
        }
        return null;
    }

    private static byte[] readExact(InputStream input, int size) throws IOException {
        byte[] result = new byte[size];
        int offset = 0;
        while (offset < size) {
            int count = input.read(result, offset, size - offset);
            if (count < 0) {
                throw new IOException("The PC screen frame was truncated.");
            }
            offset += count;
        }
        return result;
    }

    private static final class FingerprintTrustManager implements X509TrustManager {
        private final String expected;

        FingerprintTrustManager(String expected) {
            this.expected = expected;
        }

        @Override
        public void checkClientTrusted(X509Certificate[] chain, String authType)
                throws CertificateException {
            throw new CertificateException("Client certificates are not used.");
        }

        @Override
        public void checkServerTrusted(X509Certificate[] chain, String authType)
                throws CertificateException {
            if (chain == null || chain.length == 0) {
                throw new CertificateException("The PC did not provide a TLS certificate.");
            }
            try {
                byte[] digest = MessageDigest.getInstance("SHA-256")
                        .digest(chain[0].getEncoded());
                StringBuilder actual = new StringBuilder(64);
                for (byte value : digest) {
                    actual.append(String.format(Locale.ROOT, "%02x", value & 0xff));
                }
                if (!MessageDigest.isEqual(
                        actual.toString().getBytes(java.nio.charset.StandardCharsets.US_ASCII),
                        expected.getBytes(java.nio.charset.StandardCharsets.US_ASCII)
                )) {
                    throw new CertificateException(
                            "PC certificate fingerprint mismatch; verify it on the PC."
                    );
                }
            } catch (CertificateException error) {
                throw error;
            } catch (Exception error) {
                throw new CertificateException("Could not verify the PC certificate.", error);
            }
        }

        @Override
        public X509Certificate[] getAcceptedIssuers() {
            return new X509Certificate[0];
        }
    }

    private static final class PinnedHostnameVerifier implements HostnameVerifier {
        @Override
        public boolean verify(String host, SSLSession session) {
            return true;
        }
    }
}
