package org.camrec.directmirror;

import android.graphics.Bitmap;
import android.graphics.BitmapFactory;

import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URL;
import java.net.ConnectException;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.Locale;
import java.util.Arrays;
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
    private PcRemoteClient() {}

    static void streamScreen(
            String host,
            String fingerprint,
            String pin,
            BooleanSupplier active,
            Consumer<Bitmap> onFrame
    ) throws Exception {
        HttpsURLConnection connection = open(host, fingerprint, pin, "/v1/screen-stream");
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

    static void sendInput(
            String host, String fingerprint, String pin, JSONObject request
    ) throws Exception {
        sendJson(host, fingerprint, pin, "/v1/input", request);
    }

    static String sendAction(
            String host, String fingerprint, String pin, JSONObject request
    ) throws Exception {
        return sendJson(host, fingerprint, pin, "/v1/action", request)
                .optString("message", "PC action completed.");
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
            return sendJson(host, fingerprint, pin, "/v1/unlock", request)
                    .optString("message", "Unlock request sent to Linux.");
        } finally {
            Arrays.fill(password, '\0');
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
                    .optString("message", "Linux changed the account password.");
        } finally {
            Arrays.fill(currentPassword, '\0');
            Arrays.fill(newPassword, '\0');
            Arrays.fill(confirmation, '\0');
            request.remove("current_password");
            request.remove("new_password");
            request.remove("confirm_password");
        }
    }

    static JSONObject getApps(String host, String fingerprint, String pin) throws Exception {
        HttpsURLConnection connection = open(host, fingerprint, pin, "/v1/apps");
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
            return "Can't reach the PC remote service. Check that CAM_REC is running and "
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
        HttpsURLConnection connection = open(host, fingerprint, pin, path);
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
        String normalized = normalizeFingerprint(fingerprint);
        if (!normalized.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException(
                    "Enter the 64-character SHA-256 certificate fingerprint shown on the PC."
            );
        }
        if (!pin.matches("[0-9]{6}")) {
            throw new IllegalArgumentException("Enter the six-digit PC remote session PIN.");
        }
        SSLContext context = SSLContext.getInstance("TLS");
        context.init(null, new TrustManager[]{new FingerprintTrustManager(normalized)}, null);
        HttpsURLConnection connection = (HttpsURLConnection)
                new URL("https://" + host + ":28748" + path).openConnection();
        connection.setSSLSocketFactory(context.getSocketFactory());
        connection.setHostnameVerifier(new PinnedHostnameVerifier());
        connection.setConnectTimeout((int) TimeUnit.SECONDS.toMillis(5));
        connection.setReadTimeout((int) TimeUnit.SECONDS.toMillis(6));
        connection.setRequestProperty("X-CAMREC-PIN", pin);
        connection.setRequestProperty("Cache-Control", "no-store");
        return connection;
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
