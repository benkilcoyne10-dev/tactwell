"""Synthetic test cases for toolparse. Every reply here was written by hand; none came from a real model log.

Each case: (id, reply, expected calls as [(name, args)], expected complete flag, reason substring or None).
The reason substring, when given, must appear in at least one rejected reason.
"""

TOOLS = {
    "get_weather": {"type": "object", "properties": {"city": {"type": "string"}, "days": {"type": "integer"}},
                    "required": ["city"]},
    "set_timer": {"type": "object", "properties": {"minutes": {"type": "number"}, "label": {"type": "string"}},
                  "required": ["minutes"]},
    "set_light": {"type": "object", "properties": {"room": {"type": "string"}, "on": {"type": "boolean"},
                                                    "level": {"type": "integer"}},
                  "required": ["room", "on"], "additionalProperties": False},
    "add_task": {"type": "object", "properties": {"title": {"type": "string"},
                                                   "tags": {"type": "array"}}, "required": ["title"]},
    "get_time": None,
    "set_mode": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["home", "away", "night"]}},
                 "required": ["mode"]},
}

W = ("get_weather", {"city": "Paris"})
T5 = ("set_timer", {"minutes": 5})

CASES = [
    # --- Qwen <tool_call> blocks ---
    ("q01", '<tool_call>\n{"name": "get_weather", "arguments": {"city": "Paris"}}\n</tool_call>', [W], True, None),
    ("q02", '<tool_call>{"name":"set_timer","arguments":{"minutes":5}}</tool_call>', [T5], True, None),
    ("q03", '<tool_call>{"name": "get_weather", "arguments": {"city": "Paris"}}</tool_call>\n'
            '<tool_call>{"name": "set_timer", "arguments": {"minutes": 5}}</tool_call>', [W, T5], True, None),
    ("q04", 'Sure, checking.\n<tool_call>{"name": "get_weather", "arguments": {"city": "Paris"}}</tool_call>',
     [W], True, None),
    ("q05", '<tool_call>{"name": "get_time", "arguments": {}}</tool_call>', [("get_time", {})], True, None),
    ("q06", '<tool_call>{"name": "get_time"}</tool_call>', [("get_time", {})], True, None),
    ("q07", '<tool_call>{"name": "get_weather", "arguments": "{\\"city\\": \\"Paris\\"}"}</tool_call>',
     [W], True, None),
    ("q08", '<tool_call>{"name": "get_weather", "arguments": {"city": "Paris"}}</tool_call><|im_end|>',
     [W], True, None),
    ("q09", '<tool_call>{"name": "get_weather", "arguments": {"city": "Par', [], False, "cut off"),
    ("q10", '<tool_call>{"name": "get_weather", "arguments": {"city": "Paris"}}</tool_call>\n'
            '<tool_call>{"name": "set_timer", "argu', [W], False, "cut off"),
    ("q11", '<tool_call>{"name": "get_weather", "arguments": {"city": "Paris",}}</tool_call>', [], False,
     "malformed"),
    ("q12", '<tool_call>{name: get_weather}</tool_call>', [], False, "malformed"),
    ("q13", '<tool_call>{"name": "open_door", "arguments": {}}</tool_call>', [], False, "unknown tool"),
    ("q14", '<tool_call>{"name": "get_weather", "arguments": {"city": "Paris"}}</tool_call>'
            '<tool_call>{"name": "delete_everything", "arguments": {}}</tool_call>', [W], False, "unknown tool"),
    ("q15", '<tool_call></tool_call>', [], False, "empty"),
    ("q16", '<tool_call>{"arguments": {"city": "Paris"}}</tool_call>', [], False, "no name"),
    ("q17", '<tool_call>{"name": "get_weather", "arguments": ["Paris"]}</tool_call>', [], False, "not an object"),
    ("q18", '<tool_call>{"name": "get_weather", "name": "set_timer", "arguments": {"city": "Paris"}}</tool_call>',
     [], False, "duplicate"),
    ("q19", '<tool_call>{"name": "set_timer", "arguments": {"minutes": NaN}}</tool_call>', [], False,
     "not a number"),
    ("q20", '<tool_call>{"name": "get_weather", "arguments": {}}</tool_call>', [], False, "missing argument city"),
    ("q21", '<tool_call>{"name": "set_light", "arguments": {"room": "kitchen", "on": "yes"}}</tool_call>',
     [], False, "should be boolean"),
    ("q22", '<tool_call>{"name": "set_light", "arguments": {"room": "kitchen", "on": true, "color": "red"}}'
            '</tool_call>', [], False, "unexpected argument"),
    ("q23", '<tool_call>{"name": "set_mode", "arguments": {"mode": "party"}}</tool_call>', [], False,
     "allowed values"),
    ("q24", '<tool_call>{"name": "set_light", "arguments": {"room": "den", "on": true, "level": true}}</tool_call>',
     [], False, "should be integer"),
    ("q25", '<tool_call>[{"name": "get_weather", "arguments": {"city": "Paris"}}, '
            '{"name": "set_timer", "arguments": {"minutes": 5}}]</tool_call>', [W, T5], True, None),
    ("q26", '<tool_call>{"name": " get_weather ", "arguments": {"city": "Paris"}}</tool_call>', [W], True, None),
    ("q27", '<tool_call>{"name": "Get_Weather", "arguments": {"city": "Paris"}}</tool_call>', [], False,
     "unknown tool"),
    ("q28", '<tool_call>{"name": "get_weather", "arguments": {"city": "Paris"}, "parameters": {"city": "Rome"}}'
            '</tool_call>', [], False, "two argument fields"),

    # --- thinking blocks ---
    ("t01", '<think>The user wants weather. I will call get_weather.</think>\n'
            '<tool_call>{"name": "get_weather", "arguments": {"city": "Paris"}}</tool_call>', [W], True, None),
    ("t02", '<think>Maybe <tool_call>{"name": "set_timer", "arguments": {"minutes": 99}}</tool_call>? No.</think>'
            '<tool_call>{"name": "get_weather", "arguments": {"city": "Paris"}}</tool_call>', [W], True, None),
    ("t03", '<think>I could call {"name": "set_timer", "arguments": {"minutes": 1}} but it is not needed.'
            '</think>It is sunny.', [], True, None),
    ("t04", '<think>Thinking about it... I should call <tool_call>{"name": "get_weather", "arguments": '
            '{"city": "Paris"}}</tool_call>', [], False, "thinking"),
    ("t05", '<think>\n\n</think>\n\n<tool_call>{"name": "get_time", "arguments": {}}</tool_call>',
     [("get_time", {})], True, None),
    ("t06", 'prefilled reasoning that was cut... </think>\n<tool_call>{"name": "get_weather", "arguments": '
            '{"city": "Paris"}}</tool_call>', [W], True, None),
    ("t07", '<THINK>caps tags</THINK><tool_call>{"name": "set_timer", "arguments": {"minutes": 5}}</tool_call>',
     [T5], True, None),
    ("t08", '<thinking>other tag name</thinking>{"name": "get_weather", "parameters": {"city": "Paris"}}',
     [W], True, None),
    ("t09", '<think>a</think><think>b {"name": "set_timer", "arguments": {"minutes": 2}}</think>'
            '{"name": "get_weather", "parameters": {"city": "Paris"}}', [W], True, None),

    # --- Llama 3.2 bare JSON ---
    ("l01", '{"name": "get_weather", "parameters": {"city": "Paris"}}', [W], True, None),
    ("l02", '{"type": "function", "name": "get_weather", "parameters": {"city": "Paris"}}', [W], True, None),
    ("l03", '<|python_tag|>{"name": "get_weather", "parameters": {"city": "Paris"}}<|eom_id|>', [W], True, None),
    ("l04", '[{"name": "get_weather", "parameters": {"city": "Paris"}}, '
            '{"name": "set_timer", "parameters": {"minutes": 5}}]', [W, T5], True, None),
    ("l05", 'Let me check that. {"name": "get_weather", "parameters": {"city": "Paris"}}', [W], True, None),
    ("l06", '{"name": "get_weather", "parameters": {"city": "Paris"}}; '
            '{"name": "set_timer", "parameters": {"minutes": 5}}', [W, T5], True, None),
    ("l07", '{"name": "get_weather", "parameters": {"city": "Par', [], False, "cut-off"),
    ("l08", '<|python_tag|>{"name": "get_weather", "parameters": {"city": ', [], False, "cut-off"),
    ("l09", '{"name": "launch_rocket", "parameters": {}}', [], False, "unknown tool"),
    ("l10", '```json\n{"name": "get_weather", "parameters": {"city": "Paris"}}\n```', [W], True, None),
    ("l11", '```json\n{"name": "get_weather", "parameters": {"city": "Pa', [], False, "cut off"),
    ("l12", 'Here is some data: {"temp": 20, "unit": "C"} and that is all.', [], True, None),
    ("l13", '{"type": "function", "function": {"name": "set_timer", "arguments": {"minutes": 5}}}', [T5], True,
     None),
    ("l14", 'The braces { and } are just text here.', [], True, None),
    ("l15", '{"name": "get_weather", "parameters": {"city": "Paris"}} {"name": "get_weather", "parameters": '
            '{"city": "Ro', [W], False, "cut-off"),

    # --- Llama 3.2 pythonic ---
    ("p01", '[get_weather(city="Paris")]', [W], True, None),
    ("p02", '[get_weather(city="Paris"), set_timer(minutes=5)]', [W, T5], True, None),
    ("p03", '[get_weather(city="Paris"), set_timer(minutes=', [], False, "cut off"),
    ("p04", '[get_weather(city=__import__("os").getcwd())]', [], False, "plain value"),
    ("p05", '[get_weather("Paris")]', [], False, "name(key=value)"),
    ("p06", '[add_task(title="buy milk", tags=["home", "shop"])]',
     [("add_task", {"title": "buy milk", "tags": ["home", "shop"]})], True, None),
    ("p07", '[format_disk(drive="C")]', [], False, "unknown tool"),
    ("p08", '[set_light(room="den", on=True, level=40)]', [("set_light", {"room": "den", "on": True, "level": 40})],
     True, None),
    ("p09", '[get_weather(city="Paris", city="Rome")]', [], False, "plain value"),
    ("p10", '[os.system(cmd="x")]', [], False, "name(key=value)"),

    # --- plain replies and odd input ---
    ("n01", 'It is 4 PM.', [], True, None),
    ("n02", '', [], True, None),
    ("n03", '<think>only thinking</think>', [], True, None),
    ("n04", 'x' * (64 * 1024 + 1), [], False, "too long"),
    ("n05", '<tool_call>' + '{"name": "get_time", "arguments": {}}</tool_call><tool_call>' * 8
            + '{"name": "get_time", "arguments": {}}</tool_call>', [("get_time", {})] * 8, False, "too many"),
    ("n06", '<tool_call>{"name": "add_task", "arguments": {"title": "a", "tags": '
            + '[' * 12 + ']' * 12 + '}}</tool_call>', [], False, "too deep"),
    ("n07", '<tool_call>{"name": "set_timer", "arguments": {"minutes": 2.5, "label": "tea"}}</tool_call>',
     [("set_timer", {"minutes": 2.5, "label": "tea"})], True, None),
    ("n08", '<tool_call>\n  {\n    "name": "get_weather",\n    "arguments": {\n      "city": "Paris",\n'
            '      "days": 3\n    }\n  }\n</tool_call>', [("get_weather", {"city": "Paris", "days": 3})], True, None),
]
