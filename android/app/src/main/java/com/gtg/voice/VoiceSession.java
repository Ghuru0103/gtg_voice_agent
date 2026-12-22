package com.gtg.voice;

import android.annotation.SuppressLint;
import android.media.AudioAttributes;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.AudioTrack;
import android.media.MediaRecorder;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import okhttp3.HttpUrl;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.WebSocket;
import okhttp3.WebSocketListener;
import okio.ByteString;

final class VoiceSession extends WebSocketListener {
    interface Status {
        void update(VoiceSession source, String message, boolean finished);
    }

    private static final int SAMPLE_RATE = 16_000;
    private static final int FRAME_BYTES = 640;
    private static final OkHttpClient HTTP = new OkHttpClient.Builder()
        .followRedirects(false)
        .followSslRedirects(false)
        .connectTimeout(6, TimeUnit.SECONDS)
        .pingInterval(5, TimeUnit.SECONDS)
        .build();

    private final Status status;
    private final AtomicBoolean active = new AtomicBoolean(true);
    private final AtomicBoolean ready = new AtomicBoolean();
    private final ArrayBlockingQueue<byte[]> incoming = new ArrayBlockingQueue<>(10);
    private volatile WebSocket connection;
    private AudioRecord microphone;
    private AudioTrack speaker;

    VoiceSession(Status status) {
        this.status = status;
    }

    void connect(HttpUrl endpoint, String token) {
        Request request = new Request.Builder().url(endpoint)
            .header("Authorization", "Bearer " + token).build();
        connection = HTTP.newWebSocket(request, this);
        if (!active.get()) connection.cancel();
    }

    @Override
    public void onMessage(WebSocket socket, String text) {
        if (!active.get()) return;
        if (text.equals("waiting") && !ready.get()) {
            status.update(this, "Waiting for voice agent", false);
        } else if (text.equals("ready") && ready.compareAndSet(false, true)) {
            startAudio(socket);
        } else {
            finish("Unexpected relay response");
        }
    }

    @Override
    public void onMessage(WebSocket socket, ByteString bytes) {
        if (active.get() && (!ready.get() || bytes.size() != FRAME_BYTES || !incoming.offer(bytes.toByteArray()))) {
            finish("Audio connection stopped");
        }
    }

    @Override
    public void onClosing(WebSocket socket, int code, String reason) {
        socket.close(1000, null);
        finish(code == 1008 ? "Session ended by relay policy" : "Session ended");
    }

    @Override
    public void onFailure(WebSocket socket, Throwable failure, Response response) {
        if (response != null) response.close();
        finish(response != null && response.code() == 401
            ? "Device ID or token was rejected" : "Could not connect to the private relay");
    }

    @SuppressLint("MissingPermission")
    private synchronized void startAudio(WebSocket socket) {
        if (!active.get()) return;
        try {
            int inputMask = AudioFormat.CHANNEL_IN_MONO;
            int outputMask = AudioFormat.CHANNEL_OUT_MONO;
            int encoding = AudioFormat.ENCODING_PCM_16BIT;
            int inputBuffer = AudioRecord.getMinBufferSize(SAMPLE_RATE, inputMask, encoding);
            int outputBuffer = AudioTrack.getMinBufferSize(SAMPLE_RATE, outputMask, encoding);
            if (inputBuffer <= 0 || outputBuffer <= 0) throw new IllegalStateException();
            microphone = new AudioRecord.Builder().setAudioSource(MediaRecorder.AudioSource.VOICE_COMMUNICATION)
                .setAudioFormat(format(inputMask)).setBufferSizeInBytes(Math.max(FRAME_BYTES * 4, inputBuffer)).build();
            speaker = new AudioTrack.Builder()
                .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                .setAudioFormat(format(outputMask)).setBufferSizeInBytes(Math.max(FRAME_BYTES * 4, outputBuffer)).build();
            if (microphone.getState() != AudioRecord.STATE_INITIALIZED ||
                speaker.getState() != AudioTrack.STATE_INITIALIZED) throw new IllegalStateException();
            microphone.startRecording();
            speaker.play();
            AudioRecord record = microphone;
            AudioTrack track = speaker;
            new Thread(() -> capture(socket, record), "gtg-microphone").start();
            new Thread(() -> playback(track), "gtg-speaker").start();
            status.update(this, "Connected · microphone on", false);
        } catch (RuntimeException failure) {
            finish("Could not start phone audio");
        }
    }

    private AudioFormat format(int mask) {
        return new AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT)
            .setSampleRate(SAMPLE_RATE).setChannelMask(mask).build();
    }

    private void capture(WebSocket socket, AudioRecord record) {
        byte[] frame = new byte[FRAME_BYTES];
        int offset = 0;
        try {
            while (active.get()) {
                int read = record.read(frame, offset, frame.length - offset, AudioRecord.READ_BLOCKING);
                if (read < 0) throw new IllegalStateException();
                offset += read;
                if (offset == frame.length) {
                    if (!active.get()) break;
                    if (socket.queueSize() > 10L * FRAME_BYTES || !socket.send(ByteString.of(frame))) {
                        throw new IllegalStateException();
                    }
                    offset = 0;
                }
            }
        } catch (RuntimeException failure) {
            finish("Microphone streaming stopped");
        }
    }

    private void playback(AudioTrack track) {
        try {
            while (active.get()) {
                byte[] frame = incoming.poll(100, TimeUnit.MILLISECONDS);
                if (frame == null || !active.get()) continue;
                int offset = 0;
                while (active.get() && offset < frame.length) {
                    int written = track.write(frame, offset, frame.length - offset, AudioTrack.WRITE_BLOCKING);
                    if (written <= 0) throw new IllegalStateException();
                    offset += written;
                }
            }
        } catch (InterruptedException failure) {
            Thread.currentThread().interrupt();
            finish("Audio playback stopped");
        } catch (RuntimeException failure) {
            finish("Audio playback stopped");
        }
    }

    void stop() {
        close();
    }

    private void finish(String message) {
        if (close()) status.update(this, message, true);
    }

    private synchronized boolean close() {
        if (!active.getAndSet(false)) return false;
        if (connection != null) connection.cancel();
        incoming.clear();
        if (microphone != null) {
            try { microphone.stop(); } catch (IllegalStateException ignored) { }
            microphone.release();
        }
        if (speaker != null) {
            try { speaker.stop(); } catch (IllegalStateException ignored) { }
            speaker.release();
        }
        return true;
    }
}
