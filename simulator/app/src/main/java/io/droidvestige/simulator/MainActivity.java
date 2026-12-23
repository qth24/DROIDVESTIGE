package io.droidvestige.simulator;

import android.app.Activity;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.util.Log;
import android.widget.TextView;

/**
 * Benign simulator. It opens idle, so that the collector can attach first, and runs a scenario
 * only when the collector asks for one. It refuses to do anything outside an Android emulator.
 */
public class MainActivity extends Activity {
    private TextView status;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        status = new TextView(this);
        status.setPadding(48, 160, 48, 48);
        status.setTextSize(18);
        setContentView(status);
        show(isEmulator() ? "Ready. Waiting for the collector."
                : "This app only runs in an Android emulator.");
        getFilesDir();  // creates the folder, which the collector must be able to watch
        handle(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        handle(intent);
    }

    private void handle(Intent intent) {
        String scenario = intent.getStringExtra("scenario");
        if (scenario == null || !isEmulator()) {
            return;
        }
        long seed = intent.getLongExtra("seed", 0);
        show("Running " + scenario);
        new Thread(() -> {
            try {
                new Scenario(getApplicationContext(), seed).run(scenario);
                Log.i(Scenario.ORACLE, "done");
                runOnUiThread(() -> show("Done: " + scenario));
            } catch (Exception e) {
                Log.e(Scenario.ORACLE, "failed " + e);
                runOnUiThread(() -> show("Failed: " + e));
            }
        }, "scenario").start();
    }

    private void show(String text) {
        status.setText(text);
    }

    static boolean isEmulator() {
        return Build.HARDWARE.equals("ranchu") || Build.HARDWARE.equals("goldfish");
    }
}
