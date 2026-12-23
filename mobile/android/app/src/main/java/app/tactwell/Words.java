package app.tactwell;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/** The wake words: "hey" or "okay" and the assistant's name, as the speech model writes it. Tested on a PC. */
final class Words {
    private Words() {}

    /** What the speech model may answer: the wake words, or "[unk]" for everything else. */
    static String grammar(List<String> names) {
        StringBuilder out = new StringBuilder("[");
        for (String name : names) {
            out.append("\"hey ").append(clean(name)).append("\", \"okay ").append(clean(name)).append("\", ");
        }
        return out.append("\"[unk]\"]").toString();
    }

    /** Both words, in order: never the name on its own, which people say about it, not to it. */
    static boolean said(String heard, List<String> names) {
        String text = " " + clean(heard) + " ";
        for (String name : names) {
            String n = clean(name);
            if (!n.isEmpty() && (text.contains(" hey " + n + " ") || text.contains(" okay " + n + " "))) return true;
        }
        return false;
    }

    static String clean(String s) {
        return s == null ? "" : s.toLowerCase(Locale.ROOT).replaceAll("[^a-z' ]", " ").replaceAll(" +", " ").trim();
    }

    /** The words of a name one by one, to ask the speech model whether it knows them. */
    static List<String> each(List<String> names) {
        List<String> out = new ArrayList<>();
        for (String name : names) for (String w : clean(name).split(" ")) if (!w.isEmpty()) out.add(w);
        return out;
    }
}
