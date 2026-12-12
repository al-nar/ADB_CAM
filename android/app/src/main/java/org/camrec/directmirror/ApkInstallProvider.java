package org.camrec.directmirror;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.IOException;

public final class ApkInstallProvider extends ContentProvider {
    private static final String APK_FILE_NAME = "camrec-update.apk";

    static Uri updateUri(android.content.Context context) {
        return apkUri(context, "update.apk");
    }

    static Uri terminalInstallUri(android.content.Context context) {
        return apkUri(context, "terminal-install.apk");
    }

    private static Uri apkUri(android.content.Context context, String path) {
        return new Uri.Builder()
                .scheme("content")
                .authority(context.getPackageName() + ".apkprovider")
                .appendPath(path)
                .build();
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public String getType(Uri uri) {
        return "application/vnd.android.package-archive";
    }

    @Override
    public Cursor query(
            Uri uri, String[] projection, String selection,
            String[] selectionArgs, String sortOrder
    ) {
        if (!isApkUri(uri)) {
            return null;
        }
        String[] columns = projection == null
                ? new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE}
                : projection;
        Object[] values = new Object[columns.length];
        File apk = apkFile(uri);
        for (int i = 0; i < columns.length; i++) {
            if (OpenableColumns.DISPLAY_NAME.equals(columns[i])) {
                values[i] = uri.getLastPathSegment();
            } else if (OpenableColumns.SIZE.equals(columns[i])) {
                values[i] = apk.isFile() ? apk.length() : 0L;
            }
        }
        android.database.MatrixCursor cursor =
                new android.database.MatrixCursor(columns, 1);
        cursor.addRow(values);
        return cursor;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode)
            throws FileNotFoundException {
        if (!isApkUri(uri) || !"r".equals(mode)) {
            throw new FileNotFoundException("APK update file not found.");
        }
        File apk = apkFile(uri);
        if (!apk.isFile()) {
            throw new FileNotFoundException("APK update file not found.");
        }
        try {
            String expectedParent = getContext().getCacheDir().getCanonicalPath();
            if (!expectedParent.equals(apk.getCanonicalFile().getParent())) {
                throw new FileNotFoundException("APK update file is outside the cache.");
            }
            return ParcelFileDescriptor.open(apk, ParcelFileDescriptor.MODE_READ_ONLY);
        } catch (IOException error) {
            FileNotFoundException failure =
                    new FileNotFoundException("Could not open the APK update file.");
            failure.initCause(error);
            throw failure;
        }
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        throw new UnsupportedOperationException("APK provider is read-only.");
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException("APK provider is read-only.");
    }

    @Override
    public int update(
            Uri uri, ContentValues values, String selection, String[] selectionArgs
    ) {
        throw new UnsupportedOperationException("APK provider is read-only.");
    }

    private boolean isApkUri(Uri uri) {
        return uri != null && getContext() != null
                && (getContext().getPackageName() + ".apkprovider").equals(uri.getAuthority())
                && uri.getPathSegments().size() == 1
                && ("update.apk".equals(uri.getLastPathSegment())
                || "terminal-install.apk".equals(uri.getLastPathSegment()));
    }

    private File apkFile(Uri uri) {
        String fileName = "update.apk".equals(uri.getLastPathSegment())
                ? APK_FILE_NAME : "camrec-terminal-install.apk";
        return new File(getContext().getCacheDir(), fileName);
    }
}
