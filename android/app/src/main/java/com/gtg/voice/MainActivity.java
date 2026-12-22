package com.gtg.voice;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import okhttp3.HttpUrl;

public final class MainActivity extends Activity {
    private EditText address;
    private EditText device;
    private EditText credential;
    private TextView status;
    private Button connect;
    private Button disconnect;
    private VoiceSession session;
    private boolean visible;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        ScrollView scroll = new ScrollView(this);
        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        int inset = Math.round(24 * getResources().getDisplayMetrics().density);
        column.setPadding(inset, inset, inset, inset);
        scroll.setOnApplyWindowInsetsListener((view, windowInsets) -> {
            var bars = windowInsets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
            column.setPadding(inset + bars.left, inset + bars.top, inset + bars.right, inset + bars.bottom);
            return windowInsets;
        });
        scroll.addView(column);
        setContentView(scroll);

        TextView title = new TextView(this);
        title.setText("GTG Voice");
        title.setTextSize(26);
        column.addView(title);
        address = field(column, "Private relay HTTPS address", InputType.TYPE_TEXT_VARIATION_URI);
        device = field(column, "Device ID", InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        credential = field(column, "Device token", InputType.TYPE_TEXT_VARIATION_PASSWORD);
        credential.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        status = new TextView(this);
        status.setText("Disconnected");
        column.addView(status);
        connect = new Button(this);
        connect.setText("Connect");
        connect.setOnClickListener(v -> requestConnection());
        column.addView(connect);
        disconnect = new Button(this);
        disconnect.setText("Disconnect");
        disconnect.setOnClickListener(v -> stopSession("Disconnected"));
        disconnect.setEnabled(false);
        column.addView(disconnect);
    }

    private EditText field(LinearLayout container, String hint, int variation) {
        EditText field = new EditText(this);
        field.setHint(hint);
        field.setInputType(InputType.TYPE_CLASS_TEXT | variation);
        field.setSingleLine(true);
        field.setSaveEnabled(false);
        container.addView(field);
        return field;
    }

    private void requestConnection() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, 1);
            return;
        }
        startSession();
    }

    @Override
    public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request, permissions, results);
        if (request != 1) return;
        if (results.length == 1 && results[0] == PackageManager.PERMISSION_GRANTED) {
            connect.performClick();
        } else {
            status.setText("Microphone permission is required for in-app voice");
        }
    }

    private void startSession() {
        if (!visible || session != null) return;
        HttpUrl origin = HttpUrl.parse(address.getText().toString().trim());
        String id = device.getText().toString().trim();
        String token = credential.getText().toString().trim();
        if (origin == null || !origin.isHttps() || !origin.encodedPath().equals("/") ||
                !origin.username().isEmpty() || !origin.password().isEmpty() ||
                origin.query() != null || origin.fragment() != null ||
                !id.matches("[a-z0-9][a-z0-9-]{0,47}") || !token.matches("[A-Za-z0-9_-]{43}")) {
            status.setText("Enter a private HTTPS address, valid device ID and device token");
            return;
        }
        HttpUrl endpoint = origin.newBuilder().addPathSegments("v1/voice/device").addPathSegment(id).build();
        session = new VoiceSession((source, message, finished) -> runOnUiThread(() -> {
            if (session != source) return;
            if (finished) stopSession(message);
            else status.setText(message);
        }));
        connect.setEnabled(false);
        disconnect.setEnabled(true);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        status.setText("Connecting");
        session.connect(endpoint, token);
    }

    private void stopSession(String message) {
        VoiceSession old = session;
        session = null;
        if (old != null) old.stop();
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        status.setText(message);
        connect.setEnabled(true);
        disconnect.setEnabled(false);
    }

    @Override
    protected void onStart() {
        super.onStart();
        visible = true;
    }

    @Override
    protected void onStop() {
        visible = false;
        stopSession("Disconnected");
        credential.getText().clear();
        super.onStop();
    }
}
