package android.content;

import java.util.HashMap;
import java.util.Map;

/** A phone's memory as a map, for PrefsCheck on a plain JDK. Like Android's, putString(key, null) removes the key. */
public class Context {
    public static final int MODE_PRIVATE = 0;
    public final Map<String, Object> kept = new HashMap<>();

    public SharedPreferences getSharedPreferences(String name, int mode) {
        return new SharedPreferences() {
            @Override
            public String getString(String key, String or) {
                return kept.containsKey(key) ? (String) kept.get(key) : or;
            }

            @Override
            public boolean getBoolean(String key, boolean or) {
                return kept.containsKey(key) ? (Boolean) kept.get(key) : or;
            }

            @Override
            public Editor edit() {
                return new Editor() {
                    @Override
                    public Editor putString(String key, String value) {
                        if (value == null) kept.remove(key);
                        else kept.put(key, value);
                        return this;
                    }

                    @Override
                    public Editor putBoolean(String key, boolean value) {
                        kept.put(key, value);
                        return this;
                    }

                    @Override
                    public Editor remove(String key) {
                        kept.remove(key);
                        return this;
                    }

                    @Override
                    public Editor clear() {
                        kept.clear();
                        return this;
                    }

                    @Override
                    public void apply() {}
                };
            }
        };
    }
}
