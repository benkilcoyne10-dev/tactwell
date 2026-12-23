package app.tactwell;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.Uri;

import java.util.Arrays;
import java.util.List;
import java.util.UUID;

/** What the phone remembers: the PC it belongs to, its key, and how it listens. Never backed up (no_backup.xml). */
final class Prefs {
    private Prefs() {}

    static SharedPreferences of(Context c) {
        return c.getSharedPreferences("tactwell", Context.MODE_PRIVATE);
    }

    /** "https://name" of the paired PC, no slash at the end; "" before pairing. */
    static String url(Context c) {
        return of(c).getString("url", "");
    }

    static String key(Context c) {
        return of(c).getString("key", "");
    }

    static boolean paired(Context c) {
        return !url(c).isEmpty() && !key(c).isEmpty();
    }

    /** The PC's address from a pairing link, or "" when it can't be one: HTTPS only, so the key never travels in the
     *  clear, and an address with nothing else in it. */
    static String address(String link) {
        Uri u = Uri.parse(link == null ? "" : link.trim());
        String host = u.getHost();
        if (!"https".equals(u.getScheme()) || host == null || host.isEmpty() || u.getUserInfo() != null) return "";
        return "https://" + host + (u.getPort() > 0 ? ":" + u.getPort() : "");
    }

    /** A new connection that its PC has not answered yet. The one before it is kept beside it, in the same write, so
     *  a phone that is killed while it asks still has the old one: {@link #settle} puts it back at the next start. */
    static void pair(Context c, String url, String key) {
        String[] was = pairing(c);
        SharedPreferences.Editor e = of(c).edit().putString("url", url).putString("key", key).putBoolean("handed", false).remove("names");
        if (!of(c).getBoolean("trying", false)) {      // a second try in a row keeps the last one that worked
            e.putBoolean("trying", true).putString("was_url", was[0]).putString("was_key", was[1])
                    .putBoolean("was_handed", was[2] != null).putString("was_name", was[3]).putString("was_names", was[4]);
        }
        e.apply();
    }

    /** The PC answered: the new connection is the one to keep. */
    static void proven(Context c) {
        forget(of(c).edit()).apply();
    }

    /** At a start: a connection that was never answered gives way to the one before it. */
    static void settle(Context c) {
        SharedPreferences p = of(c);
        if (!p.getBoolean("trying", false)) return;
        pairing(c, new String[]{p.getString("was_url", null), p.getString("was_key", null), p.getBoolean("was_handed", false) ? "1" : null,
                p.getString("was_name", null), p.getString("was_names", null)});
    }

    private static SharedPreferences.Editor forget(SharedPreferences.Editor e) {
        return e.remove("trying").remove("was_url").remove("was_key").remove("was_handed").remove("was_name").remove("was_names");
    }

    /** The connection as it is: address, key, whether the page has the key, and the assistant's name. For
     *  {@link #pairing(Context, String[])} when a new connection doesn't work. */
    static String[] pairing(Context c) {
        SharedPreferences p = of(c);
        return new String[]{p.getString("url", null), p.getString("key", null), p.getBoolean("handed", false) ? "1" : null,
                p.getString("name", null), p.getString("names", null)};
    }

    /** Put a connection back exactly as it was, the name the phone listens for included. */
    static void pairing(Context c, String[] was) {
        forget(of(c).edit().putString("url", was[0]).putString("key", was[1]).putBoolean("handed", was[2] != null)
                .putString("name", was[3]).putString("names", was[4])).apply();
    }

    /** Its own key in place of the one it was paired with, unless it was paired again meanwhile. */
    static void ownKey(Context c, String was, String key) {
        if (key(c).equals(was)) of(c).edit().putString("key", key).apply();
    }

    /** The page has been given the key; it keeps its own copy from then on. */
    static boolean handed(Context c) {
        return of(c).getBoolean("handed", false);
    }

    static void setHanded(Context c) {
        of(c).edit().putBoolean("handed", true).apply();
    }

    static void forget(Context c) {
        of(c).edit().clear().apply();
    }

    /** One id for this phone, so the PC can tell a repeated request from a new one. */
    static synchronized String client(Context c) {
        String id = of(c).getString("client", "");
        if (id.isEmpty()) {
            id = "phone-" + UUID.randomUUID().toString().substring(0, 8);
            of(c).edit().putString("client", id).apply();
        }
        return id;
    }

    /** The assistant's name as people say it, and as the speech model writes it. Both come from the PC. */
    static String name(Context c) {
        return of(c).getString("name", "Tactwell");
    }

    static List<String> names(Context c) {
        return Arrays.asList(of(c).getString("names", "tact well").split("\\|"));
    }

    static void names(Context c, String name, List<String> forms) {
        of(c).edit().putString("name", name).putString("names", String.join("|", forms)).apply();
    }

    /** The user switched listening on (it may still be paused, or waiting for a tap after a restart). */
    static boolean listen(Context c) {
        return of(c).getBoolean("listen", false);
    }

    static void listen(Context c, boolean on) {
        of(c).edit().putBoolean("listen", on).apply();
    }

    static String when(Context c) {
        return of(c).getString("when", Rules.ALWAYS);
    }

    static void when(Context c, String when) {
        of(c).edit().putString("when", when).apply();
    }

    static boolean pauseDriving(Context c) {
        return of(c).getBoolean("pauseDriving", true);
    }

    static void pauseDriving(Context c, boolean on) {
        of(c).edit().putBoolean("pauseDriving", on).apply();
    }

    static String home(Context c) {
        return of(c).getString("home", "");
    }

    static void home(Context c, String mark) {
        of(c).edit().putString("home", mark).apply();
    }
}
