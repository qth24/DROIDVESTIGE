package io.droidvestige.simulator;

import android.content.Context;
import android.database.Cursor;
import android.provider.ContactsContract.Contacts;
import android.telephony.SmsManager;
import android.util.Log;

import java.io.File;
import java.io.IOException;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Random;

/**
 * Pair P7: read fake contacts, stage them in a file, read the file, send it, delete the file.
 * P7A sends over HTTP to the host computer. P7B sends an SMS from the emulator to itself.
 *
 * Two kinds of log line, with different roles:
 *   DVORACLE  the ground truth; only the evaluator uses it
 *   DVRT      what an API hook would have seen; this is evidence and can be masked
 */
final class Scenario {
    static final String ORACLE = "DVORACLE";
    private static final String RUNTIME = "DVRT";
    private static final String HOST = "http://10.0.2.2:8080/";  // the computer running the emulator
    private static final String EMULATOR_NUMBER = "5554";        // the emulator itself
    private static final String FAKE_PREFIX = "DV_";             // only contacts we created

    private final Context context;
    private final Random random;

    Scenario(Context context, long seed) {
        this.context = context;
        this.random = new Random(seed);
    }

    void run(String name) throws Exception {
        boolean http = name.equals("P7A");
        if (!http && !name.equals("P7B")) {
            throw new IllegalArgumentException("unknown scenario " + name);
        }
        File staged = new File(context.getFilesDir(), "staged.txt");

        begin("collect");
        String contacts = readFakeContacts();
        begin("stage");
        Files.write(staged.toPath(), contacts.getBytes(StandardCharsets.UTF_8));
        begin("reread");
        byte[] payload = Files.readAllBytes(staged.toPath());
        begin("send");
        if (http) {
            post(payload);
        } else {
            sms(new String(payload, StandardCharsets.UTF_8));
        }
        begin("delete");
        if (!staged.delete()) {
            throw new IOException("could not delete " + staged);
        }
    }

    /** Wait, then record the truth. The delay is drawn the same way in both halves of the pair. */
    private void begin(String step) throws InterruptedException {
        Thread.sleep(2000 + random.nextInt(4000));
        Log.i(ORACLE, "step " + step);
    }

    private String readFakeContacts() {
        StringBuilder names = new StringBuilder();
        Log.i(RUNTIME, "data.read contacts");
        try (Cursor c = context.getContentResolver().query(Contacts.CONTENT_URI,
                new String[]{Contacts.DISPLAY_NAME}, Contacts.DISPLAY_NAME + " LIKE ?",
                new String[]{FAKE_PREFIX + "%"}, null)) {
            while (c != null && c.moveToNext()) {
                String name = c.getString(0);
                if (name.startsWith(FAKE_PREFIX)) {
                    names.append(name).append('\n');
                }
            }
        }
        if (names.length() == 0) {
            throw new IllegalStateException("no fake contact found");
        }
        return names.toString();
    }

    private static void post(byte[] payload) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(HOST).openConnection();
        try {
            c.setConnectTimeout(5000);
            c.setReadTimeout(5000);
            c.setDoOutput(true);
            c.setFixedLengthStreamingMode(payload.length);
            c.getOutputStream().write(payload);
            if (c.getResponseCode() != 200) {
                throw new IOException("server answered " + c.getResponseCode());
            }
        } finally {
            c.disconnect();
        }
    }

    private void sms(String text) {
        Log.i(RUNTIME, "sms.send " + EMULATOR_NUMBER);
        context.getSystemService(SmsManager.class)
                .sendTextMessage(EMULATOR_NUMBER, null, text.trim(), null, null);
    }
}
