package app.tactwell;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;

/** The app's own listening code on a PC, for bench.py: sound comes in, the speech model is asked over the same pipe. */
public final class Bench {
    public static void main(String[] a) throws Exception {
        DataInputStream in = new DataInputStream(new java.io.BufferedInputStream(System.in, 1 << 16));
        DataOutputStream out = new DataOutputStream(new java.io.BufferedOutputStream(System.out, 1 << 16));
        Ear.Model model = new Ear.Model() {
            @Override
            public void reset() {
                send('r', new short[0], 0);
            }

            @Override
            public String hear(short[] pcm, int n) {
                send('h', pcm, n);
                try {
                    return in.readUTF();
                } catch (java.io.IOException e) {
                    throw new IllegalStateException(e);
                }
            }

            private void send(char what, short[] pcm, int n) {
                try {
                    ByteBuffer b = ByteBuffer.allocate(n * 2).order(ByteOrder.LITTLE_ENDIAN);
                    for (int i = 0; i < n; i++) b.putShort(pcm[i]);
                    out.writeByte(what);
                    out.writeInt(n);
                    out.write(b.array());
                    out.flush();
                } catch (java.io.IOException e) {
                    throw new IllegalStateException(e);
                }
            }
        };
        java.util.List<String> names = java.util.List.of(a[0].split("\\|"));
        while (true) {
            int n = in.readInt();
            if (n < 0) return;
            byte[] raw = in.readNBytes(n * 2);
            short[] pcm = new short[n];
            ByteBuffer.wrap(raw).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer().get(pcm);
            Ear ear = new Ear(model, names);
            int sent = 0;
            for (int at = 0; at < n; at += Ear.BATCH) {
                short[] batch = java.util.Arrays.copyOfRange(pcm, at, Math.min(n, at + Ear.BATCH));
                if (ear.feed(batch, batch.length) != null) sent++;
            }
            // and the first stage alone, for its cost
            Gate gate = new Gate();
            long t = System.nanoTime();
            for (int at = 0; at + Ear.BATCH <= n; at += Ear.BATCH) gate.feed(java.util.Arrays.copyOfRange(pcm, at, at + Ear.BATCH), Ear.BATCH);
            long gateNs = System.nanoTime() - t;
            out.writeByte('d');
            out.writeInt(ear.wakes);
            out.writeInt(sent);
            out.writeLong(ear.modelSamples);
            out.writeLong(gateNs);
            out.flush();
        }
    }
}
