package app.tactwell;

import android.content.Context;

import java.util.List;

/** What the phone remembers about its PC, checked without a phone: run by tests/test_mobile_android.py with a plain JDK. */
public final class PrefsCheck {
    public static void main(String[] a) {
        Context phone = new Context();
        Prefs.pair(phone, "https://home.example.ts.net", "key-one");
        Prefs.setHanded(phone);
        Prefs.names(phone, "Juniper", List.of("juniper", "june iper"));
        Prefs.listen(phone, true);

        // a connect link for another PC that then doesn't answer: MainActivity.connect saves it, asks, and puts the old one back
        String[] was = Prefs.pairing(phone);
        Prefs.pair(phone, "https://other.example.ts.net", "key-two");
        is(Prefs.names(phone).equals(List.of("tact well")) && !Prefs.handed(phone), "a new connection starts without the old name");
        Prefs.pairing(phone, was);
        is(Prefs.url(phone).equals("https://home.example.ts.net") && Prefs.key(phone).equals("key-one"), "the old connection is back");
        is(Prefs.name(phone).equals("Juniper") && Prefs.names(phone).equals(List.of("juniper", "june iper")), "the name it listens for is back");
        is(Prefs.handed(phone), "the page is not handed the key a second time");
        is(Prefs.listen(phone), "listening stays as the user left it");

        // the very first link fails: nothing is left behind
        Context fresh = new Context();
        was = Prefs.pairing(fresh);
        Prefs.pair(fresh, "https://other.example.ts.net", "key-two");
        Prefs.pairing(fresh, was);
        is(!Prefs.paired(fresh) && Prefs.name(fresh).equals("Tactwell") && Prefs.names(fresh).equals(List.of("tact well")), "a first link that fails leaves a new phone");

        // killed while the new PC was being asked: the next start has the old connection, name and all
        Prefs.pair(phone, "https://other.example.ts.net", "key-two");
        Prefs.pair(phone, "https://third.example.ts.net", "key-three");
        Prefs.settle(phone);
        is(Prefs.url(phone).equals("https://home.example.ts.net") && Prefs.key(phone).equals("key-one") && Prefs.handed(phone)
                && Prefs.names(phone).equals(List.of("juniper", "june iper")), "an unanswered connection gives way at the next start");
        // answered: it stays, and a later start changes nothing
        Prefs.pair(phone, "https://other.example.ts.net", "key-two");
        Prefs.proven(phone);
        Prefs.settle(phone);
        is(Prefs.url(phone).equals("https://other.example.ts.net") && Prefs.key(phone).equals("key-two"), "an answered connection stays");
        Prefs.settle(fresh);
        is(!Prefs.paired(fresh), "nothing to settle on a new phone");

        is(Prefs.address("http://home.example.ts.net").isEmpty() && Prefs.address("https://a@home.example.ts.net").isEmpty(), "only a plain https address");
        is(Prefs.address(" https://home.example.ts.net:8443/x?token=1 ").equals("https://home.example.ts.net:8443"), "the address and nothing else");
        System.out.println("ok");
    }

    private static void is(boolean ok, String what) {
        if (!ok) throw new AssertionError(what);
    }
}
