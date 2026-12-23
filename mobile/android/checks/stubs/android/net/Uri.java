package android.net;

import java.net.URI;

/** Only what Prefs.java uses, for PrefsCheck on a plain JDK. */
public final class Uri {
    private final URI u;

    private Uri(URI u) {
        this.u = u;
    }

    public static Uri parse(String s) {
        try {
            return new Uri(new URI(s));
        } catch (java.net.URISyntaxException e) {
            return new Uri(URI.create(""));
        }
    }

    public String getScheme() {
        return u.getScheme();
    }

    public String getHost() {
        return u.getHost();
    }

    public String getUserInfo() {
        return u.getUserInfo();
    }

    public int getPort() {
        return u.getPort();
    }
}
