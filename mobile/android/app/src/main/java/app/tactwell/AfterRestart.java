package app.tactwell;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;

/** The phone restarted or the app was updated. Android 14 and later forbid starting the microphone from here, so it
 *  only offers the tap. */
public final class AfterRestart extends BroadcastReceiver {
    @Override
    public void onReceive(Context c, Intent intent) {
        String what = intent.getAction();
        if (!Intent.ACTION_BOOT_COMPLETED.equals(what) && !Intent.ACTION_MY_PACKAGE_REPLACED.equals(what)) return;
        if (Prefs.listen(c) && Prefs.paired(c)) EarService.again(c);
    }
}
