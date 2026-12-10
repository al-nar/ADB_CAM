package org.camrec.directmirror;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;

import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

final class ConnectionStore {
    private static final String PREFERENCES = "persistent_connection";
    private static final String KEY_ALIAS = "camrec_persistent_connection_pin";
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
        try {
            boolean saved = preferences(context).edit()
                    .putString(HOST_KEY, host)
                    .putInt(PORT_KEY, port)
                    .putString(PIN_KEY, encrypt(pin))
                    .remove(DRAFT_HOST_KEY)
                    .remove(DRAFT_PORT_KEY)
                    .remove(DRAFT_PIN_KEY)
                    .commit();
            if (!saved) {
                throw new IllegalStateException("Could not write saved PC connection data.");
            }
        } catch (Exception error) {
            throw new IllegalStateException("Could not securely remember this PC.", error);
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
            preferences(context).edit()
                    .putString(REMOTE_PIN_KEY, encrypt(pin))
                    .remove(REMOTE_DRAFT_PIN_KEY)
                    .apply();
        } catch (Exception error) {
            throw new IllegalStateException("Could not securely remember the PC session.", error);
        }
    }

    static String loadRemotePin(Context context) {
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
            SharedPreferences.Editor editor = preferences(context).edit()
                    .putString(REMOTE_FINGERPRINT_KEY, fingerprint);
            if (pin.isEmpty()) {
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
        try {
            if (!preferences(context).edit()
                    .remove(HOST_KEY)
                    .remove(PORT_KEY)
                    .remove(PIN_KEY)
                    .remove(DRAFT_HOST_KEY)
                    .remove(DRAFT_PORT_KEY)
                    .remove(DRAFT_PIN_KEY)
                    .remove(REMOTE_PIN_KEY)
                    .remove(REMOTE_DRAFT_PIN_KEY)
                    .commit()) {
                throw new IllegalStateException("Could not forget the saved phone pairing.");
            }
        } catch (RuntimeException error) {
            throw new IllegalStateException("Could not forget the saved phone pairing.", error);
        }
    }

    static boolean hasSavedConnection(Context context) {
        SharedPreferences preferences = preferences(context);
        return preferences.contains(HOST_KEY) || preferences.contains(DRAFT_HOST_KEY)
                || preferences.contains(PIN_KEY) || preferences.contains(DRAFT_PIN_KEY);
    }

    private static SharedPreferences preferences(Context context) {
        return context.getSharedPreferences(PREFERENCES, Context.MODE_PRIVATE);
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
}
