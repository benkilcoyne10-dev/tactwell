package app.tactwell;

import android.app.UiModeManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.res.Configuration;
import android.database.Cursor;
import android.media.AudioManager;
import android.net.ConnectivityManager;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.net.RouteInfo;
import android.net.Uri;
import android.os.Build;
import android.os.PowerManager;

/** Charging, at home, driving, on a call: told by Android when they change, so nothing here ever polls. */
final class Surroundings {
    private static final String CAR_CHANGED = "androidx.car.app.connection.action.CAR_CONNECTION_UPDATED";
    private static final Uri CAR = Uri.parse("content://androidx.car.app.connection");

    private final Context c;
    private final Runnable changed;
    private final ConnectivityManager net;
    private volatile String wifi = "";

    private final BroadcastReceiver heard = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            changed.run();
        }
    };
    private final ConnectivityManager.NetworkCallback network = new ConnectivityManager.NetworkCallback() {
        @Override
        public void onLinkPropertiesChanged(Network n, LinkProperties p) {
            wifi = mark(p);
            changed.run();
        }

        @Override
        public void onLost(Network n) {
            wifi = "";
            changed.run();
        }
    };

    // before Android 13 there is no such flag, and a receiver is open to other apps anyway
    @android.annotation.SuppressLint("UnspecifiedRegisterReceiverFlag")
    Surroundings(Context c, Runnable changed) {
        this.c = c;
        this.changed = changed;
        net = c.getSystemService(ConnectivityManager.class);
        IntentFilter f = new IntentFilter();
        f.addAction(Intent.ACTION_POWER_CONNECTED);
        f.addAction(Intent.ACTION_POWER_DISCONNECTED);
        f.addAction(PowerManager.ACTION_POWER_SAVE_MODE_CHANGED);
        f.addAction(UiModeManager.ACTION_ENTER_CAR_MODE);
        f.addAction(UiModeManager.ACTION_EXIT_CAR_MODE);
        c.registerReceiver(heard, f);
        // Android Auto's own app sends this one, so it has to be open to other apps; all it does is look again
        if (Build.VERSION.SDK_INT >= 33) c.registerReceiver(heard, new IntentFilter(CAR_CHANGED), Context.RECEIVER_EXPORTED);
        else c.registerReceiver(heard, new IntentFilter(CAR_CHANGED));
        net.registerNetworkCallback(new NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build(), network);
    }

    void close() {
        c.unregisterReceiver(heard);
        net.unregisterNetworkCallback(network);
    }

    Rules.Now now() {
        Rules.Now now = new Rules.Now();
        now.charging = Diary.charging(c);
        now.home = !wifi.isEmpty() && wifi.equals(Prefs.home(c));
        now.driving = driving();
        now.call = call(c);
        now.saver = c.getSystemService(PowerManager.class).isPowerSaveMode();
        return now;
    }

    static boolean call(Context c) {
        int mode = c.getSystemService(AudioManager.class).getMode();
        return mode == AudioManager.MODE_IN_CALL || mode == AudioManager.MODE_IN_COMMUNICATION || mode == AudioManager.MODE_RINGTONE;
    }

    private boolean driving() {
        if (c.getSystemService(UiModeManager.class).getCurrentModeType() == Configuration.UI_MODE_TYPE_CAR) return true;
        try (Cursor q = c.getContentResolver().query(CAR, new String[]{"CarConnectionState"}, null, null, null)) {
            int at = q == null ? -1 : q.getColumnIndex("CarConnectionState");
            return at >= 0 && q.moveToNext() && q.getInt(at) != 0;   // 0: no car
        } catch (RuntimeException e) {
            return false;                                            // no Android Auto on this phone
        }
    }

    /** The Wi-Fi the phone is on now, for "this is home"; "" without one. */
    static String wifiNow(Context c) {
        ConnectivityManager net = c.getSystemService(ConnectivityManager.class);
        for (Network n : net.getAllNetworks()) {
            NetworkCapabilities can = net.getNetworkCapabilities(n);
            if (can != null && can.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                    && !can.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return mark(net.getLinkProperties(n));
        }
        return "";
    }

    /** A Wi-Fi told apart by its router's addresses, because its name needs the location permission.
     *  shortcut: another house whose router uses the same addresses counts as home; ask for the network's name (and
     *  location access) if that ever matters. */
    private static String mark(LinkProperties p) {
        if (p == null) return "";
        StringBuilder out = new StringBuilder();
        for (RouteInfo r : p.getRoutes()) {
            if (r.isDefaultRoute() && r.getGateway() != null) out.append(r.getGateway().getHostAddress().split("%")[0]).append(' ');
        }
        return out.append(p.getDomains() == null ? "" : p.getDomains()).toString().trim();
    }
}
