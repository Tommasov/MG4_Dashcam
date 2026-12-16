package com.drivehub.kamera.dashcam;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

import com.drivehub.kamera.dev.DevRuntimeLog;

/**
 * START_CONTINUOUS and STOP_CONTINUOUS from MG4Control. See {@link RemoteSession}.
 *
 * <p>The filter also carries MG4Control's discovery action: that is how it finds the two
 * commands, by looking through the receivers that declare it.
 */
public class ContinuousRecordingReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (context == null || intent == null || intent.getAction() == null) {
            return;
        }
        String action = intent.getAction();
        String requestId = intent.getStringExtra("request_id");
        if (action.equals(RemoteSession.action(context, RemoteSession.START))) {
            RemoteSession.start(context, intent.getStringExtra("max_minutes"), requestId);
        } else if (action.equals(RemoteSession.action(context, RemoteSession.STOP))) {
            RemoteSession.stop(context, requestId);
        } else {
            DevRuntimeLog.add("ContinuousRecordingReceiver", "ignored " + action);
        }
    }
}
