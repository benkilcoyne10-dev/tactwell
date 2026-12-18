# House rules

A house rule is a rule you say or write as a sentence, like "If the garage door is open past 10 PM, notify me" or
"When I get home after dark, turn on the hall light and tell me what came in the mail." You get it back in plain
words with a preview: what starts it, what the house says right now, and what it would do. Then you can see what it
would have done over the last 14 days, and only then can you switch it on. It is off until you turn it on, and
making or previewing a rule never changes anything in the house.

## Turn it on

Add this line to `.env` and restart:

```
BASIL_AUTOMATIONS=on
```

The **House rules** card shows on **Today** (behind "More"). You can also say it: "make a rule: at sunset turn on
the porch light", or just "if the garage door is open past 10 PM, notify me". It is saved as a draft and read back
with what the house says right now. Switching it on is only on the card. The plain sentences above need no model and
no connection.

For sunrise and sunset, set your town in `.env` (`BASIL_WEATHER_LAT` and `BASIL_WEATHER_LON`). Without it, dark
means 6 PM to 7 AM, and the card says so.

## What a rule can start from

- A time: "at 7 every evening", "weekdays at 6:30", "past 10 PM".
- Sunrise or sunset: "at sunset", "30 minutes before sunrise".
- A device: motion in a room, a light turning on or off, a door locking or unlocking, the garage opening.
- A door or window opening or closing, a plug turning on or off, this PC going idle or in use. These three can only
  start a rule or be checked by one, never be done by one. The Noticed card (SENSES.md) offers rules built from them.
- Getting home or everyone leaving.
- Your calendar: "10 minutes before my dentist appointment", "when my meeting ends".
- Mail: "when I get an email from the school".

## Conditions and timing

- Only if: it's dark or light out, between two times, on some days, someone is home or no one is, a light is on
  or off, the garage is open or closed, the front or back door is locked or unlocked.
- "after 5 minutes" waits, then checks the conditions again before doing anything.
- A rule started by a device or by mail doesn't run in quiet hours unless you say "also in quiet hours". Any other
  rule runs when its moment comes; "not during quiet hours" keeps it out too. Anything a rule says out loud is held in
  quiet hours anyway, like every other notice.
- While **Sensor lights** is off in Settings (that is how the house is shut off), or the house is in away mode, a rule
  started by a device or by mail never turns a light on.

## What a rule can do

- Turn lights on or off (one room, or all the lights), set the thermostat, put the house in home or night mode.
- Notify you ("notify me", "let me know"): a line on your screen and phone, never spoken.
- Say something, or wait a few minutes. What came in the mail and what's next on your calendar go to your screen and
  phone; only your own "say" words are spoken.
- **Never**: lock or unlock a door, open or close the garage, arm or disarm the alarm, or touch a camera. A rule
  that asks for one is refused when you make it, and again every time it would run. A rule can notify you about
  them: "if the front door is unlocked past 11 PM, notify me". Rules don't set away mode
  either, because away mode can arm the alarm, and never end away mode.
- **Messages and money always ask.** "At 7 text Sam leaving now" makes a rule that asks you; it never sends or
  pays anything.

## Before it goes on: the dry run

**Dry run** replays the last 14 days of what happened at home (presence, lights, motion, doors, mail and your
calendar, with mail recorded from the moment you make a rule that starts from mail) through the rule and lists each time it would have run or been skipped, and why:
"Skipped Tue 4:52 PM: you got home, but it was still light out (sunset 4:21 PM)." Recording starts when
house rules are turned on, so in the first two weeks the dry run looks back as far as it can and says so.

Switch on works only after the dry run of exactly that rule. Any edit switches the rule off until you look at a
new dry run.

## Editing on the card

Tap a rule to change its time, the wait, or quiet hours, or to remove a condition or an action. To change what it
starts from, type a new sentence and remove the old rule.

## History and undo

Each run or skip has a line that says why. A run that changed the house has **Undo**, which puts the lights,
thermostat and house mode that rule changed back the way it found them, within 6 hours. What anyone else changed in the
meantime stays. Undo never unlocks or opens anything.

## Loop protection

- A change a rule makes never starts another device rule. That holds with Home Assistant too, which reports
  every change under its own name: the app remembers what a rule just asked for and treats the report as the
  rule's.
- Each rule waits at least 5 minutes between runs (its cooldown), and runs one at a time.
- A rule that runs more than 6 times in an hour, or all rules together more than 30 times, switches itself off
  and you are told.

## With or without Home Assistant

Rules run inside the app. Home Assistant's own
automations stay in Home Assistant; the app doesn't read or change them.

## Where it's kept

The rules, their history (the last 2,000 runs) and the event log (15 days) are in the app's database on this
computer. Mail events keep only the sender and the subject.

## Not handled yet

- On the night clocks spring forward, a rule set for a time that doesn't exist (2:30 AM) doesn't run.
- A light that loses power at the wall switch or drops off the Wi-Fi reads as off, so it can start a "turns off" rule.
- A rule that starts from mail goes by the sender's name and address as written, and both can be faked. It can only do
  what the list above allows.
- A rule can't start from a temperature or a door sensor that isn't a lock, and can't use light scenes.
