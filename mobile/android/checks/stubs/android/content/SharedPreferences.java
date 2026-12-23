package android.content;

/** Only what Prefs.java uses, for PrefsCheck on a plain JDK. */
public interface SharedPreferences {
    String getString(String key, String or);

    boolean getBoolean(String key, boolean or);

    Editor edit();

    interface Editor {
        Editor putString(String key, String value);

        Editor putBoolean(String key, boolean value);

        Editor remove(String key);

        Editor clear();

        void apply();
    }
}
