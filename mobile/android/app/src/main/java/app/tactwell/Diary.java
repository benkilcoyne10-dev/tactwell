package app.tactwell;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.BatteryManager;
import android.os.Process;

/** What listening cost since the user pressed "Start a battery test": real numbers from this phone, no guesses. */
final class Diary {
    private long cpuSeen = Process.getElapsedCpuTime();

    /** Start counting again from now. */
    static void start(Context c) {
        Prefs.of(c).edit().putLong("d.at", System.currentTimeMillis()).putInt("d.battery", battery(c))
                .putBoolean("d.charged", charging(c)).putLong("d.cpu", 0).putLong("d.open", 0).putLong("d.model", 0)
                .putInt("d.wakes", 0).putInt("d.false", 0).apply();
    }

    static boolean started(Context c) {
        return Prefs.of(c).getLong("d.at", 0) > 0;
    }

    /** Add what happened since the last call: seconds with the microphone open, seconds the speech model worked on,
     *  wakes, and the ones that weren't meant. */
    void add(Context c, double open, double model, int wakes, int wrong) {
        long cpu = Process.getElapsedCpuTime();
        long used = cpu - cpuSeen;
        cpuSeen = cpu;
        if (!started(c)) return;
        SharedPreferences p = Prefs.of(c);
        p.edit().putLong("d.cpu", p.getLong("d.cpu", 0) + used).putLong("d.open", p.getLong("d.open", 0) + Math.round(open))
                .putLong("d.model", p.getLong("d.model", 0) + Math.round(model))
                .putInt("d.wakes", p.getInt("d.wakes", 0) + wakes).putInt("d.false", p.getInt("d.false", 0) + wrong)
                .putBoolean("d.charged", p.getBoolean("d.charged", false) || charging(c)).apply();
    }

    static String read(Context c) {
        SharedPreferences p = Prefs.of(c);
        long at = p.getLong("d.at", 0);
        if (at == 0) return "No battery test yet.";
        double hours = (System.currentTimeMillis() - at) / 3_600_000.0;
        int was = p.getInt("d.battery", 0);
        int now = battery(c);
        long open = p.getLong("d.open", 0);
        String out = String.format(java.util.Locale.getDefault(),
                "%.1f hours: battery %d%% to %d%%.\nMicrophone open %.1f hours, speech model busy %.1f minutes, "
                        + "processor time %.1f minutes.\nWoke %d times, %d of them by mistake.",
                hours, was, now, open / 3600.0, p.getLong("d.model", 0) / 60.0, p.getLong("d.cpu", 0) / 60_000.0,
                p.getInt("d.wakes", 0), p.getInt("d.false", 0));
        return p.getBoolean("d.charged", false) ? out + "\nThe phone was on a charger, so the battery number says nothing." : out;
    }

    static int battery(Context c) {
        return c.getSystemService(BatteryManager.class).getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY);
    }

    static boolean charging(Context c) {
        return c.getSystemService(BatteryManager.class).isCharging();
    }
}
