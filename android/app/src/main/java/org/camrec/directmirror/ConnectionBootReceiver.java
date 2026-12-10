package org.camrec.directmirror;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.util.Log;

public final class ConnectionBootReceiver extends BroadcastReceiver {
    private static final String TAG = "CamRecPresence";

    @Override
    public void onReceive(Context context, Intent intent) {
        if (!Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) {
            return;
        }
        try {
            ConnectionStore.Credentials credentials = ConnectionStore.load(context);
            if (credentials != null) {
                PhonePresenceService.start(
                        context, credentials.host, credentials.port, credentials.pin,
                        context.getSharedPreferences(
                                MainActivity.CAMERA_PREFERENCES, Context.MODE_PRIVATE
                        ).getBoolean(MainActivity.CAMERA_REQUESTS_ENABLED, false)
                );
            }
        } catch (RuntimeException error) {
            Log.e(TAG, "Could not restore the saved computer connection.", error);
        }
    }
}
