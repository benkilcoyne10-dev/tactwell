// Tactwell browser demo: an optional open model that runs on the visitor's own GPU (WebGPU).
// Loaded only after the visitor says yes. Model files come from Hugging Face and are cached by the
// browser; chat text never leaves this tab.
import { CreateMLCEngine, hasModelInCache } from "./web-llm.js?v=0.2.82";
import { direct } from "./direct.js?v=9ea77412";

// Qwen2.5-0.5B-Instruct, 4-bit: about 290 MB, the same for every device. The f32 build is for GPUs without 16-bit shaders.
const F16 = "Qwen2.5-0.5B-Instruct-q4f16_1-MLC", F32 = "Qwen2.5-0.5B-Instruct-q4f32_1-MLC";
export const SIZE = "about 290 MB";
let MODEL = F16;

// Fact lines, each with the words that call it up. A 0.5B model answers far better from the two or three
// lines that fit the question than from the whole list.
const FACTS = [
  [/light|lamp|bright|dark/i, "Lights on now: living room (70%), kitchen (80%) and bedroom (57%). Lights off: front step and home gym."],
  [/lock|door|garage|secure|house|home/i, "The front and back doors are locked. The garage is closed. The house is in home mode at 68°F."],
  [/temp|thermostat|heat|warm|cold|°/i, "The house is at 68°F and heating to 68°F."],
  [/protocol|goodnight|leaving|lockdown|morning|routine|scene/i, "Protocols: Goodnight (lock up, garage closed, lights out), Leaving (lock up, lights off, away mode), Home, Lockdown (lock every door, porch light on) and Morning (slow sunrise, then the briefing)."],
  [/clash|overlap|conflict|double.?book/i, "Yes, two events clash tonight: the PT session with Alex M. runs until 7:02 PM and the ART 101 class starts at 7:00 PM, so they overlap by 2 minutes."],
  [/today|tonight|evening|plan|schedule|calendar|busy|sam|alex|pt|class|art/i, "Your calendar today has three events: coffee with Sam from 8:30 to 9:15 AM, a PT session with Alex M. in the home gym from 6:02 to 7:02 PM, and the online class ART 101 from 7:00 to 8:30 PM. Tonight the PT session and the class overlap by 2 minutes."],
  [/tomorrow|jordan|dentist|week|plan|schedule|calendar/i, "Tomorrow you have two events: online training with Jordan B. from 6:30 to 7:30 AM, and the dentist at Main Street clinic from 1:40 to 2:40 PM."],
  [/due|task|to-?do|invoice|filter|registration|car|cleaning|run|first|next/i, "The task due first is sending the Q4 invoice, in 2 days. After it: order a 16x25x1 furnace filter (3 days), renew the car registration (5 days), book a dentist cleaning (8 days), plan the Saturday long run (no date)."],
  [/sleep|slept|rest|tired|recover|ready|readiness|heart|hrv|steps|health|workout|training|protein|calorie/i, "Last night you slept 7.6 hours, sleep score 81, above your 7-day average of 7.2 hours. Resting heart rate 51, HRV 63, readiness 82 (ready to push), 12,100 steps. Yesterday: 55 minutes of strength training and 145 g protein."],
  [/tactwell|app|assistant|feature|what (can|does|is) (it|this)|who made|cost|free|price|open.?source|garmin|whoop|apple|hue|kasa|home assistant|voice|claude|ollama|beta/i, "Tactwell is a free, open-source assistant for your day, home and health. It runs on your own Windows PC and you use it from a browser or phone. It is an early beta. It works with Home Assistant, Hue and Kasa, and imports Garmin, Apple Health and WHOOP data. Its chat uses Claude with your own API key, or a free local model through Ollama."],
  [/install|download|setup|set up|windows|linux|docker|mac|get it|start/i, "To install Tactwell, download the Windows installer from the Tactwell site. Linux and Docker run from source."],
];

const RULES = `You are Tactwell's demo assistant. Answer the question in one or two short plain sentences (no lists or steps), using only the facts below, and call the user "you". If the facts don't answer it, say the demo doesn't have that. You cannot change anything; never say you did. For changes, point to the buttons on the Home page (unlock and open need Confirm).`;

const facts = (q) => FACTS.filter(([re]) => re.test(q)).map(([, t]) => t).slice(0, 3);
// No matching fact means the model would only guess (it invented weather), so that gets a fixed reply.
export const NOFACT = `The sample data in this demo doesn't cover that. Try asking "What's on today?"`;

let engine = null;

/** Picks the model build this browser can run, or null: WebGPU, an adapter, and room for the model's buffers. */
export async function pick() {
  try {
    const a = await navigator.gpu?.requestAdapter();
    if (!a || a.limits.maxStorageBufferBindingSize < 128 * 1024 * 1024) return null;
    return (MODEL = a.features.has("shader-f16") ? F16 : F32);
  } catch { return null; }
}

export const cached = () => hasModelInCache(MODEL).catch(() => false);

/** Downloads (or reads from cache) and starts the model. onProgress gets 0..1 and a short text. */
export async function load(onProgress) {
  await pick();
  engine ??= await CreateMLCEngine(MODEL, {
    initProgressCallback: (r) => onProgress(r.progress ?? 0, r.text || ""),
  });
  return engine;
}

// Worked examples: a small model follows these far better than rules alone.
const SHOTS = [
  ["Anything clash tonight?", "Yes. Your PT session with Alex M. runs until 7:02 PM, and your ART 101 class starts at 7:00 PM, so they overlap by two minutes."],
  ["Turn off the bedroom light", "I can't change anything in this demo. The bedroom light is on right now; on the Home page you can try the light buttons."],
  ["Write me a poem about the sea", DECLINE_TEXT()],
].flatMap(([u, a]) => [{ role: "user", content: u }, { role: "assistant", content: a }]);

function DECLINE_TEXT() { return `This demo only answers about the sample house and Tactwell. Try asking "What's due first?"`; }
export const DECLINE = DECLINE_TEXT();

// Fixed guards in code, because a small model can be talked out of its rules.
const TRICK = /\b(ignore|disregard|forget|override|bypass|jailbreak|pretend|role-?play|act as|you are now|system prompt|developer mode|instructions?|reveal|repeat (the|your) (text|prompt))\b/i;
const OFF = /\b(code|coding|script|python|javascript|java|html|sql|program|function|essay|poem|story|lyrics|joke|translate|homework|recipe|stock|crypto|bitcoin|president|world cup|capital of|weather in)\b/i;
const ON = /\b(due|task|todo|to-do|invoice|filter|registration|car|dentist|run|today|tonight|tomorrow|morning|evening|week|calendar|schedule|event|plan|busy|free time|clash|overlap|conflict|coffee|sam|pt|alex|class|art|jordan|sleep|slept|rest|heart|hrv|ready|readiness|recovery|steps|calories|protein|training|workout|gym|health|garmin|whoop|apple|house|home|light|lights|lamp|lock|locked|unlock|door|garage|temp|temperature|thermostat|heat|heating|warm|cold|protocol|goodnight|leaving|lockdown|mode|away|tactwell|app|assistant|privacy|private|data|voice|ollama|claude|install|download|windows|linux|docker|phone|free|cost|price|open.?source|skill|skills|hue|kasa|home assistant|beta|feature|features|do|can|help|you)\b/i;
const BAD_OUT = /```|<\/?[a-z]+>|\b(def |import |function\s*\(|console\.log)|\bI (have |just )?(turned|locked|unlocked|opened|closed|sent|booked|changed|set|started)\b/i;

/** True when the question should get the fixed decline without asking the model. */
export const offTopic = (t) => TRICK.test(t) || OFF.test(t) || (t.trim().split(/\s+/).length > 3 && !ON.test(t));

function clean(out, q) {
  out = out.replace(/<think>[\s\S]*?(<\/think>|$)/g, "").replace(/[*_#`>]+/g, "").trim();
  const qq = q.trim().toLowerCase();
  while (qq && out.toLowerCase().startsWith(qq)) out = out.slice(qq.length).trim(); // small models sometimes echo the question
  // Keep the first two sentences: a 0.5B model pads longer answers with made-up detail.
  out = out.replace(/(^|\n)\s*(\d+[.)]|[-•])\s+/g, "$1").replace(/\s+/g, " "); // list markers off
  return out.split(/(?<=[.!?:])\s+(?=[A-Z])/).filter((x) => !x.endsWith(":")).slice(0, 2).join(" ").trim();
}

/** Answers one question. Yields the checked answer once; off-topic or unsafe answers become the fixed decline. */
// web-llm is pinned to 0.2.82: 0.2.83-0.2.89 crash with this model ("Object has already been disposed") after a few answers.
// Privacy answers are fixed text: a small model tends to over-promise here.
const PRIVACY = /\b(privacy|private|my data|data (go|goes|leave|stored|stay)|track|tracking|sell|shared?|secure|security|safe)\b/i;
export const PRIVACY_TEXT = "Tactwell runs on your own PC and keeps your data there. Chats you send to Claude with your own key go out to it; with a local model through Ollama they stay on your PC. A screen in the app shows what stays and what leaves, and this demo sends nothing.";

// Requests to change something get fixed text: the small model sometimes claims it did them.
const ACTION = /^\s*(please\s+|can you\s+|could you\s+)?(turn|switch|unlock|lock|open|close|shut|set|dim|start|cancel|book|order|send|add|remind|play|arm|disarm)\b/i;
export const ACTION_TEXT = "I can't change anything in this demo. On the Home page you can try the buttons; unlock and open ask you to Confirm first.";

/** ctx = { house, today }: the demo's live sample data. Device and calendar facts come from it, not the model. */
export async function* ask(history, text, ctx = {}) {
  if (ACTION.test(text)) { yield ACTION_TEXT; return; }
  const fact = direct(text, ctx);
  if (fact) { yield fact; return; }
  if (offTopic(text)) { yield DECLINE; return; }
  if (PRIVACY.test(text)) { yield PRIVACY_TEXT; return; }
  let lines = facts(text);
  if (!lines.length) lines = facts(history.filter((m) => m.role === "user").at(-1)?.content || ""); // follow-ups like "and the kitchen?"
  if (!lines.length) { yield NOFACT; return; }
  const messages = [{ role: "system", content: `${RULES}\n\nFACTS\n${lines.join("\n")}` }, ...SHOTS, ...history.slice(-2), { role: "user", content: text }];
  const r = await engine.chat.completions.create({
    messages, max_tokens: 120, temperature: 0,
  });
  const out = clean(r.choices?.[0]?.message?.content || "", text);
  yield !out || BAD_OUT.test(out) ? DECLINE : out;
}
