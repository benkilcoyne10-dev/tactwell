"""Right beside you: one hotkey, in any Windows app, brings up a small window to ask, hand something over, and leave.

Off until the person turns it on. The pieces:

``rules``   which hotkeys are allowed and which windows are never read (plain Python, no Windows calls)
``look``    reads the selected text, or the window in front, through Windows UI Automation
``window``  the helper program: the hotkey, the small window (Windows' own WebView2) and giving the focus back
``host``    the server's side: starts and stops the helper, the settings and the actions' routes

The helper is the server's child and stops with it, so nothing is ever added to Windows startup. It reads the screen
only when the hotkey is pressed, and what it read goes to the small window and nowhere else until a button is pressed.
"""
