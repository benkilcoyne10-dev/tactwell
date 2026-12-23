package app.tactwell;

import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.widget.Button;

/** The web app's own buttons on the app's native screens: one filled pill for the main step, outlined ones beside it. */
final class Look {
    private Look() {}

    static final int GLOW = Color.rgb(114, 213, 215);
    static final int TEXT = Color.rgb(238, 241, 242);

    static void pill(Button b, boolean main) {
        float d = b.getResources().getDisplayMetrics().density;
        GradientDrawable shape = new GradientDrawable();
        shape.setCornerRadius(26 * d);
        if (main) shape.setColor(GLOW);
        else {
            shape.setColor(Color.rgb(27, 40, 40));
            shape.setStroke(Math.round(d), Color.rgb(54, 72, 73));
        }
        b.setBackground(new RippleDrawable(ColorStateList.valueOf(0x33FFFFFF), shape, shape));
        b.setTextColor(main ? Color.rgb(8, 24, 24) : TEXT);
        b.setTypeface(Typeface.DEFAULT, main ? Typeface.BOLD : Typeface.NORMAL);
        b.setTextSize(16);
        b.setAllCaps(false);
        b.setStateListAnimator(null);   // no raised shadow: the page's buttons are flat
    }
}
