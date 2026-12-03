# 10-minute phone-size check (Tactwell v0.1.0)

What this checks: that the Today screen works at phone size. It doesn't check a phone connection, because this
beta only listens on your PC.

**Don't open the app to your network to reach it from a phone.** That would let anyone on your Wi-Fi try it.
Use a phone-sized window on the PC instead.

Write down first: build or commit ID and date.

## On the PC, at phone size

1. Start the app and open it in Chrome on the PC. Press F12, then Ctrl+Shift+M for the device toolbar.
   Pick a phone size (for example Pixel 7), portrait.
2. **Today:** it fits the width with no sideways scroll; nothing is cut off; routine tiles don't break words.
3. **Move around:** Today, Assistant, Home, back to Today. The right view is highlighted each time.
4. **Chat:** send "hello". The box and the send button stay visible; the reply arrives once.
5. **Task:** mark a sample task done. Reload the page. It's still done.
6. **Offline:** in the device toolbar choose Offline. Try one action. You should see a clear "can't reach" message,
   not a spinner forever and not a false "done". Go back online; the screen recovers, and the action happens at
   most once.
7. **Big text:** zoom to 200% (Ctrl and +). Text grows, buttons still work.
8. Turn the phone size to landscape and repeat step 2.

## Result

For each step: pass, fail or blocked, with one line on what you saw. A fail with a screenshot beats a long note.
