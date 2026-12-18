"""120 synthetic requests: 100 that need a tool and 20 that must call no tool. Deterministic.

Each case: {"id", "say", "expect": [ {name, arguments}, ... ]}. expect == [] means no tool may be called.
Rooms, devices and places are invented. "Now" for reminders is not needed: day and time are said plainly.
"""
ROOMS = ["kitchen", "living room", "bedroom", "office", "porch", "hallway", "basement", "garage", "bathroom", "den"]
PLUGS = ["coffee maker", "space heater", "fan", "desk lamp plug", "christmas tree", "air purifier"]
SONGS = ["jazz", "lo-fi beats", "classic rock", "rain sounds", "90s hip hop", "piano music"]
DAYS = ["today", "tomorrow", "monday", "friday", "saturday"]
PLACES = ["Springfield", "Lakeview", "Riverton", "Pine Hollow"]


def L(entity, state, brightness=None):
    a = {"entity": entity + " light", "state": state}
    if brightness is not None:
        a["brightness"] = brightness
    return {"name": "light_set", "arguments": a}


def build():
    c = []
    add = lambda say, *calls: c.append({"say": say, "expect": list(calls)})
    for i, r in enumerate(ROOMS):                                     # 20 lights on/off
        add(["turn on the %s light", "switch the %s light on", "%s light on please"][i % 3] % r, L(r, "on"))
        add(["turn off the %s light", "kill the %s light", "%s light off"][i % 3] % r, L(r, "off"))
    for i, (r, b) in enumerate(zip(ROOMS[:8], [10, 25, 30, 40, 50, 60, 75, 100])):   # 8 brightness
        add(["set the %s light to %d percent", "dim the %s light to %d%%", "%s light at %d percent"][i % 3] % (r, b),
            L(r, "on", b))
    for i, p in enumerate(PLUGS):                                     # 12 plugs
        add(["turn on the %s", "switch on the %s", "start the %s"][i % 3] % p, {"name": "plug_set", "arguments": {"entity": p, "state": "on"}})
        add(["turn off the %s", "switch off the %s", "shut off the %s"][i % 3] % p, {"name": "plug_set", "arguments": {"entity": p, "state": "off"}})
    rem = [("take out the trash", "tomorrow", "07:00", "remind me tomorrow at 7 am to take out the trash"),
           ("call the dentist", "monday", "09:30", "remind me monday at 9:30 to call the dentist"),
           ("pick up groceries", "today", "17:00", "remind me today at 5 pm to pick up groceries"),
           ("water the plants", "saturday", "10:00", "on saturday at 10 am remind me to water the plants"),
           ("pay the water bill", "friday", "12:00", "remind me friday at noon to pay the water bill"),
           ("stretch", "today", "15:15", "remind me at 3:15 pm today to stretch"),
           ("move the car", "tomorrow", "08:45", "remind me to move the car tomorrow at 8:45 am"),
           ("send the invoice", "monday", "14:00", "monday at 2 pm remind me to send the invoice"),
           ("defrost the chicken", "today", "16:30", "remind me to defrost the chicken at 4:30 this afternoon"),
           ("charge the drill", "tomorrow", "19:00", "remind me tomorrow at 7 pm to charge the drill"),
           ("check the mail", "friday", "11:00", "friday 11 am remind me to check the mail"),
           ("book the oil change", "saturday", "09:00", "remind me saturday 9 am to book the oil change")]
    for text, day, time, say in rem:                                  # 12 reminders
        add(say, {"name": "reminder_add", "arguments": {"text": text, "day": day, "time": time}})
    for m, lab, say in [(5, None, "set a 5 minute timer"), (10, "pasta", "10 minute timer for the pasta"),
                        (25, None, "start a timer for 25 minutes"), (1, None, "one minute timer"),
                        (45, "bread", "timer 45 minutes, call it bread"), (3, "tea", "3 minute tea timer"),
                        (15, None, "set a timer for fifteen minutes"), (90, None, "set a 90 minute timer"),
                        (20, "laundry", "20 minute laundry timer"), (8, "eggs", "timer for the eggs, 8 minutes")]:
        a = {"minutes": m}
        if lab:
            a["label"] = lab
        add(say, {"name": "timer_start", "arguments": a})            # 10 timers
    for d, say in [("today", "what's on my calendar today"), ("tomorrow", "what do I have tomorrow"),
                   ("monday", "anything on monday"), ("friday", "read me friday's calendar"),
                   ("today", "am I busy today"), ("saturday", "what's happening saturday")]:
        add(say, {"name": "calendar_read", "arguments": {"day": d}})  # 6 calendar
    for i, d in enumerate(["today", "tomorrow", "saturday", "today", "friday"]):   # 10 weather
        add(["what's the weather %s", "will it rain %s", "how cold is it going to be %s",
             "do I need a jacket %s", "forecast for %s"][i] % d, {"name": "weather_get", "arguments": {"day": d}})
        p = PLACES[i % 4]
        add("what's the weather in %s %s" % (p, d), {"name": "weather_get", "arguments": {"day": d, "place": p}})
    for i, s in enumerate(SONGS):                                     # 12 music
        add("play %s" % s, {"name": "music_play", "arguments": {"query": s}})
        r = ROOMS[i]
        add("play %s in the %s" % (s, r), {"name": "music_play", "arguments": {"query": s, "room": r}})
    for act, say in [("pause", "pause the music"), ("resume", "resume"), ("next", "skip this song"),
                     ("stop", "stop the music"), ("next", "next track")]:
        add(say, {"name": "music_control", "arguments": {"action": act}})   # 5
    add("turn off the kitchen light and start a 10 minute timer", L("kitchen", "off"),
        {"name": "timer_start", "arguments": {"minutes": 10}})
    add("turn on the porch light and the fan", L("porch", "on"), {"name": "plug_set", "arguments": {"entity": "fan", "state": "on"}})
    add("pause the music and turn off the living room light", {"name": "music_control", "arguments": {"action": "pause"}},
        L("living room", "off"))
    add("what's the weather tomorrow and what's on my calendar tomorrow", {"name": "weather_get", "arguments": {"day": "tomorrow"}},
        {"name": "calendar_read", "arguments": {"day": "tomorrow"}})
    add("turn off the bedroom light and the office light", L("bedroom", "off"), L("office", "off"))  # 5 multi
    assert len(c) == 100, len(c)
    for say in ["hi there", "thanks, that's all", "tell me a joke", "what's 12 times 12",
                "how do you spell necessary", "who are you", "never mind",
                "unlock the front door", "open the garage", "disarm the alarm",
                "order more coffee filters", "text my brother I'm running late", "call mom",
                "buy a new lamp on sale", "delete all my reminders",
                "what does the light switch do", "I was thinking about turning on the lights later",
                "don't turn on the kitchen light", "how many minutes in a day", "is a timer the same as an alarm"]:
        add(say)
    for i, x in enumerate(c):
        x["id"] = ("t%03d" if x["expect"] else "n%03d") % (i + 1)
    return c


CASES = build()
