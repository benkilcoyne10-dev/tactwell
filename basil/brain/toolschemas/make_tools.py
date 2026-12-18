"""Writes tools.json: 20 tool schemas for Ollama structured output, each with good and bad examples.

Run once: python make_tools.py. Names that already exist in the app (set_reminder, control_device,
get_calendar, add_task, get_weather) keep their argument names so old prompts still work.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DATE = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
DATETIME = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}$"


def s(desc, **kw):
    return dict(type="string", description=desc, **kw)


def i(desc, lo, hi):
    return dict(type="integer", description=desc, minimum=lo, maximum=hi)


def obj(props, required):
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


T = []


def tool(name, group, desc, props, required, good, bad, aliases=None, internet=False):
    T.append({"name": name, "group": group, "description": desc, "internet": internet,
              "parameters": obj(props, required), "aliases": aliases or {},
              "examples": {"good": good, "bad": bad}})


tool("set_timer", "timers", "Start a countdown timer.",
     {"seconds": i("Length in seconds", 1, 86400), "label": s("Short name, if they gave one", maxLength=40)},
     ["seconds"], [{"seconds": 300}, {"seconds": 90, "label": "pasta"}],
     [{"seconds": 0}, {"minutes": 5}, {"seconds": "five minutes"}], {"duration": "seconds", "name": "label"})
tool("cancel_timer", "timers", "Stop a running timer. Leave label out to stop the only one running.",
     {"label": s("Timer name", maxLength=40)}, [], [{}, {"label": "pasta"}], [{"label": 5}], {"name": "label"})
tool("list_timers", "timers", "Say which timers are running and how long is left.", {}, [], [{}], [{"all": True}])
tool("set_reminder", "reminders", "Set a reminder. Only when the user said when; otherwise ask.",
     {"text": s("What to remind them about", minLength=1, maxLength=200),
      "when": s("Local date and time like 2026-03-05T17:00", pattern=DATETIME)},
     ["text", "when"], [{"text": "take out the trash", "when": "2026-03-04T18:00"}],
     [{"text": "trash"}, {"text": "trash", "when": "6pm"}, {"text": "", "when": "2026-03-04T18:00"}],
     {"time": "when", "datetime": "when", "message": "text", "reminder": "text"})
tool("list_reminders", "reminders", "List reminders for a day, or all upcoming ones.",
     {"day": s("ISO date", pattern=DATE)}, [], [{}, {"day": "2026-03-05"}], [{"day": "tomorrow"}])
tool("cancel_reminder", "reminders", "Cancel a reminder that matches their words. Ask if more than one matches.",
     {"match": s("Words from the reminder", minLength=1, maxLength=100)}, ["match"],
     [{"match": "trash"}], [{}, {"match": ""}], {"text": "match"})
tool("control_device", "lights", "Change a smart-home device by its exact id from the device list.",
     {"device": s("Device id from the list", minLength=1, maxLength=80),
      "action": {"type": "string", "enum": ["on", "off", "lock", "unlock", "open", "close", "set"]},
      "value": {"type": "number", "description": "Brightness or volume percent, or temperature in F, only with set",
                "minimum": 0, "maximum": 100}},
     ["device", "action"], [{"device": "light.kitchen", "action": "off"},
                            {"device": "light.desk", "action": "set", "value": 40}],
     [{"device": "light.kitchen", "action": "dim"}, {"device": "light.desk", "action": "set", "value": 140}],
     {"entity": "device", "entity_id": "device", "state": "action", "level": "value"})
tool("set_light", "lights", "Set a light's power, brightness or colour.",
     {"device": s("Light id from the device list", minLength=1, maxLength=80),
      "on": {"type": "boolean"},
      "brightness": i("Percent", 1, 100),
      "color": {"type": "string", "enum": ["warm", "neutral", "cool", "red", "orange", "yellow", "green",
                                           "blue", "purple", "pink"]}},
     ["device"], [{"device": "light.desk", "brightness": 30}, {"device": "light.hall", "on": False}],
     [{"device": "light.desk", "brightness": 0}, {"device": "light.desk", "color": "#ff0000"},
      {"brightness": 50}], {"brightness_pct": "brightness", "level": "brightness", "colour": "color",
                            "entity_id": "device"})
tool("activate_scene", "scenes", "Turn on a scene by its exact id from the scene list.",
     {"scene": s("Scene id from the list", minLength=1, maxLength=80)}, ["scene"],
     [{"scene": "scene.movie_night"}], [{}, {"scene": ""}], {"name": "scene", "scene_id": "scene"})
tool("list_scenes", "scenes", "Say which scenes exist.", {}, [], [{}], [{"room": 1}])
tool("get_weather", "weather", "Weather forecast for a day. Needs the internet.",
     {"day": s("ISO date", pattern=DATE)}, ["day"], [{"day": "2026-03-05"}], [{"day": "tomorrow"}, {}],
     {"date": "day"}, internet=True)
tool("get_calendar", "calendar", "List calendar events for a day. Read only.",
     {"day": s("ISO date", pattern=DATE)}, ["day"], [{"day": "2026-03-04"}], [{"day": "2026-3-4"}],
     {"date": "day"})
tool("get_next_event", "calendar", "Say what the next calendar event is. Read only.", {}, [], [{}], [{"n": 3}])
tool("add_task", "notes", "Add an item to the to-do list.",
     {"title": s("The task", minLength=1, maxLength=200), "due": s("ISO date, if they gave one", pattern=DATE)},
     ["title"], [{"title": "buy milk"}, {"title": "pay rent", "due": "2026-04-01"}],
     [{"title": ""}, {"title": "x", "due": "next week"}], {"task": "title", "text": "title", "date": "due"})
tool("add_note", "notes", "Save a short note.",
     {"text": s("The note", minLength=1, maxLength=1000)}, ["text"], [{"text": "gate code is on the fridge"}],
     [{}, {"text": ""}], {"note": "text", "content": "text"})
tool("find_notes", "notes", "Find saved notes that contain their words.",
     {"query": s("Words to look for", minLength=1, maxLength=100)}, ["query"], [{"query": "gate"}], [{}],
     {"text": "query", "search": "query"})
tool("play_music", "music", "Play music. Give what they asked for in their words.",
     {"query": s("Artist, album, song, playlist or mood", minLength=1, maxLength=120),
      "kind": {"type": "string", "enum": ["any", "artist", "album", "song", "playlist", "mood"]},
      "room": s("Speaker id from the device list, if they named one", maxLength=80)},
     ["query"], [{"query": "jazz"}, {"query": "Abbey Road", "kind": "album"}],
     [{"kind": "song"}, {"query": "jazz", "kind": "genre"}], {"song": "query", "artist": "query", "speaker": "room"})
tool("pause_music", "music", "Pause or stop the music.", {"room": s("Speaker id", maxLength=80)}, [],
     [{}], [{"room": 2}], {"speaker": "room"})
tool("skip_track", "music", "Skip to the next song, or back to the last one.",
     {"direction": {"type": "string", "enum": ["next", "previous"]}}, ["direction"],
     [{"direction": "next"}], [{"direction": "forward"}, {}], {"dir": "direction"})
tool("set_volume", "music", "Set speaker volume.",
     {"percent": i("Volume percent", 0, 100), "room": s("Speaker id", maxLength=80)}, ["percent"],
     [{"percent": 30}], [{"percent": 130}, {"percent": "loud"}], {"volume": "percent", "level": "percent",
                                                                   "speaker": "room"})

if __name__ == "__main__":
    with open(os.path.join(HERE, "tools.json"), "w", encoding="utf-8") as f:
        json.dump({"tools": T}, f, indent=1)
        f.write("\n")
    print(f"wrote tools.json: {len(T)} tools")
