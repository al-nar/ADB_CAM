package org.camrec.directmirror;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Locale;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

final class ConnectionStore {
    private static final String PREFERENCES = "persistent_connection";
    private static final String KEY_ALIAS = "camrec_persistent_connection_pin";
    private static final String COMPUTERS_KEY = "saved_computers";
    private static final String ACTIVE_COMPUTER_KEY = "active_computer";
    private static final String PIN_KEY = "pin_ciphertext";
    private static final String REMOTE_PIN_KEY = "remote_pin_ciphertext";
    private static final String DRAFT_HOST_KEY = "draft_host";
    private static final String DRAFT_PORT_KEY = "draft_port";
    private static final String DRAFT_PIN_KEY = "draft_pin_ciphertext";
    private static final String REMOTE_FINGERPRINT_KEY = "remote_fingerprint";
    private static final String REMOTE_DRAFT_PIN_KEY = "remote_draft_pin_ciphertext";
    private static final String HOST_KEY = "host";
    private static final String PORT_KEY = "port";

    private ConnectionStore() {}

    static void save(Context context, String host, int port, String pin) {
        save(context, host, port, pin, "", null);
    }

    static void save(
            Context context, String host, int port, String pin,
            String fingerprint, String remotePin
    ) {
        try {
            SharedPreferences preferences = preferences(context);
            String id = profileId(host, port, fingerprint);
            JSONArray computers = readComputers(preferences);
            JSONObject computer = findComputer(computers, id);
            if (computer == null && fingerprint != null && !fingerprint.isEmpty()) {
                for (int i = 0; i < computers.length(); i++) {
                    JSONObject legacy = computers.optJSONObject(i);
                    if (legacy != null
                            && legacy.optString("id").startsWith("address:")
                            && host.equalsIgnoreCase(legacy.optString("host"))
                            && port == legacy.optInt("port")) {
                        computer = legacy;
                        computer.put("id", id);
                        break;
                    }
                }
            }
            if (computer == null) {
                computer = new JSONObject();
                computers.put(computer);
            }
            computer.put("id", id);
            computer.put("host", host);
            computer.put("port", port);
            computer.put("pin", encrypt(pin));
            if (fingerprint != null && !fingerprint.isEmpty()) {
                computer.put("fingerprint", fingerprint);
            }
            if (remotePin != null && remotePin.matches("[0-9]{6}")) {
                computer.put("remote_pin", encrypt(remotePin));
            }
            SharedPreferences.Editor editor = preferences.edit()
                    .putString(COMPUTERS_KEY, computers.toString())
                    .putString(ACTIVE_COMPUTER_KEY, id)
                    .putString(HOST_KEY, host)
                    .putInt(PORT_KEY, port)
                    .putString(PIN_KEY, encrypt(pin))
                    .remove(DRAFT_HOST_KEY)
                    .remove(DRAFT_PORT_KEY)
                    .remove(DRAFT_PIN_KEY);
            boolean saved = editor.commit();
            if (!saved) {
                throw new IllegalStateException("Could not write saved PC connection data.");
            }
        } catch (Exception error) {
            throw new IllegalStateException("Could not securely remember this PC.", error);
        }
    }

    static ArrayList<Computer> listComputers(Context context) {
        SharedPreferences preferences = preferences(context);
        JSONArray computers = readComputers(preferences);
        if (computers.length() == 0) {
            Credentials legacy = loadLegacyCredentials(preferences);
            if (legacy != null) {
                try {
                    String id = profileId(legacy.host, legacy.port, "");
                    JSONObject migrated = new JSONObject()
                            .put("id", id)
                            .put("host", legacy.host)
                            .put("port", legacy.port)
                            .put("pin", preferences.getString(PIN_KEY, null));
                    String fingerprint = preferences.getString(REMOTE_FINGERPRINT_KEY, "");
                    if (!fingerprint.isEmpty()) {
                        migrated.put("fingerprint", fingerprint);
                    }
                    String remotePin = preferences.getString(REMOTE_PIN_KEY, null);
                    if (remotePin != null) {
                        migrated.put("remote_pin", remotePin);
                    }
                    String remoteDraftPin = preferences.getString(REMOTE_DRAFT_PIN_KEY, null);
                    if (remoteDraftPin != null) {
                        migrated.put("remote_draft_pin", remoteDraftPin);
                    }
                    computers.put(migrated);
                    if (!preferences.edit()
                            .putString(COMPUTERS_KEY, computers.toString())
                            .putString(ACTIVE_COMPUTER_KEY, id)
                            .commit()) {
                        throw new IllegalStateException("Could not save the migrated PC.");
                    }
                } catch (JSONException error) {
                    throw new IllegalStateException("Could not migrate the saved PC.", error);
                }
            }
        }
        ArrayList<Computer> result = new ArrayList<>();
        for (int i = 0; i < computers.length(); i++) {
            JSONObject value = computers.optJSONObject(i);
            if (value == null) {
                continue;
            }
            try {
                result.add(new Computer(
                        value.getString("id"),
                        value.getString("host"),
                        value.getInt("port"),
                        decrypt(value.getString("pin")),
                        value.optString("fingerprint", ""),
                        decryptOptional(value.optString("remote_pin", null)),
                        decryptOptional(value.optString("remote_draft_pin", null)),
                        value.optString("remote_draft_fingerprint",
                                value.optString("fingerprint", ""))
                ));
            } catch (Exception error) {
                throw new IllegalStateException("Could not unlock a saved PC profile.", error);
            }
        }
        return result;
    }

    static Computer activeComputer(Context context) {
        String activeId = preferences(context).getString(ACTIVE_COMPUTER_KEY, "");
        ArrayList<Computer> computers = listComputers(context);
        for (Computer computer : computers) {
            if (computer.id.equals(activeId)) {
                return computer;
            }
        }
        return computers.isEmpty() ? null : computers.get(0);
    }

    static void selectComputer(Context context, String id) {
        SharedPreferences preferences = preferences(context);
        JSONArray computers = readComputers(preferences);
        JSONObject profile = findComputer(computers, id);
        if (profile != null) {
            if (!preferences.edit()
                    .putString(ACTIVE_COMPUTER_KEY, id)
                    .putString(HOST_KEY, profile.optString("host"))
                    .putInt(PORT_KEY, profile.optInt("port"))
                    .putString(PIN_KEY, profile.optString("pin"))
                    .putString(REMOTE_FINGERPRINT_KEY,
                            profile.optString("fingerprint", ""))
                    .putString(REMOTE_PIN_KEY, profile.optString("remote_pin", ""))
                    .putString(REMOTE_DRAFT_PIN_KEY,
                            profile.optString("remote_draft_pin", ""))
                    .commit()) {
                throw new IllegalStateException("Could not select the saved PC.");
            }
            return;
        }
        throw new IllegalArgumentException("The selected saved PC no longer exists.");
    }

    static void removeComputer(Context context, String id) {
        SharedPreferences preferences = preferences(context);
        JSONArray computers = readComputers(preferences);
        JSONArray remaining = new JSONArray();
        boolean found = false;
        for (int i = 0; i < computers.length(); i++) {
            JSONObject computer = computers.optJSONObject(i);
            if (computer != null) {
                if (id.equals(computer.optString("id"))) {
                    found = true;
                } else {
                    remaining.put(computer);
                }
            }
        }
        if (!found) {
            throw new IllegalArgumentException("The selected saved PC no longer exists.");
        }
        String activeId = preferences.getString(ACTIVE_COMPUTER_KEY, "");
        SharedPreferences.Editor editor = preferences.edit()
                .putString(COMPUTERS_KEY, remaining.toString());
        if (id.equals(activeId)) {
            if (remaining.length() == 0) {
                editor.remove(ACTIVE_COMPUTER_KEY)
                        .remove(HOST_KEY).remove(PORT_KEY).remove(PIN_KEY)
                        .remove(REMOTE_PIN_KEY).remove(REMOTE_FINGERPRINT_KEY)
                        .remove(REMOTE_DRAFT_PIN_KEY);
            } else {
                JSONObject next = remaining.optJSONObject(0);
                if (next != null) {
                    editor.putString(ACTIVE_COMPUTER_KEY, next.optString("id"))
                            .putString(HOST_KEY, next.optString("host"))
                            .putInt(PORT_KEY, next.optInt("port"))
                            .putString(PIN_KEY, next.optString("pin"))
                            .putString(REMOTE_FINGERPRINT_KEY,
                                    next.optString("fingerprint", ""))
                            .putString(REMOTE_PIN_KEY,
                                    next.optString("remote_pin", ""))
                            .putString(REMOTE_DRAFT_PIN_KEY,
                                    next.optString("remote_draft_pin", ""));
                }
            }
            editor.remove(DRAFT_HOST_KEY).remove(DRAFT_PORT_KEY).remove(DRAFT_PIN_KEY);
        }
        if (!editor.commit()) {
            throw new IllegalStateException("Could not remove the saved PC.");
        }
    }

    static Credentials load(Context context) {
        SharedPreferences preferences = preferences(context);
        String host = preferences.getString(HOST_KEY, null);
        String encoded = preferences.getString(PIN_KEY, null);
        int port = preferences.getInt(PORT_KEY, 0);
        if (host == null || encoded == null || port < 1 || port > 65535) {
            return null;
        }
        try {
            String pin = decrypt(encoded);
            if (!pin.matches("[0-9]{6}")) {
                throw new IllegalStateException("Saved PC pairing data is invalid.");
            }
            return new Credentials(host, port, pin);
        } catch (Exception error) {
            throw new IllegalStateException("Could not unlock saved PC connection data.", error);
        }
    }

    static void saveRemotePin(Context context, String pin) {
        if (pin == null || !pin.matches("[0-9]{6}")) {
            throw new IllegalArgumentException("The PC session PIN must contain 6 digits.");
        }
        try {
            SharedPreferences preferences = preferences(context);
            SharedPreferences.Editor editor = preferences.edit()
                    .putString(REMOTE_PIN_KEY, encrypt(pin))
                    .remove(REMOTE_DRAFT_PIN_KEY);
            Computer active = activeComputer(context);
            if (active != null) {
                JSONArray computers = readComputers(preferences);
                JSONObject profile = findComputer(computers, active.id);
                if (profile != null) {
                    profile.put("remote_pin", encrypt(pin));
                    profile.remove("remote_draft_pin");
                    editor.putString(COMPUTERS_KEY, computers.toString());
                }
            }
            editor.apply();
        } catch (Exception error) {
            throw new IllegalStateException("Could not securely remember the PC session.", error);
        }
    }

    static String loadRemotePin(Context context) {
        Computer active = activeComputer(context);
        if (active != null) {
            return active.remotePin;
        }
        String encoded = preferences(context).getString(REMOTE_PIN_KEY, null);
        if (encoded == null) {
            return null;
        }
        try {
            String pin = decrypt(encoded);
            return pin.matches("[0-9]{6}") ? pin : null;
        } catch (Exception error) {
            throw new IllegalStateException("Could not unlock the PC remote session.", error);
        }
    }

    static void saveDraft(Context context, String host, String port, String pin) {
        saveDraft(context, host, port, pin, false);
    }

    static void saveDraftImmediately(Context context, String host, String port, String pin) {
        saveDraft(context, host, port, pin, true);
    }

    private static void saveDraft(
            Context context, String host, String port, String pin, boolean immediate
    ) {
        try {
            SharedPreferences.Editor editor = preferences(context).edit()
                    .putString(DRAFT_HOST_KEY, host)
                    .putString(DRAFT_PORT_KEY, port);
            if (pin.isEmpty()) {
                editor.remove(DRAFT_PIN_KEY);
            } else {
                editor.putString(DRAFT_PIN_KEY, encrypt(pin));
            }
            if (immediate) {
                if (!editor.commit()) {
                    throw new IllegalStateException("Could not write the connection draft.");
                }
            } else {
                editor.apply();
            }
        } catch (Exception error) {
            throw new IllegalStateException("Could not save the connection draft.", error);
        }
    }

    static Draft loadDraft(Context context) {
        SharedPreferences preferences = preferences(context);
        String host = preferences.getString(DRAFT_HOST_KEY, "");
        String port = preferences.getString(DRAFT_PORT_KEY, "");
        String encryptedPin = preferences.getString(DRAFT_PIN_KEY, null);
        if (host.isEmpty() && port.isEmpty() && encryptedPin == null) {
            return null;
        }
        try {
            return new Draft(
                    host,
                    port,
                    encryptedPin == null ? "" : decrypt(encryptedPin)
            );
        } catch (Exception error) {
            throw new IllegalStateException("Could not unlock the connection draft.", error);
        }
    }

    static void saveRemoteDraft(Context context, String fingerprint, String pin) {
        saveRemoteDraft(context, fingerprint, pin, false);
    }

    static void saveRemoteDraftImmediately(
            Context context, String fingerprint, String pin
    ) {
        saveRemoteDraft(context, fingerprint, pin, true);
    }

    private static void saveRemoteDraft(
            Context context, String fingerprint, String pin, boolean immediate
    ) {
        try {
            SharedPreferences preferences = preferences(context);
            Computer active = activeComputer(context);
            SharedPreferences.Editor editor = preferences.edit()
                    .putString(REMOTE_FINGERPRINT_KEY, fingerprint);
            if (active != null) {
                JSONArray computers = readComputers(preferences);
                JSONObject profile = findComputer(computers, active.id);
                if (profile != null) {
                    profile.put("remote_draft_fingerprint", fingerprint);
                    if (pin.isEmpty()) {
                        profile.remove("remote_draft_pin");
                    } else {
                        profile.put("remote_draft_pin", encrypt(pin));
                    }
                    editor.putString(COMPUTERS_KEY, computers.toString());
                }
            } else if (pin.isEmpty()) {
                editor.remove(REMOTE_DRAFT_PIN_KEY);
            } else {
                editor.putString(REMOTE_DRAFT_PIN_KEY, encrypt(pin));
            }
            if (immediate) {
                if (!editor.commit()) {
                    throw new IllegalStateException("Could not write the remote PC draft.");
                }
            } else {
                editor.apply();
            }
        } catch (Exception error) {
            throw new IllegalStateException("Could not save the remote PC draft.", error);
        }
    }

    static RemoteDraft loadRemoteDraft(Context context) {
        Computer active = activeComputer(context);
        if (active != null) {
            return new RemoteDraft(active.remoteDraftFingerprint, active.remoteDraftPin);
        }
        SharedPreferences preferences = preferences(context);
        String fingerprint = preferences.getString(REMOTE_FINGERPRINT_KEY, "");
        String encryptedPin = preferences.getString(REMOTE_DRAFT_PIN_KEY, null);
        try {
            return new RemoteDraft(
                    fingerprint,
                    encryptedPin == null ? "" : decrypt(encryptedPin)
            );
        } catch (Exception error) {
            throw new IllegalStateException("Could not unlock the remote PC draft.", error);
        }
    }

    static void clear(Context context) {
        try {
            if (!preferences(context).edit().clear().commit()) {
                throw new IllegalStateException("Could not clear saved connection data.");
            }
            KeyStore keyStore = KeyStore.getInstance("AndroidKeyStore");
            keyStore.load(null);
            if (keyStore.containsAlias(KEY_ALIAS)) {
                keyStore.deleteEntry(KEY_ALIAS);
            }
        } catch (Exception error) {
            throw new IllegalStateException("Could not clear the saved PC key.", error);
        }
    }

    static void clearPhoneConnection(Context context) {
        Computer active = activeComputer(context);
        if (active != null) {
            removeComputer(context, active.id);
        } else if (!preferences(context).edit()
                .remove(HOST_KEY).remove(PORT_KEY).remove(PIN_KEY)
                .remove(DRAFT_HOST_KEY).remove(DRAFT_PORT_KEY).remove(DRAFT_PIN_KEY)
                .remove(REMOTE_PIN_KEY).remove(REMOTE_DRAFT_PIN_KEY)
                .commit()) {
            throw new IllegalStateException("Could not forget the saved phone pairing.");
        }
    }

    static boolean hasSavedConnection(Context context) {
        SharedPreferences preferences = preferences(context);
        if (readComputers(preferences).length() > 0) {
            return true;
        }
        return preferences.contains(HOST_KEY) || preferences.contains(DRAFT_HOST_KEY)
                || preferences.contains(PIN_KEY) || preferences.contains(DRAFT_PIN_KEY);
    }

    private static SharedPreferences preferences(Context context) {
        return context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE);
    }

    private static Credentials loadLegacyCredentials(SharedPreferences preferences) {
        String host = preferences.getString(HOST_KEY, null);
        String encoded = preferences.getString(PIN_KEY, null);
        int port = preferences.getInt(PORT_KEY, 0);
        if (host == null || encoded == null || port < 1 || port > 65535) {
            return null;
        }
        try {
            String pin = decrypt(encoded);
            return pin.matches("[0-9]{6}") ? new Credentials(host, port, pin) : null;
        } catch (Exception error) {
            throw new IllegalStateException("Could not unlock the saved PC connection.", error);
        }
    }

    private static JSONArray readComputers(SharedPreferences preferences) {
        String encoded = preferences.getString(COMPUTERS_KEY, "[]");
        try {
            return new JSONArray(encoded);
        } catch (JSONException error) {
            throw new IllegalStateException("Saved PC list is damaged.", error);
        }
    }

    private static JSONObject findComputer(JSONArray computers, String id) {
        for (int i = 0; i < computers.length(); i++) {
            JSONObject computer = computers.optJSONObject(i);
            if (computer != null && id.equals(computer.optString("id"))) {
                return computer;
            }
        }
        return null;
    }

    private static String profileId(String host, int port, String fingerprint) {
        if (fingerprint != null && !fingerprint.isEmpty()) {
            return "tls:" + fingerprint.toLowerCase(Locale.ROOT);
        }
        return "address:" + host.trim().toLowerCase(Locale.ROOT) + ":" + port;
    }

    private static String decryptOptional(String encoded) throws Exception {
        return encoded == null || encoded.isEmpty() ? "" : decrypt(encoded);
    }

    private static String encrypt(String value) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey());
        byte[] encrypted = cipher.doFinal(value.getBytes(StandardCharsets.US_ASCII));
        byte[] result = new byte[cipher.getIV().length + encrypted.length];
        System.arraycopy(cipher.getIV(), 0, result, 0, cipher.getIV().length);
        System.arraycopy(encrypted, 0, result, cipher.getIV().length, encrypted.length);
        return Base64.encodeToString(result, Base64.NO_WRAP);
    }

    private static String decrypt(String encoded) throws Exception {
        byte[] value = Base64.decode(encoded, Base64.NO_WRAP);
        int ivLength = 12;
        if (value.length <= ivLength) {
            throw new IllegalStateException("Saved connection data is incomplete.");
        }
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(
                Cipher.DECRYPT_MODE,
                getOrCreateKey(),
                new GCMParameterSpec(128, value, 0, ivLength)
        );
        return new String(
                cipher.doFinal(value, ivLength, value.length - ivLength),
                StandardCharsets.US_ASCII
        );
    }

    private static synchronized SecretKey getOrCreateKey() throws Exception {
        KeyStore keyStore = KeyStore.getInstance("AndroidKeyStore");
        keyStore.load(null);
        java.security.Key existing = keyStore.getKey(KEY_ALIAS, null);
        if (existing instanceof SecretKey) {
            return (SecretKey) existing;
        }
        KeyGenerator generator = KeyGenerator.getInstance(
                KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore"
        );
        generator.init(new KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT
        ).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build());
        return generator.generateKey();
    }

    static final class Credentials {
        final String host;
        final int port;
        final String pin;

        Credentials(String host, int port, String pin) {
            this.host = host;
            this.port = port;
            this.pin = pin;
        }
    }

    static final class Draft {
        final String host;
        final String port;
        final String pin;

        Draft(String host, String port, String pin) {
            this.host = host;
            this.port = port;
            this.pin = pin;
        }
    }

    static final class RemoteDraft {
        final String fingerprint;
        final String pin;

        RemoteDraft(String fingerprint, String pin) {
            this.fingerprint = fingerprint;
            this.pin = pin;
        }
    }

    static final class Computer {
        final String id;
        final String host;
        final int port;
        final String pin;
        final String remoteFingerprint;
        final String remotePin;
        final String remoteDraftPin;
        final String remoteDraftFingerprint;

        Computer(String id, String host, int port, String pin, String remoteFingerprint,
                String remotePin, String remoteDraftPin, String remoteDraftFingerprint) {
            this.id = id;
            this.host = host;
            this.port = port;
            this.pin = pin;
            this.remoteFingerprint = remoteFingerprint;
            this.remotePin = remotePin;
            this.remoteDraftPin = remoteDraftPin;
            this.remoteDraftFingerprint = remoteDraftFingerprint;
        }
    }
}
