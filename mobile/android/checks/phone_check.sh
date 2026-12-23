#!/usr/bin/env bash
# The app on an Android emulator: it installs, the first screen is drawn, it survives large text, a turn and a share,
# it outlives its page's process, and listening starts and stops with the real speech model.
# The PC is made up: the emulator is linked by hand to an address nothing answers at, so no question is ever asked.
# usage: phone_check.sh <app-debug.apk> <folder for the pictures and facts>
set -u
apk=$1; out=$2; mkdir -p "$out"; fail=0
say() { echo "$1" | tee -a "$out/facts.txt"; }
bad() { say "FAIL: $1"; fail=1; }
texts() { adb shell uiautomator dump /sdcard/ui.xml >/dev/null 2>&1; adb shell cat /sdcard/ui.xml > "$out/ui.xml"; grep -oE "text=(\"[^\"]*\"|'[^']*')" "$out/ui.xml" | sed -E "s/^text=.//; s/.$//" | grep -v '^$' | tr '\n' '|'; }
shot() { adb exec-out screencap -p > "$out/$1.png"; }
pid() { adb shell pidof app.tactwell | tr -d '\r'; }
ear() { adb shell dumpsys activity services app.tactwell | tr -d '\r'; }

say "Android $(adb shell getprop ro.build.version.release | tr -d '\r'), API $(adb shell getprop ro.build.version.sdk | tr -d '\r'), memory pages of $(adb shell getconf PAGE_SIZE | tr -d '\r') bytes"
adb install -r "$apk" >/dev/null || bad "the app didn't install"
adb logcat -c

adb shell am start -W -n app.tactwell/.MainActivity >/dev/null; sleep 5
t=$(texts); first=$(pid)
case $t in *"Connect to your PC"*) say "first screen: drawn ($t)" ;; *) bad "first screen says: $t" ;; esac
shot 1-first

adb shell settings put system font_scale 1.3; adb shell settings put system accelerometer_rotation 0; adb shell settings put system user_rotation 1; sleep 4
t=$(texts)
case $t in *"Connect to your PC"*) [ "$(pid)" = "$first" ] && say "large text and a turn: same app, same screen" || bad "the app restarted on a turn" ;; *) bad "after a turn the screen says: $t" ;; esac
shot 2-large-sideways
adb shell input swipe 320 250 320 40 300; sleep 1
case $(texts) in *"Paste the link"*) say "large text and a turn: the button is reached by scrolling" ;; *) bad "large text and a turn: the button can't be reached" ;; esac
adb shell settings put system user_rotation 0; adb shell settings put system font_scale 1.0; adb shell cmd uimode night no; sleep 3; shot 3-light; adb shell cmd uimode night yes

adb shell am start -a android.intent.action.SEND -t text/plain --es android.intent.extra.TEXT "a shared line" -n app.tactwell/.MainActivity >/dev/null; sleep 3
[ -n "$(pid)" ] && say "a share before linking: the app stays up ($(texts))" || bad "a share closed the app"
shot 4-share

# linked by hand, to an address nothing answers at
adb root >/dev/null; sleep 3; adb wait-for-device
adb shell am force-stop app.tactwell
cat > "$out/tactwell.xml" <<'XML'
<?xml version='1.0' encoding='utf-8' standalone='yes' ?>
<map>
    <string name="url">https://10.0.2.2:8443</string>
    <string name="key">test-key-0000</string>
    <boolean name="handed" value="true" />
    <string name="name">Tactwell</string>
</map>
XML
adb push "$out/tactwell.xml" /data/local/tmp/tactwell.xml >/dev/null
adb shell 'd=/data/data/app.tactwell; mkdir -p $d/shared_prefs && cp /data/local/tmp/tactwell.xml $d/shared_prefs/tactwell.xml && chown -R $(stat -c %u:%g $d) $d/shared_prefs && restorecon -R $d'
adb shell pm grant app.tactwell android.permission.RECORD_AUDIO; adb shell pm grant app.tactwell android.permission.POST_NOTIFICATIONS
adb shell am start -W -n app.tactwell/.MainActivity >/dev/null; sleep 12
t=$(texts); say "linked to a PC that is off: $t"
case $t in *"can't be reached"*) ;; *) bad "no word that the PC can't be reached" ;; esac
shot 5-pc-off

before=$(pid); # the page process Android started for this app: another app's web view has one with the same name
page=$(adb logcat -d | tr -d '\r' | sed -n 's/.*Start proc \([0-9]*\):[^ ]*sandboxed_process.*{app\.tactwell\/.*/\1/p' | tail -1)
adb shell "ps -p ${page:-0} -o NAME" 2>/dev/null | grep -q sandboxed_process || page=""

if [ -z "$page" ]; then say "the page's process: none running, so ending it was not tried"
else
  adb shell kill -9 "$page"; sleep 5
  if [ "$(pid)" = "$before" ] && adb logcat -d -s tactwell | grep -q "the page's process ended"; then say "the page's process was ended: the app stayed up and said so ($(texts))"
  else bad "the app did not outlive its page's process"; fi
  shot 6-after-page-ended
fi

adb shell am start -W -n app.tactwell/.ListenSettings >/dev/null; sleep 3; texts >/dev/null
at=$(grep -o 'class="android.widget.Switch"[^>]*bounds="\[[0-9]*,[0-9]*\]\[[0-9]*,[0-9]*\]"' "$out/ui.xml" | grep -o '\[[0-9]*,[0-9]*\]\[[0-9]*,[0-9]*\]' | tr -c '0-9\n' ' ' | awk '{print int(($1+$3)/2), int(($2+$4)/2); exit}')
if [ -z "$at" ]; then bad "no listening switch on the settings screen"
else
  adb shell input tap $at; sleep 25
  t=$(texts); say "listening on: $t"
  case $t in *"Listening for"*) ;; *) bad "the screen doesn't say it is listening (the speech model may not have loaded)" ;; esac
  shot 7-listening
  s=$(ear)
  case $s in *"isForeground=true"*) say "listening service: in the foreground, $(echo "$s" | grep -o 'types=[0-9a-fx]*' | head -1)" ;; *) bad "the listening service is not in the foreground" ;; esac
  adb shell dumpsys notification --noredact | tr -d '\r' | grep -A40 "pkg=app.tactwell" | grep -q "Stop" && say "its notification: has Stop" || bad "no Stop on the notification"
  adb shell am startservice -n app.tactwell/.EarService -a app.tactwell.STOP >/dev/null; sleep 4
  t=$(texts)
  case $(ear) in *EarService*) bad "Stop left the listening service running" ;; *) say "Stop: the service is gone ($t)" ;; esac
  case $t in *"Listening for"*) bad "after Stop the screen still says it is listening" ;; esac
fi

adb logcat -d > "$out/logcat-all.txt"; grep -iE "tactwell|AndroidRuntime|linker|vosk|16 ?kb|page size" "$out/logcat-all.txt" > "$out/logcat.txt"; rm -f "$out/logcat-all.txt" "$out/tactwell.xml"
grep -q "FATAL EXCEPTION" "$out/logcat.txt" && grep -A3 "FATAL EXCEPTION" "$out/logcat.txt" | grep -q "app.tactwell" && bad "the app crashed (see logcat.txt)"
grep -qE "UnsatisfiedLinkError|dlopen failed" "$out/logcat.txt" && bad "a native library didn't load (see logcat.txt)"
[ $fail = 0 ] && say "ok" || say "not ok"
exit $fail
