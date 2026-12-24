package com.drivehub.kamera.dashcam;

import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.SystemClock;

import com.drivehub.kamera.dev.DevRuntimeLog;
import com.drivehub.kamera.settings.UiPrefs;

import java.io.File;

/**
 * Recording asked for by another app for a limited time: MG4Control's car keeper, which locks
 * the car with the head unit on and wants the cameras running until it unlocks.
 *
 * <p>The contract is jamakr4's (issue #96 upstream): {@code START_CONTINUOUS} with
 * {@code max_minutes} and {@code request_id}, {@code STOP_CONTINUOUS}, and a
 * {@code RECORDING_STATE} broadcast back. The actions sit under this package's own prefix,
 * which is how MG4Control finds them.
 *
 * <p>It is not a second recorder. A session turns the ordinary loop on if it was off, keeps it
 * from pausing when the screen goes dark, keeps its own clips out of the rotation, and puts the
 * switch back where it found it when it ends. Same folder, same clips, same everything else:
 * the loop has been through months of driving and a second recording path would start at zero.
 *
 * <p>Everything lives in preferences, because the process can be killed in the middle and the
 * one thing that must not happen is a loop left on that the driver had switched off.
 */
public final class RemoteSession {
    private static final String TAG = "RemoteSession";

    public static final String START = "START_CONTINUOUS";
    public static final String STOP = "STOP_CONTINUOUS";
    public static final String STATE = "RECORDING_STATE";

    /** The contract's ceiling, and its default when the extra is missing or unreadable. */
    static final int MAX_MINUTES = 120;

    /**
     * Below this the session's clips go back into the rotation. A full stick stops everything,
     * the clip of the last minute included; losing the oldest clips of a long session is the
     * smaller loss, and the one the loop is built for.
     */
    private static final long PROTECT_MIN_FREE_BYTES = 1024L * 1024L * 1024L;

    private static final String KEY_ACTIVE = "remote_session_active";
    private static final String KEY_PREV_ENABLED = "remote_session_prev_enabled";
    private static final String KEY_START_ELAPSED = "remote_session_start_elapsed";
    private static final String KEY_START_WALL = "remote_session_start_wall";
    private static final String KEY_DEADLINE_ELAPSED = "remote_session_deadline_elapsed";
    private static final String KEY_REQUEST_ID = "remote_session_request_id";
    private static final String KEY_LAST_STATE = "remote_session_last_state";
    private static final String KEY_LAST_DIR = "remote_session_last_dir";
    private static final String KEY_DOT_HIDDEN_UNTIL = "remote_session_dot_hidden_until";

    /**
     * How long the status dot stays away after a STOP. Camping mode restarts the recording
     * every two hours with a STOP and a START three seconds apart, and the dot popping up in
     * that gap would be the one thing on a dark screen that moves.
     */
    private static final long DOT_GRACE_AFTER_STOP_MS = 15_000L;

    private RemoteSession() {
    }

    public static String action(Context context, String name) {
        return context.getPackageName() + ".action." + name;
    }

    public static boolean isActive(SharedPreferences prefs) {
        return prefs.getBoolean(KEY_ACTIVE, false);
    }

    /**
     * Whether the status dot keeps out of the way: while another app is recording through us,
     * and for a moment after it asks to stop. That app draws its own REC, and two badges for
     * one recording is one too many.
     */
    static boolean hidesStatusDot(SharedPreferences prefs) {
        if (isActive(prefs)) {
            return true;
        }
        long until = prefs.getLong(KEY_DOT_HIDDEN_UNTIL, 0L);
        if (until == 0L) {
            return false;
        }
        long now = SystemClock.elapsedRealtime();
        // The clock this is measured on starts again from zero at every cold start, and the
        // preference does not. A deadline written before the car was switched off reads as
        // being far in the future, and hid the dot at every start-up for as long as the head
        // unit had been on when MG4Control last stopped. A real one is never more than the
        // grace period away.
        if (until <= now || until - now > DOT_GRACE_AFTER_STOP_MS) {
            prefs.edit().remove(KEY_DOT_HIDDEN_UNTIL).apply();
            return false;
        }
        return true;
    }

    /**
     * Wall-clock start of the session whose clips are kept out of the rotation, or -1 when
     * nothing is to be kept: no session, or a medium too full to afford it.
     */
    static long protectedSinceWallMs(SharedPreferences prefs, File baseDir) {
        if (!isActive(prefs)) {
            return -1L;
        }
        long free = baseDir == null ? -1L : baseDir.getUsableSpace();
        if (free >= 0 && free < PROTECT_MIN_FREE_BYTES) {
            return -1L;
        }
        return prefs.getLong(KEY_START_WALL, -1L);
    }

    /** {@code START_CONTINUOUS}. A second START while one runs does not extend it. */
    public static synchronized void start(Context context, String maxMinutesExtra, String requestId) {
        SharedPreferences prefs = UiPrefs.getPrefs(context);
        if (isActive(prefs)) {
            DevRuntimeLog.add(TAG, "START while a session runs; deadline unchanged");
            // The last state is forgotten so that the answer below goes out even if unchanged.
            prefs.edit()
                    .putString(KEY_REQUEST_ID, requestId == null ? "" : requestId)
                    .remove(KEY_LAST_STATE)
                    .apply();
            // The service answers with the state it is in: started, if it is.
            RecordingService.startIfDashcamEnabled(context);
            return;
        }
        int minutes = parseMinutes(maxMinutesExtra);
        long now = SystemClock.elapsedRealtime();
        boolean wasEnabled = DashcamSettings.isEnabled(prefs);
        prefs.edit()
                .putBoolean(KEY_ACTIVE, true)
                .putBoolean(KEY_PREV_ENABLED, wasEnabled)
                .putLong(KEY_START_ELAPSED, now)
                .putLong(KEY_START_WALL, System.currentTimeMillis())
                .putLong(KEY_DEADLINE_ELAPSED, now + minutes * 60_000L)
                .putString(KEY_REQUEST_ID, requestId == null ? "" : requestId)
                .remove(KEY_LAST_STATE)
                .apply();
        DevRuntimeLog.add(TAG, "START for " + minutes + " min (request " + requestId
                + "); loop was " + (wasEnabled ? "on" : "off"));
        if (!wasEnabled) {
            DashcamSettings.setEnabled(prefs, true);
        }
        // Answered at once, before the cameras are up: the other side is waiting for a sign
        // of life, and the service reports started as soon as it is.
        send(context, prefs, "starting", "");
        RecordingService.startIfDashcamEnabled(context);
    }

    /** {@code STOP_CONTINUOUS}. Answered even when nothing runs, so the other side can close. */
    public static synchronized void stop(Context context, String requestId) {
        SharedPreferences prefs = UiPrefs.getPrefs(context);
        if (!isActive(prefs)) {
            DevRuntimeLog.add(TAG, "STOP with no session running");
            sendFinal(context, prefs, requestId, "not_running");
            return;
        }
        end(context, prefs, "stop_requested");
    }

    /** From the supervisor: the time asked for is over, or the session did not survive a reboot. */
    static synchronized void checkDeadline(Context context) {
        SharedPreferences prefs = UiPrefs.getPrefs(context);
        if (!isActive(prefs)) {
            return;
        }
        long now = SystemClock.elapsedRealtime();
        if (now < prefs.getLong(KEY_START_ELAPSED, 0L)) {
            end(context, prefs, "reboot");
        } else if (now >= prefs.getLong(KEY_DEADLINE_ELAPSED, 0L)) {
            end(context, prefs, "max_duration");
        }
    }

    /** At boot: a session cannot outlive the car being switched off. */
    public static synchronized void onBoot(Context context) {
        SharedPreferences prefs = UiPrefs.getPrefs(context);
        if (isActive(prefs)) {
            end(context, prefs, "reboot");
        }
    }

    /**
     * The driver touched the loop switch, or did something that turns it off. Whatever they
     * chose is the state to keep: the session lets go without putting anything back.
     */
    public static synchronized void userTookOver(Context context) {
        SharedPreferences prefs = UiPrefs.getPrefs(context);
        if (!isActive(prefs)) {
            return;
        }
        DevRuntimeLog.add(TAG, "loop switch changed by hand; session released");
        String requestId = prefs.getString(KEY_REQUEST_ID, "");
        clear(prefs);
        sendFinal(context, prefs, requestId, "user");
    }

    /** Every status the service publishes, translated for the other side while a session runs. */
    static void onStatus(Context context, String status, String lastError, File baseDir) {
        SharedPreferences prefs = UiPrefs.getPrefs(context);
        if (baseDir != null) {
            prefs.edit().putString(KEY_LAST_DIR, baseDir.getAbsolutePath()).apply();
        }
        if (!isActive(prefs)) {
            return;
        }
        String state;
        String reason = "";
        if (RecordingService.STATUS_STARTING.equals(status)) {
            state = "starting";
        } else if (RecordingService.STATUS_RECORDING.equals(status)) {
            state = "started";
        } else if (RecordingService.STATUS_PARTIAL.equals(status)) {
            state = "started";
            reason = "partial:" + lastError;
        } else if (RecordingService.STATUS_PAUSED_OEM.equals(status)) {
            state = "paused";
            reason = "oem_camera";
        } else if (RecordingService.STATUS_ERROR.equals(status)) {
            state = "error";
            reason = lastError == null ? "" : lastError;
        } else {
            state = "stopped";
            reason = "loop_off";
        }
        // Only changes. The service republishes the same status every few seconds, and the
        // other side keeps a clock that restarts on each state it hears.
        if (state.equals(prefs.getString(KEY_LAST_STATE, null))) {
            return;
        }
        send(context, prefs, state, reason);
    }

    private static void end(Context context, SharedPreferences prefs, String reason) {
        boolean wasEnabled = prefs.getBoolean(KEY_PREV_ENABLED, true);
        String requestId = prefs.getString(KEY_REQUEST_ID, "");
        long startedAt = prefs.getLong(KEY_START_ELAPSED, 0L);
        clear(prefs);
        if ("stop_requested".equals(reason)) {
            prefs.edit().putLong(KEY_DOT_HIDDEN_UNTIL,
                    SystemClock.elapsedRealtime() + DOT_GRACE_AFTER_STOP_MS).apply();
        }
        long minutes = Math.max(0L, SystemClock.elapsedRealtime() - startedAt) / 60_000L;
        DevRuntimeLog.add(TAG, "session over (" + reason + ") after ~" + minutes
                + " min; loop back " + (wasEnabled ? "on" : "off"));
        if (!wasEnabled) {
            DashcamSettings.setEnabled(prefs, false);
            // Only a running service needs telling, and at boot there is none: a plain
            // startService from a receiver would be refused there anyway.
            if (RecordingService.isRunning()) {
                RecordingService.stopIfRunning(context);
            }
        }
        sendFinal(context, prefs, requestId, reason);
    }

    private static void clear(SharedPreferences prefs) {
        prefs.edit()
                .remove(KEY_ACTIVE)
                .remove(KEY_PREV_ENABLED)
                .remove(KEY_START_ELAPSED)
                .remove(KEY_START_WALL)
                .remove(KEY_DEADLINE_ELAPSED)
                .remove(KEY_REQUEST_ID)
                .remove(KEY_LAST_STATE)
                .apply();
    }

    private static void send(Context context, SharedPreferences prefs, String state, String reason) {
        prefs.edit().putString(KEY_LAST_STATE, state).apply();
        broadcast(context, prefs, prefs.getString(KEY_REQUEST_ID, ""), state, reason);
    }

    private static void sendFinal(Context context, SharedPreferences prefs, String requestId,
                                  String reason) {
        broadcast(context, prefs, requestId, "stopped", reason);
    }

    private static void broadcast(Context context, SharedPreferences prefs, String requestId,
                                  String state, String reason) {
        String dirPath = prefs.getString(KEY_LAST_DIR, "");
        long free = -1L;
        if (dirPath != null && !dirPath.isEmpty()) {
            File dir = new File(dirPath);
            if (dir.isDirectory()) {
                free = dir.getUsableSpace();
            }
        }
        // No package: the other side registers at run time, and it comes in more than one
        // build (an offline one under its own id). The state says nothing private.
        Intent intent = new Intent(action(context, STATE))
                .putExtra("state", state)
                .putExtra("reason", reason == null ? "" : reason)
                .putExtra("directory", dirPath == null ? "" : dirPath)
                .putExtra("free_bytes", free)
                .putExtra("storage_level", storageLevel(free))
                .putExtra("request_id", requestId == null ? "" : requestId);
        try {
            context.sendBroadcast(intent);
        } catch (Throwable t) {
            DevRuntimeLog.add(TAG, "state broadcast failed: " + t);
            return;
        }
        DevRuntimeLog.add(TAG, "state " + state + (reason == null || reason.isEmpty() ? "" : " (" + reason + ")")
                + ", free " + (free < 0 ? "?" : (free / 1048576) + " MB"));
    }

    static String storageLevel(long freeBytes) {
        if (freeBytes < 0) {
            return "unknown";
        }
        long gib = 1024L * 1024L * 1024L;
        if (freeBytes < gib) {
            return "very_low";
        }
        if (freeBytes < 3 * gib) {
            return "low";
        }
        if (freeBytes < 9 * gib) {
            return "limited";
        }
        return "ok";
    }

    private static int parseMinutes(String extra) {
        int minutes = MAX_MINUTES;
        if (extra != null) {
            try {
                minutes = Integer.parseInt(extra.trim());
            } catch (NumberFormatException ignored) {
                minutes = MAX_MINUTES;
            }
        }
        if (minutes < 1 || minutes > MAX_MINUTES) {
            minutes = MAX_MINUTES;
        }
        return minutes;
    }
}
