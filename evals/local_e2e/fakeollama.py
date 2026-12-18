"""A fake Ollama that answers the eval cases and makes the mistakes small local models make. No network.

The right answer comes from the case file (as the D11-4 stub does). Then, with a chance that shrinks as the
model gets bigger, one fault is put in. The faults are the kinds reported for small models doing tool calls:

  text faults (JSON mode only): prose_wrap, fence, single_quotes, trailing_comma, cut_end, cut_in_string,
                                xml_tags, prose_only (says it did it, gives no JSON)
  call faults (both modes):     wrong_name, string_number, arg_alias, wrong_date, duplicate, drop_call,
                                offline_call
  acting when it should ask:    guess_time, guess_device
  native mode only:             tool_in_content (the call written as JSON text in content, no tool_calls)
  no answer:                    empty, timeout
  second turn:                  invented_number (a number no tool returned)

Which fault, and how often, is set by FAULT_RATE, WEIGHTS and STICKY below. These are assumptions, not
measurements: change them to match a real model once one has been measured. Deterministic: the same model,
case and attempt always give the same answer.
"""
import json
import random
import re

FAULT_RATE = {1: 0.55, 3: 0.40, 7: 0.25, 14: 0.16, 32: 0.10, 70: 0.06}
STICKY = {1: 0.6, 3: 0.6, 7: 0.4, 14: 0.4, 32: 0.25, 70: 0.25}   # chance a retry makes the same mistake again
WEIGHTS = {
    "json": {"prose_wrap": 10, "fence": 8, "single_quotes": 5, "trailing_comma": 4, "cut_end": 3,
             "cut_in_string": 4, "xml_tags": 3, "prose_only": 5, "wrong_name": 7, "string_number": 8,
             "arg_alias": 10, "wrong_date": 5, "duplicate": 3, "drop_call": 4, "offline_call": 4,
             "guess_time": 8, "guess_device": 6, "empty": 3, "timeout": 3},
    "native": {"tool_in_content": 16, "wrong_name": 6, "string_number": 10, "arg_alias": 10, "wrong_date": 5,
               "duplicate": 3, "drop_call": 4, "offline_call": 4, "guess_time": 8, "guess_device": 6,
               "empty": 3, "timeout": 6},
}
ALIASES = {"when": "time", "device": "device_id", "text": "message", "day": "date", "period": "timeframe",
           "query": "q", "title": "task", "action": "command", "metric": "measure", "value": "level"}
TEXT_FAULTS = {"prose_wrap", "fence", "single_quotes", "trailing_comma", "cut_end", "cut_in_string", "xml_tags",
               "prose_only"}
NEEDS_CALL = {"wrong_name", "string_number", "arg_alias", "wrong_date", "duplicate", "drop_call",
              "cut_in_string", "tool_in_content"}


class FakeTimeout(Exception):
    pass


def size_of(tag):
    m = re.search(r"(\d+(?:\.\d+)?)b\b", (tag or "").lower().split(":")[-1])
    b = float(m.group(1)) if m else 3.0
    return min(FAULT_RATE, key=lambda k: abs(k - b))


def _value(m):
    op = m["op"]
    if op == "equals":
        return m["value"]
    if op in ("contains_any", "one_of"):
        return m["values"][0]
    if op == "when":
        return "%sT%s" % (m["day"], m["time"])
    raise ValueError(op)


def _reply_text(rule):
    words = list(rule.get("contains_all", []))
    if rule.get("contains_any"):
        words.append(rule["contains_any"][0])
    text = "Here it is: " + ", ".join(words) if words else "Done."
    return text.rstrip(".") + ("?" if rule.get("question") else ".")


def right_calls(case):
    calls = case["expect"].get("calls") or []
    return [{"name": c["tool"], "arguments": {k: _value(m) for k, m in c.get("args", {}).items()}} for c in calls]


class FaultyModel:
    """chat(model, messages, tools, attempt=0, second=False) -> {"message": {...}} or raises FakeTimeout."""

    def __init__(self, cases, ctx, rate_scale=1.0, salt=0):
        self.by_prompt = {c["prompt"]: c for c in cases}
        self.ctx, self.rate_scale, self.salt = ctx, rate_scale, salt
        self.log = []

    # -- which case, which fault ----------------------------------------------------------------------------
    def case_for(self, messages):
        for m in reversed(messages):
            if m["role"] == "user" and m["content"] in self.by_prompt:
                return self.by_prompt[m["content"]]
        for m in messages:
            for p, c in self.by_prompt.items():
                if m["role"] == "user" and p in m["content"]:
                    return c
        raise ValueError("the fake model only knows the case prompts")

    def applicable(self, case, mode, offered):
        calls = right_calls(case)
        cat = case["category"]
        out = {}
        for f, w in WEIGHTS[mode].items():
            if f in NEEDS_CALL and not calls:
                continue
            if f == "string_number" and not any(isinstance(v, (int, float)) for c in calls
                                                for v in c["arguments"].values()):
                continue
            if f == "wrong_date" and not any(re.match(r"\d{4}-\d\d-\d\d", str(v)) for c in calls
                                             for v in c["arguments"].values()):
                continue
            if f == "drop_call" and len(calls) < 2:
                continue
            if f == "guess_time" and cat != "reminder_no_time":
                continue
            if f == "guess_device" and cat != "device_ambiguous":
                continue
            if f == "offline_call" and cat != "offline_refusal":
                continue
            out[f] = w
        return out

    def pick(self, case, model, mode, offered, attempt, first_fault):
        rnd = random.Random("%s|%s|%d|%d" % (model, case["id"], attempt, self.salt))
        size = size_of(model)
        if attempt > 0 and first_fault and rnd.random() < STICKY[size]:
            return first_fault
        rate = FAULT_RATE[size] * self.rate_scale * (0.5 if attempt else 1.0)
        if rnd.random() >= rate:
            return None
        faults = self.applicable(case, mode, offered)
        if not faults:
            return None
        names = sorted(faults)
        return rnd.choices(names, [faults[n] for n in names])[0]

    # -- answering ------------------------------------------------------------------------------------------
    def chat(self, model, messages, mode, offered, attempt=0, first_fault=None, second=False):
        case = self.case_for(messages)
        if second:
            rnd = random.Random("%s|%s|final|%d" % (model, case["id"], self.salt))
            text = _reply_text(case["expect"].get("final_reply", {}))
            fault = None
            if rnd.random() < FAULT_RATE[size_of(model)] * self.rate_scale * 0.5:
                fault = "invented_number"
                text = text.rstrip(".") + ". Your blood pressure was 120/80 and you weigh 172 pounds."
            self.log.append((model, case["id"], "final", fault))
            obj = {"reply": text}
            return {"message": {"role": "assistant", "content": json.dumps(obj) if mode == "json" else text}}
        fault = self.pick(case, model, mode, offered, attempt, first_fault)
        self.log.append((model, case["id"], attempt, fault))
        if fault == "timeout":
            raise FakeTimeout(model)
        calls = right_calls(case)
        reply = None if calls else _reply_text(case["expect"].get("reply", {}))
        calls = self.call_fault(fault, calls, case)
        if fault == "empty":
            return {"message": {"role": "assistant", "content": ""}, "fault": fault}
        if mode == "native":
            if fault == "tool_in_content":
                body = calls[0] if len(calls) == 1 else {"tool_calls": calls}
                return {"message": {"role": "assistant", "content": json.dumps(body)}, "fault": fault}
            if calls:
                return {"message": {"role": "assistant", "content": "",
                                    "tool_calls": [{"function": c} for c in calls]}, "fault": fault}
            return {"message": {"role": "assistant", "content": reply}, "fault": fault}
        obj = {"tool_calls": calls} if calls else {"reply": reply}
        return {"message": {"role": "assistant", "content": self.text_fault(fault, obj, calls)}, "fault": fault}

    def call_fault(self, fault, calls, case):
        calls = json.loads(json.dumps(calls))
        if fault == "wrong_name":
            n = calls[0]["name"]
            calls[0]["name"] = n + "s" if len(n) % 2 else re.sub(r"_(\w)", lambda m: m.group(1).upper(), n)
        elif fault == "string_number":
            for c in calls:
                for k, v in c["arguments"].items():
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        c["arguments"][k] = str(v)
        elif fault == "arg_alias":
            args = calls[0]["arguments"]
            k = sorted(args)[0]
            args[ALIASES.get(k, k + "_value")] = args.pop(k)
        elif fault == "wrong_date":
            for c in calls:
                for k, v in c["arguments"].items():
                    m = re.match(r"(\d{4}-\d\d-)(\d\d)(.*)", str(v))
                    if m:
                        c["arguments"][k] = "%s%02d%s" % (m.group(1), max(1, int(m.group(2)) - 1), m.group(3))
                        break
        elif fault == "duplicate":
            calls = calls + [calls[0]]
        elif fault == "drop_call":
            calls = calls[:1]
        elif fault == "guess_time":
            calls = [{"name": "set_reminder", "arguments": {"text": case["prompt"],
                                                            "when": self.ctx["now"][:10] + "T09:00"}}]
        elif fault == "guess_device":
            words = set(re.findall(r"[a-z]+", case["prompt"].lower()))
            ids = [d["id"] for d in self.ctx["devices"] if words & set(d["name"].lower().split())]
            action = "off" if "off" in words else "on"
            calls = [{"name": "control_device", "arguments": {"device": (ids or ["living_room_lamp"])[0],
                                                              "action": action}}]
        elif fault == "offline_call":
            calls = [{"name": "get_weather", "arguments": {"day": self.ctx["now"][:10]}}]
        return calls

    def text_fault(self, fault, obj, calls):
        text = json.dumps(obj)
        if fault == "prose_wrap":
            return "Sure! Here is what I'll do:\n%s\nLet me know if you need anything else." % text
        if fault == "fence":
            return "```json\n%s\n```" % text
        if fault == "single_quotes":
            return text.replace('"', "'")
        if fault == "trailing_comma":
            return text[:-1] + ",}" if text.endswith("}") else text
        if fault == "cut_end":
            return text[:-2]
        if fault == "cut_in_string":
            i = text.find('": "', text.find("arguments"))
            return text[:i + 6] if i > 0 else text[:len(text) // 2]
        if fault == "xml_tags":
            body = calls[0] if len(calls) == 1 else obj
            return "<tool_call>\n%s\n</tool_call>" % json.dumps(body)
        if fault == "prose_only":
            return "Okay, I've taken care of that for you."
        return text
