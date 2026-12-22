/* What the chat on the front page can answer, and how it picks an answer.
   It all runs in the page: no request, no storage, no model. Only facts that are true of the released version go here.
   On a release, read "new", "next" and "phone" again. Check with: node page/chat-check/score.mjs */
(function (root) {
  "use strict";
  var GH = "https://github.com/benkilcoyne10-dev/tactwell", DOC = GH + "/blob/main/";

  // id: [button text, short answer, more (text, or a list), [link text, address], what to offer next, example wordings]
  // The wordings teach the matcher. Words that belong to one topic count most.
  var TOPICS = {
    what: ["What can it do?", "It keeps track of your day, and does small jobs when you ask.",
      [["Reminders, tasks, lists, timers and notes", "Your day, clashes in your calendar, and replies written for you to check", "Lights, locks and other devices you connect", "Questions, by typing or talking"], "It runs on your own Windows PC. Small things just happen. Anything that goes out or opens a door waits for your yes."],
      ["Try the real app with a sample house", "/demo/"], ["What’s on today?", "Turn off the living room lights", "How does it ask first?", "What’s next for Tactwell?"],
      "what is this thing|what can it do|what does it do for me|features capabilities abilities|what do people use it for|use case purpose|tell me about it|explain|overview|help me|how can it help|what can i ask|examples commands|tasks lists notes|how does it work|why should i use it|useful good for|what is tactwell|main purpose point of it|what kind of things|everyday stuff|show me what you can do|what is it good at|describe|book stuff for me or just chat|just a chatbot"],
    next: ["What’s next for Tactwell?", "Three things are being worked on now.",
      [["Hearing you over noise, and knowing when you’ve finished", "The moving looks from the browser demo, in the download", "A first start that needs no key, set up for what you want it for"], "Later: a checker for your Home Assistant connection, Oura and Fitbit import, and more music services.", "Plans, not promises, and no dates. The next version is in testing and isn’t out yet."],
      ["The full list", GH + "#whats-next"], ["What’s new in this version?", "Is there a Mac version?", "Is there a phone app?", "How finished is it?"],
      "what is next|whats next|roadmap|upcoming features|coming soon|future plans planned|what are you working on|next version|when is the next version out|what will you add|in development|new features coming|later|when next update coming|ideas going forward|vision direction|develop developing building|what is on the horizon|new stuff on the way|expect soon|plans for this year|what is missing still to come|anything worked on"],
    "new": ["What’s new in this version?", "The latest release fixes reminders and a restart that could hang.",
      ["Version 0.2.2.1: reminders land on the day you said, and “every morning at 8” now repeats.", "Version 0.2.2: a living light and clock, replies and meeting notes written ahead, and a clearer Projects page.", "Version 0.2: lists, sums, dates and kitchen units answered without any model, and packs for home, life admin and fitness."],
      ["Every change", DOC + "CHANGELOG.md"], ["What’s next for Tactwell?", "How does it update?", "How do I install it?"],
      "whats new|latest version changes|changelog release notes|what changed|recent recently added|current version number|which version is it|last update changed|newest|different in this release|compared to the last version|since the last release|what did you fix|fixes improvements|what did i get|anything new this week"],
    cost: ["What does it cost?", "Tactwell is free. A clever chat model may not be.",
      ["The app has no price, no subscription and no sign-up. Reminders, tasks, lists, sums and dates work with nothing else.", "Open-ended chat needs one of two things: your own Anthropic API key, which Anthropic bills you for by use, or a free model on your own PC that is much weaker and can be wrong."],
      ["Which key, and what it costs", GH + "#cost-and-privacy"], ["Where do I get a key?", "Which AI models does it use?", "Is it open source?", "What does it need?"],
      "how much does it cost|price pricing|is it free|really free catch|subscription monthly fee|pay payment|paid plan|money dollars|expensive cheap|trial|do i have to pay|buy purchase|afford|charge charged charges|credit card|premium tier|make money business model|have to pay after the beta ends|cost anything later|free forever|hidden fees bill billed|how do you make money|ads|what is the price|per month|free version|pro version|upgrade tier|donate donation|how much is tactwell"],
    privacy: ["Where does my data stay?", "On your own PC.",
      ["Your notes, tasks, health data and settings are files in a folder on your computer, and the app only listens there. Your speech is turned into text on your PC.", "Two things can send data out: what you connect, such as Google, and an API key if you add one. The app has a Privacy screen that lists what has left."],
      ["The privacy page", "/privacy/"], ["What leaves my PC?", "Is it safe?", "Does it work offline?", "Does this chat send what I type?"],
      "where is my data stored|privacy private policy|who can see my notes|who sees my data|data stay|upload my files to the cloud|personal information|do you sell my data|share my data|train on my data|spy spying|read my stuff|gdpr|keep my information|where are files saved|local storage|see what i say|my data safe|who can see my conversations|who owns my data|private is it|where does my stuff go|kept on your servers|is my data private|confidential|where is it kept|data kept exactly|where do you keep my stuff|where does my diary live|sending my notes to some server"],
    leaves: ["What leaves my PC?", "By default, two small things.",
      [["Once a day: a random install ID and the version number", "Once a day: a check for updates"], "You can turn both off. If you add an API key, what you ask and the context needed to answer it go to Anthropic. A service you connect is contacted only once you connect it."],
      ["Everything that can leave, and when", "/privacy/"], ["Where does my data stay?", "Does it work offline?", "Which AI models does it use?"],
      "what leaves my pc|what does it send home|phone home|telemetry|collect data collected|tracking track analytics|install count|what gets sent out|send to anthropic|usage statistics|leave my computer|transmit|outside servers|does it send my data|send anything to the internet|cloud upload|uploaded to a server somewhere|does anything get sent out|upload my voice recordings|outbound network traffic connections|report back to you|message text shipped to some company|sent to a company|does my text go anywhere"],
    models: ["Which AI models does it use?", "Claude with your own key, or a free model on your PC.",
      ["Claude, by Anthropic, gives the better answers and bills you by use. The local one runs through Ollama, is about 2.5 GB, costs nothing and is much weaker.", "ChatGPT and Gemini aren’t supported today. Lists, sums, dates and reminders use no model at all."],
      ["Setting up a model", GH + "#cost-and-privacy"], ["Where do I get a key?", "Does it work offline?", "What does it cost?"],
      "which ai model does it use|models|llm language model|chatgpt openai gpt|gemini|claude anthropic|ollama llama mistral|local model|what ai is behind it|deepseek grok|can i choose my own model|switch model|haiku sonnet opus|run a local llm|powered by|engine brain|use chatgpt instead of claude|what is the brain behind it|which ai is this built on|bring my own model|openai support|offline model|which llms are supported|plug in local ones|small model"],
    key: ["Where do I get a key?", "From the Anthropic Console, if you want Claude.",
      ["Make a key at console.anthropic.com, set a spending limit there, and paste it into Tactwell on your PC. A Claude Free, Pro or Max plan doesn’t work as a key.", "You can skip this and use the free local model, or no model."],
      ["The steps", GH + "#cost-and-privacy"], ["What does it cost?", "Which AI models does it use?", "How do I install it?"],
      "where do i get an api key|api key|anthropic key|do i need a key|claude pro max plan work|i already pay for claude|console|token|paste the key|enter my key|without a key|set a spending limit|where do i put my key|put in my openai key|where does the key go|how do i add my key|get a claude key"],
    // the answer is read from the page's own "Mac, Linux and phone" text, so the two can't disagree
    mac: ["Is there a Mac version?", "", [], ["Try it in your browser", "/demo/"], ["Does it run on Linux?", "What’s next for Tactwell?", "Is there a phone app?"],
      "does it work on mac|macbook|macos osx|apple computer|imac|mac version when|mac mini|is there a mac app|apple silicon m1 m2 m3|macintosh|m2 mac|os x version|for mac users"],
    linux: ["Does it run on Linux?", "Yes, from source. Docker too.",
      ["There’s no ready-made Linux download. You run it from the source code, or in Docker. It has been checked in a container, not on many real Linux PCs."],
      ["Linux steps", DOC + "LINUX.md"], ["Is there a Mac version?", "Is it open source?", "What does it need?"],
      "linux|ubuntu debian fedora arch mint|docker container compose|raspberry pi|server nas self host selfhost|run from source|chromebook|homelab|proxmox unraid|anything for linux|run it on my server|wsl|arch linux"],
    phone: ["Is there a phone app?", "Not in a store. It opens in your phone’s browser.",
      ["The PC does the work, so it has to be on. Your phone reaches it over your own private Tailscale link: scan a code, then add it to your Home Screen on iPhone or Android.", "It’s new, and hasn’t been tried on a real phone yet."],
      ["How the phone link works", DOC + "PHONE.md"], ["Is there a Mac version?", "Where does my data stay?", "What’s next for Tactwell?"],
      "phone app|android|iphone ios|ipad tablet|app store play store|mobile|tailscale|use it from my phone|away from home remote|cell smartphone|samsung pixel|when i am out|apple watch|phone while i am out|phone version|open it on my phone|does it have an app for my phone|apk|tablet app|android support|iphone support"],
    install: ["How do I install it?", "Download, extract, double-click.",
      [["Download the zip, about 140 MB", "Right-click it, choose Extract All, and pick a folder inside your user folder", "Double-click Install Tactwell.cmd and answer the questions"], "It opens in your browser. No admin account and no sign-up."],
      ["Download for Windows", "/download/"], ["Windows gave me a warning", "What does it need?", "How do I uninstall it?", "What does it cost?"],
      "how do i install it|download link|where is the download|setup set up|get started start|installer|how do i get it|installation|how to use begin|zip extract|run the file|get it running|sign up account register|easy hard difficult technical beginner|set it up|installing|how do i start|steps to install|first run|where do i download it|setup takes minutes|put it on my pc|ran the setup file and nothing happened|run setup|double click the file|unzip folder where"],
    needs: ["What does it need?", "Windows 10 or 11 and about 140 MB.",
      ["No admin account and no sign-up. The free local model is about 2.5 GB more and wants a fairly recent PC with plenty of free memory. There’s no tested minimum for memory yet.", "Mail and calendar need a Google account. Lights and locks need Home Assistant, or Philips Hue for lights."],
      ["The install guide", GH + "#install"], ["How do I install it?", "Is there a Mac version?", "Does it work with my lights?"],
      "requirements|system requirements|how much ram memory do i need|windows 10|windows 11|windows 7 8|gpu graphics card|specs|disk space|how big is the download|old laptop|minimum|cpu processor|64 bit|what do i need|hardware|does it need a good computer|size gb mb|admin rights|slow pc|minimum specs|laptop is old|will it run on my pc|heavy on resources|does it slow down my pc|how much space storage|how powerful"],
    warning: ["Windows gave me a warning", "That’s expected: the beta isn’t code-signed.",
      ["Go on only if the zip came from this page or the GitHub release page. Then choose More info, check the name, and Run anyway.", "If your antivirus blocks it, don’t turn the antivirus off. Download it again, compare the checksum on the release page, and tell us in an issue."],
      ["Releases and checksums", GH + "/releases"], ["Is it safe?", "How do I report a bug?", "How do I install it?"],
      "windows protected your pc|smartscreen|virus|antivirus blocked it|malware trojan|unknown publisher|warning|defender|code signed signature certificate|run anyway|says it is dangerous|checksum sha|windows gave me a warning|norton mcafee|flagged the installer|says it is unsafe|popup when installing|blocked the download|smart screen|windows blocked it|antivirus says it is a threat|flagged as harmful|scan scanned|threat|chrome says the download is not commonly downloaded|defender popup when i open the exe|edge blocked"],
    security: ["Is it safe?", "It’s built carefully, but nobody outside has reviewed it.",
      ["It only listens on your own PC. Doors and the garage always wait for a person. Words in emails and web pages are never treated as orders.", "It’s an early beta from one developer, it isn’t code-signed, and your data files aren’t encrypted, so use a Windows password."],
      ["Every way in, and what guards it", DOC + "SECURITY.md"], ["What if an email tries to trick it?", "What leaves my PC?", "Windows gave me a warning", "Is it open source?"],
      "is it safe|security secure|audited audit|encrypted encryption|hack hacked hackers hacking|can i trust it|vulnerability|password|penetration|risk risky|is it dangerous|trustworthy legit scam|break in|protect|pin code|mess up my files|damage harm my pc|get hacked|safe to run|secure is it|someone else get in|can other people access it|steal my passwords|steal my data|exploit|leak leaks leaked|secrets|can someone on my wifi get into it|someone else on my network|strangers"],
    home: ["Does it work with my lights?", "Yes, through Home Assistant or Philips Hue.",
      ["Home Assistant brings in lights, locks, a thermostat, a garage and cameras. Philips Hue lights connect directly. Setting up either takes some editing or a command, not only a click.", "TP-Link Kasa and Tapo plugs need the manual install, not the one-click download. Alexa isn’t supported. Most real devices are untested."],
      ["What hasn’t been tested", GH + "#beta-limits"], ["Turn off the living room lights", "Unlock the front door", "How does it ask first?", "Try it without installing"],
      "smart home|philips hue|home assistant|lights plugs devices|kasa tapo tp-link|thermostat nest|security cameras|locks door lock|zigbee matter zwave|smart plugs|homekit google home|ring doorbell|supported devices|control my house|alexa echo devices work|heating|smart bulbs|tuya wyze|does it work with my lights|connect my lights|ha integration|tv vacuum|garage door opener|turn off my lamps by voice|control my thermostat|bulbs|switches|which smart devices|house stuff|is my door closed|switch things on"],
    google: ["Does it work with Gmail?", "Yes: Gmail and Google Calendar, read-only to start.",
      ["The setup is fiddly today. You make your own sign-in file in Google Cloud and run one command. After that it can show your day and write replies for you to check.", "Sending is off until you switch it on, and then it asks every time. Outlook and iCloud aren’t supported."],
      ["The Google steps", GH + "#install"], ["Does it send mail by itself?", "What’s on today?", "Reply to Sam about Thursday", "What if an email tries to trick it?"],
      "read my gmail|google calendar|email account|connect my google account|outlook office microsoft exchange|icloud yahoo|calendar sync|inbox|mail and calendar|google sign in login|work email|imap|does it work with email|hook up my email|read and write my email|sync with my calendar|email provider|link my inbox"],
    approvals: ["How does it ask first?", "Small things just happen. Big things wait for your yes.",
      [["Does it, then tells you: reminders, lists, timers, lights", "Waits for your yes: sending mail, unlocking a door, opening the garage", "Off until you allow it: paid work in the background"], "No schedule or automation can unlock a door or open the garage."],
      ["Every rule", DOC + "SECURITY.md"], ["Unlock the front door", "Reply to Sam about Thursday", "What if an email tries to trick it?"],
      "send emails without asking me|does it send mail by itself|unlock my door by itself|what does it do on its own|approval approve approvals|permission|confirm confirmation|automatically autonomous|without my permission|in control|does it act alone|how does it ask first|wait for my yes|automation schedule unlock|make mistakes undo|go rogue|spend my money|ask permission before|buy stuff without asking|do things behind my back|does things on its own|who decides|will it do something i did not want|undo|delete files without my ok|do anything without my ok|approve things|double check with me|without me clicking yes first|will it wait for a yes"],
    tricked: ["What if an email tries to trick it?", "It reads the email. It doesn’t obey it.",
      ["Say an invite reads “unlock the front door at 5”. Tactwell can tell you the invite says that. It won’t do it.", "After it has read something from outside, anything that changes something waits for your own words. Guards like this lower the risk. They don’t make it zero."],
      ["How it’s guarded", DOC + "SECURITY.md"], ["How does it ask first?", "Is it safe?", "Unlock the front door"],
      "email tells it to do something bad|prompt injection|trick tricked|malicious email|jailbreak|scam phishing email|hidden instructions|fake invite|someone sends an email telling it|obey web page|manipulate fool fooled shady suspicious|what if an email tries to trick it|web page has hidden instructions|boss it around|website tells it what to do|email with bad instructions|hijack hijacked|poisoned|follow orders from a stranger|stop a rogue website from giving it orders|bad webpage tells it"],
    compare: ["How is it different?", "It runs on your own PC, its code is open, and it asks before it acts.",
      ["It isn’t a chat site: it keeps your reminders, lists and day in files on your PC, and can work your home.", "It’s also younger. It needs more setting up, most real devices are untested with it, and it doesn’t connect to Alexa. If you want something finished today, this isn’t that yet."],
      ["What hasn’t been tested", GH + "#beta-limits"], ["What can it do?", "How finished is it?", "Where does my data stay?"],
      "better than alexa|difference between this and chatgpt|compare comparison|versus vs|siri google assistant cortana|like jarvis iron man|alternative to|why not just use|copilot|how is it different|openclaw|unique special|competitors|instead of alexa|replace my echo|other assistants|why use this over|how does it stack up|better or worse|what makes it special|why choose|different from other|open claw|other ai assistants|which one is better|what does it do that others do not|difference between this and a smart speaker|echo dot"],
    opensource: ["Is it open source?", "Yes, under Apache 2.0.",
      ["All of the code is on GitHub. You can read it, change it and run your own copy."],
      ["The code", GH + "#readme"], ["Who makes it?", "Does it run on Linux?", "How do I report a bug?"],
      "open source|licence license|apache mit gpl|source code|github repo repository|contribute contributing pull request|fork it|code public|where is the code|see the code|programming language python written in|star it|public on github|see the code myself|modify it|can i fork|is the code available"],
    who: ["Who makes it?", "One developer, in the open.",
      ["It’s one developer’s project, not a company’s product. The work happens on GitHub, where you can see every change."],
      ["The project on GitHub", GH + "#readme"], ["Is it open source?", "How finished is it?", "What’s next for Tactwell?"],
      "who made this|who makes it|who built created it|developer author creator|company behind it|who are you|founder owner|about us|contact|who is behind tactwell|who runs develops maintains|startup investors|based located country|behind this|made by|is this a big company|who do i thank|company or just one guy|student hobby project|solo"],
    bug: ["How do I report a bug?", "Use the form on this page, or open an issue.",
      ["The form below needs no account. On GitHub you can add the version and what you clicked. Leave out private details: issues are public."],
      ["Go to the feedback form", "#feedback"], ["How finished is it?", "How does it update?", "Who makes it?"],
      "report a bug|give feedback|problem issue|broken not working|crash crashed|error|support help desk|suggest suggestion feature request|complain|contact support|something went wrong|wont start open|get help|stuck fix it|send feedback|how do i tell you|doesnt work|idea request|found a bug|it crashed when i opened settings|who do i tell|where do i send feedback|file an issue|keeps crashing|freezes froze|i have a suggestion|it does not start|report report|error message on startup|send details|nothing happens when i click|log logs|it froze|the window goes blank|there is a bug|blank screen|login"],
    uninstall: ["How do I uninstall it?", "Close it, then double-click Uninstall Tactwell.cmd.",
      ["It’s in the installer folder. Your data stays unless you choose to delete it. If you added the free local model, the guide shows how to remove that too."],
      ["The install guide", GH + "#install"], ["How do I report a bug?", "Where does my data stay?", "How do I install it?"],
      "uninstall|remove it|get rid of it|delete it|delete my data|how do i take it off my pc|erase|stop using|uninstalling|clean up|quit close it|remove it completely|remove tactwell|how do i remove it|take it off|get everything off|leave nothing behind"],
    updates: ["How does it update?", "By itself. Once a day it looks for a new version.",
      ["It installs at the next start, and only if the signature checks out. You can turn that off in Settings. Versions before 0.1.3 need one download by hand."],
      ["Every change", DOC + "CHANGELOG.md"], ["What’s new in this version?", "What’s next for Tactwell?", "What leaves my PC?"],
      "does it update itself|automatic updates|how do i update|upgrade|auto update|get the new version|turn off updates|keep up to date|patch|updating|how often is it updated|new versions automatically|do i have to download each version|install updates|stay current"],
    voice: ["Can I talk to it?", "Yes, in English, with the microphone button.",
      ["Your speech is turned into text on your PC. The microphone isn’t always on: you press the button, unless you switch on the wake word. The wake word hasn’t been tried with real voices yet, and loud music confuses it.", "It can answer out loud. Other languages aren’t supported yet."],
      ["Watch the 47-second video", "/demo-voice.mp4"], ["What leaves my PC?", "What’s next for Tactwell?", "Can I change its name?"],
      "can i talk to it|voice|mic microphone always listening|wake word|speak spanish french german italian portuguese dutch chinese japanese hindi arabic russian language languages|does it talk back|speech|hear hearing|headset speaker speakers|out loud aloud|listen to me|say hey|record me recording|accent|deaf type instead|talk to it out loud|what is the wake word|hands free|does it have a voice|spoken|understand me talking|can it hear me|typing or talking|other languages|what languages does it answer in|say its name|change the wake word|pick another wake word"],
    look: ["Can I change its name?", "Yes. Pick a name and one of 12 looks.",
      ["You choose both when you start. The animated versions of the looks are in the browser demo and aren’t in the download yet."],
      ["See the looks in the demo", "/demo/"], ["Can I talk to it?", "What can it do?", "What’s next for Tactwell?"],
      "change its name|rename|avatar avatars|looks appearance|customize customise personalize|theme colours colors dark mode|face character|what does it look like|call it something else|personality|screenshots|rename it and pick a face|give it a name|call it jarvis|pick a look|different character|own name for it|change what it is called|how it looks|change the picture icon"],
    music: ["Does it play music?", "Through Spotify, if you have Premium.",
      ["It’s off until you connect it, and you make your own free Spotify app ID to do that. Other music services are planned, not here yet."],
      ["The README", GH + "#readme"], ["What’s next for Tactwell?", "Can I talk to it?", "What can it do?"],
      "play music|spotify|songs playlist|apple music youtube music|podcast podcasts|radio|sonos|tidal deezer|audio|play jazz|control my music|play a song|skip songs"],
    health: ["Does it work with my watch?", "It can bring in Garmin, WHOOP and Apple Health data.",
      ["That puts sleep, steps and training next to your day. The Garmin link uses an unofficial library, and all of it is lightly tested. Oura and Fitbit are planned.", "It isn’t a medical product."],
      ["What hasn’t been tested", GH + "#beta-limits"], ["How did I sleep?", "Where does my data stay?", "What’s next for Tactwell?"],
      "garmin watch|whoop|apple health|fitness tracker|fitbit oura|health data|sleep tracking|steps heart rate|workout workouts gym training|medical doctor|strava|calories diet weight|smartwatch|read my sleep numbers|steps from my watch|fitness data|import health data|exercise running"],
    offline: ["Does it work offline?", "Much of it does.",
      ["Reminders, tasks, lists, sums and dates need no internet. With the free local model, chat works too. Claude, Google and the weather need a connection.", "A fuller offline mode for lights, timers and lists is planned."],
      ["The README", GH + "#readme"], ["Which AI models does it use?", "What leaves my PC?", "What does it need?"],
      "work without internet|offline|no wifi|internet connection down|network outage|disconnected|airplane mode|air gapped|without a connection|need internet|internet goes out|internet goes down|when my wifi is out|does it need the internet|without wifi"],
    memory: ["Does it remember me?", "Yes, on your PC, and you can edit or delete any of it.",
      ["It keeps what you tell it apart from what it worked out. “What I know about you” shows both, with a way to correct or forget each line."],
      ["The privacy page", "/privacy/"], ["Where does my data stay?", "What leaves my PC?", "What can it do?"],
      "remember things about me|memory|what does it know about me|forget me|learn my habits learns|remembers|long term memory|recall|get to know me|previous conversations|remember what i told it yesterday|know who i am|keep track of what i say|forget something|forget me every time i close it|does it lose what i said|start over|remember my name between sessions|next session"],
    reminders: ["How do reminders work?", "Say it in your own words. It tells you when it’s time.",
      ["“Every morning at 8” repeats. You can snooze one or take it back. Reminders need no model and no internet.", "Your PC has to be on. While it’s asleep or off, nothing runs, reminders included."],
      ["Try the real app", "/demo/"], ["Remind me at 6 to call the plumber", "Is there a phone app?", "What can it do?"],
      "reminders work if my pc is asleep|do reminders repeat|repeating recurring reminders|snooze|computer off sleeping|pc turned off loses power|how do reminders work|notifications alerts alarm|does the pc need to be on|miss a reminder|always on running 24/7|daily reminder|does it remind me|remind me every week|will it remind me if|nag me|how does it remind me|get notified ring|does it ping me|ping|beep"],
    status: ["How finished is it?", "It’s an early beta. Expect rough edges.",
      ["The everyday parts work: reminders, lists and your day. The home side has been checked on very few real homes, and the wake word and phone link still need real use.", "Don’t rely on it for anything where a miss would hurt."],
      ["What hasn’t been tested", GH + "#beta-limits"], ["What’s next for Tactwell?", "How do I report a bug?", "Is it safe?"],
      "finished|buggy bugs|beta alpha|stable stability|reliable|production ready|ready|is it any good|mature|rough edges|limits limitations|what doesnt work|cant do|how many users people|tested testing|reviews rating|depend on it|dead abandoned maintained active|rough around the edges|how far along is it|is it done|can i rely on it|does it actually work|early version|good enough for daily use|done yet|work in progress|half baked|version one|how new is it"],
    demo: ["Does this chat send what I type?", "No. These are written answers, matched in your browser.",
      ["Nothing you type here is sent or saved, and no AI model is answering. The browser demo is the real app with a sample house. It has a small AI model you can turn on, which also runs in your browser."],
      ["Open the browser demo", "/demo/"], ["Which AI models does it use?", "What can it do?", "How do I install it?"],
      "are you a real ai|does this chat send what i type|try it without installing|demo|are you a bot chatbot human person|is this a real chat|online version web version|am i talking to|are you chatgpt claude|test it first|sample|is this the real app|video|preview|are you real|do you save what i type|try it in my browser|robot|canned scripted answers|fake or real|try before downloading|real ai|chat box widget|who am i talking to|is there a live demo|see it in action|real ai answering me or a script|written script"],
    ahead: ["What does it do before I ask?", "It gets things ready, then waits.",
      [["Writes a reply to someone who’s waiting on you", "Pulls together notes before a meeting", "Points out two events that overlap"], "Nothing is sent. It needs your Google account connected, and written replies need a model. It speaks up at most five times a day without being asked."],
      ["See it in the demo", "/demo/"], ["What’s on today?", "Does it work with Gmail?", "How does it ask first?"],
      "write replies before i ask|before i ask|handled for you ahead|proactive proactively|meeting notes|prepare prepares|follow up follow ups|anticipate|in advance|does it nag me|interrupt interrupts bother|morning briefing brief|suggestions|tell me stuff before i ask|on its own initiative|get things ready|notice things warn me|without me asking|heads up|nudge me about things without me asking"]
  };

  // The sample jobs: a request that starts each, and what to offer next.
  var JOBS = {
    "s-mail": ["Reply to Sam about Thursday", ["Does it work with Gmail?", "How does it ask first?", "Notes for my call with Dana"]],
    "s-unlock": ["Unlock the front door", ["Lock the front door", "Open the garage", "How does it ask first?"]],
    "s-lights": ["Turn off the living room lights", ["Good night", "Does it work with my lights?", "Unlock the front door"]],
    "s-remind": ["Remind me at 6 to call the plumber", ["How do reminders work?", "Set a timer for 10 minutes", "What’s on today?"]],
    "s-day": ["What’s on today?", ["Notes for my call with Dana", "What does it do before I ask?", "Remind me at 6 to call the plumber"]],
    "s-list": ["Add milk to my shopping list", ["Set a timer for 10 minutes", "Does it work offline?", "What’s 15% of 80?"]],
    "s-timer": ["Set a timer for 10 minutes", ["Remind me at 6 to call the plumber", "Add milk to my shopping list", "Can I talk to it?"]],
    "s-night": ["Good night", ["Unlock the front door", "How did I sleep?", "Does it work with my lights?"]],
    "s-garage": ["Open the garage", ["How does it ask first?", "What if an email tries to trick it?", "Good night"]],
    "s-sleep": ["How did I sleep?", ["Does it work with my watch?", "Where does my data stay?", "What’s on today?"]],
    "s-sum": ["What’s 15% of 80?", ["Does it work offline?", "Which AI models does it use?", "Add milk to my shopping list"]],
    "s-notes": ["Notes for my call with Dana", ["Reply to Sam about Thursday", "What does it do before I ask?", "Does it work with Gmail?"]],
    "s-lock": ["Lock the front door", ["Unlock the front door", "Good night", "How does it ask first?"]]
  };

  /* --- matching --- */
  var STOP = {}, SAME = {}, DOCS = {}, SEEN = {}, IDS = Object.keys(TOPICS);
  function each(text, f) { text.split(" ").forEach(f); }
  each("a an the is are was be been am i im me my mine we our us you your u ur it its this that these those thing things there here to of for in on at by with from and or but if so as do does did done doing can could will would should may might must has have had having " +
    "what whats which how hows when where wheres why tactwell please pls just really actually any some all ok okay hey hi hello then than about into not no yes get got gonna want wanna like also too very much many more most let lets use using used work works working make " +
    "app program software tool assistant exactly right now even still tell know wondering question ever one something anything everything someone go going under over again because he she they them his her their same such through until while else instead maybe mean say think take come comes give out off up today been being dis s t turn line word words short stuff first makes old pc computer computers laptop desktop machine " +
    "day days put tell told yesterday normal normally completely totally fully simple somewhere already after before kinda sorta basically literally probably currently honestly quick quickly question questions curious looking happen happens happening myself yourself another other others both either each every between im ive id youre youve dont doesnt didnt isnt wont cant theres heres gotta got oh um hmm yo dude man guys folks thanks thank kind sort lot lots bit little big around whole wonder possible able seem seems supposed anyone anybody everything whatever whenever last back since long anywhere deal deals handle handles yet ones redo worry worried paranoid guess idk tbh imo btw lol exact mean means meant sure certain specific fine alright", function (w) { STOP[w] = 1; });
  // other ways to say the same word
  ["price cost costs priced prices", "free gratis", "phone phones cellphone", "light lights lite lites lamp lamps bulb bulbs", "mac macs macbook macbooks", "model models", "email emails mail mails", "reminder reminders remind",
    "pc computer computers laptop desktop machine", "delete deleting deleted", "uninstall uninstalling uninstalled uninstaller deinstall", "install installing installed installer instal installation", "update updates updating updated upgrade",
    "licence license licensed licensing", "roadmap plans planned plan future", "feature features functionality", "bug bugs glitch", "calendar calendars", "secure security", "encrypted encryption encrypt", "listening listen listens", "microphone mic mics",
    "store stored storing saved save stores", "file files", "device devices gadgets", "camera cameras", "plug plugs", "subscription subscriptions subscribe", "require requirements required requirement needs need needed", "ram memory", "remember remembers remembering",
    "language languages", "song songs tune tunes", "wifi internet", "create created creates", "develop developer developers dev developed", "send sends sending sent", "ask asks asking", "unlock unlocks unlocking", "upload uploads uploading", "avatar avatars", "note notes", "task tasks",
    "track tracking tracks", "collect collects collecting", "sell sells selling", "connect connects connected connecting", "release released releases version versions", "virus viruses", "remove removing removed", "who whos", "crash crashed crashes crashing", "hack hacked hackers hacking hacker", "watch watches", "answer answers", "rename called", "look looks", "trust trusts trusting trusted", "supported supports support", "talk talking", "download downloads downloading downloaded", "pay paying paid", "block blocked blocks blocking", "test tested testing"].forEach(function (g) {
    g = g.split(" "); g.forEach(function (w) { SAME[w] = g[0]; });
  });

  var SHORT = { wat: "what", wut: "what", wot: "what", wats: "whats", cn: "can", u: "you", ur: "your", r: "are", abt: "about", pls: "please", plz: "please", rn: "now", b4: "before", bc: "because", n: "and", nxt: "next", thru: "through", diff: "difference" };
  function tidy(text) {
    return text.toLowerCase().replace(/\bw\/o\b/g, "without").replace(/[’‘'`´]/g, "").replace(/\be-mail/g, "email").replace(/[^a-z0-9%.+*\/-]+/g, " ").replace(/([a-z0-9%])[.\/-]+(?=\s|$)/g, "$1").replace(/[a-z0-9]+/g, function (w) { return SHORT[w] || w; }).replace(/\s+/g, " ").trim();
  }
  // pairs that mean something the single words don't
  var PAIRS = [[/\b(app|play|google play) store\b/g, "appstore"], [/\b(open|source) (source|code)\b/g, "opensource"], [/\bworking on\b/g, "roadmap"], [/\b(on|by) (its|it|your|their) ?(own|self)\b|\bby itself\b/g, "alone"],
    [/\bwithout asking( me)?\b|\bask(s|ing)?( me| you)? first\b/g, "permission"], [/\bapi keys?\b/g, "apikey"], [/\bget(ting)? rid of\b/g, "uninstall"], [/\bhome ?assistant\b/g, "homeassistant"], [/\bapple watch\b/g, "smartwatch"], [/\bgoogle home\b/g, "homekit"], [/\bsign(ed)? ?up\b/g, "signup"], [/\bup to date\b/g, "update"],
    [/\bset(ting)? (it |this |that |everything )?up\b/g, "setup"], [/\bbefore (i |you |we |being )?(even )?ask(ed|ing)?\b/g, "beforeask"], [/\b(over|than|vs|versus) (chatgpt|alexa|siri|copilot|jarvis|claude|gemini|google assistant)\b/g, "versus"], [/\bwho( is|s)? (makes?|made|builds?|built|creates?|created|develops?|developed|wrote|behind)\b/g, "maker"], [/\bwho are (you|they)\b/g, "maker"], [/\b(release|launch) dates?\b/g, "roadmap"], [/\bwrite (me )?(some )?code\b/g, "coding"], [/\bwhat( i)?s new\b/g, "changelog"], [/\bcall (it|him|her)\b/g, "rename"], [/^how much( (is|for|does) (it|this|that|tactwell))?( cost)?$/g, "price"], [/\bwake ?words?\b/g, "wakeword"], [/\b(on|into) (my|the|our|the same) (wifi|network|lan)\b/g, "network"], [/\bopen ai\b/g, "openai"], [/\bopen claw\b/g, "openclaw"], [/\bopen source\b/g, "opensource"], [/\bsmart screen\b/g, "smartscreen"], [/\bweb ?(page|site)s?\b/g, "webpage"]];
  function words(text) { PAIRS.forEach(function (p) { text = text.replace(p[0], p[1]); }); return text.split(/[^a-z0-9]+/).filter(Boolean); }

  IDS.forEach(function (id) {
    var bag = DOCS[id] = {};
    (TOPICS[id][0] + "|" + TOPICS[id][5]).split("|").map(tidy).forEach(function (line) { words(line).forEach(function (w) { w = SAME[w] || w; if (!STOP[w]) bag[w] = (bag[w] || 0) + 1; }); });
    Object.keys(bag).forEach(function (w) { SEEN[w] = (SEEN[w] || 0) + 1; });
  });
  function same(w) { // one spelling for a word, and for its plural
    w = SAME[w] || w;
    if (SEEN[w] || w.length < 4) return w;
    var other = /s$/.test(w) ? w.slice(0, -1) : w + "s"; other = SAME[other] || other;
    return SEEN[other] ? other : w;
  }
  // words that are about software like this and little else: one is enough to go on
  var TELLS = {};
  each("roadmap antivirus reminder subscription apikey ollama llm telemetry smartscreen homeassistant opensource encrypted chatbot avatar jarvis malware repo github beta changelog openclaw prompt injection hallucinate", function (w) { TELLS[w] = 1; });
  // words a typo can be mended to: everything above, and what the sample jobs listen for
  var KNOWN = {}, know = function (w) { KNOWN[w] = 1; };
  Object.keys(SEEN).concat(Object.keys(SAME), Object.keys(STOP)).forEach(know);
  each("turn switch front door kitchen living room lock garage reply answer draft write today tomorrow tonight schedule agenda timer minutes minute hours shopping groceries grocery list milk night morning sleep slept bedroom sam dana thursday plumber stretch set add", know);
  // real words one slip away from one of ours: left as they are
  var REAL = {};
  each("cat house movie movies poem flight shoes wife life live love time team dog dogs food boil egg kids sink think place world word water care cars game games text nest tall ball call fall wall mile male man men hate late ride side line lines plane plant plate hack germany japan games cancel", function (w) { REAL[w] = 1; });

  function slips(a, b) { // edits between two words; a swap of neighbours counts as one
    var p, c = [], n, i, j;
    for (j = 0; j <= b.length; j++) c[j] = j;
    for (i = 1; i <= a.length; i++) {
      n = [i];
      for (j = 1; j <= b.length; j++) {
        n[j] = Math.min(c[j] + 1, n[j - 1] + 1, c[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
        if (p && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) n[j] = Math.min(n[j], p[j - 2] + 1);
      }
      p = c; c = n;
    }
    return c[b.length];
  }
  function mend(w) {
    if (KNOWN[w] || REAL[w] || w.length < 4 || /\d/.test(w)) return w;
    var best = w, least = w.length > 7 ? 3 : 2;
    for (var k in KNOWN) {
      if (k.length < 4 || k[0] !== w[0] || Math.abs(k.length - w.length) >= least) continue;
      if (w.length === 4 && k.length === 4 && w.split("").sort().join() !== k.split("").sort().join()) continue; // mars is not macs
      var d = slips(w, k); if (d < least) { least = d; best = k; }
    }
    return best;
  }

  // How well each topic covers the question, 0 to 1. A word no topic knows counts against all of them.
  function rank(list) {
    var total = 0, score = {}, uses = 0, odd = 0, tell = false;
    list.forEach(function (w) {
      if (STOP[w]) return;
      w = same(w); uses++; if (!SEEN[w]) odd++; if (TELLS[w]) tell = true;
      var weight = SEEN[w] ? Math.log(1 + IDS.length / SEEN[w]) : 4.2;
      total += weight;
      IDS.forEach(function (id) { if (DOCS[id][w]) score[id] = (score[id] || 0) + weight * (1 + .12 * Math.min(3, DOCS[id][w] - 1)); });
    });
    return { uses: uses, odd: odd, tell: tell, best: IDS.filter(function (id) { return score[id]; }).map(function (id) { return [id, score[id] / total]; }).sort(function (a, b) { return b[1] - a[1]; }) };
  }

  // Requests, once the polite words are off the front. A question about Tactwell ("does it", "how do") is never a request.
  var JOB = [
    ["s-remind", /^(set |add |create |make )?(a |an |my )?remind(er)?\b(?! work)|^(dont let me forget|wake me)\b/],
    ["s-timer", /^((set|start|run) )?(a |an |the )?(\S+ (min|minute|minutes|hour|hours|sec|second|seconds) )?timer\b/],
    ["s-garage", /^(open|close|shut|is)\b.*\bgarage\b/],
    ["s-unlock", /^unlock\b|^open (up )?(the |my )?lock\b|^open (up )?(the |my )?(front |back )?(door|gate)\b|^let \S+( \S+)? in\b/],
    ["s-lock", /^lock\b|^(close|shut) (the |my )?(front |back )?door\b/],
    ["s-lights", /^(turn|switch|shut|put|dim|kill|set|make)\b.*\b(lights?|lites?|lamps?)\b|^((the |my |all |kitchen |bedroom |living |room )*(lights?|lites?|lamps?)) (on|off|out)\b|^its (too |so )?dark/],
    ["s-list", /^(add|put)\b.*\b(list|groceries|shopping|basket)\b|^(my |the )?(shopping|grocery) list\b|^(we need|im out of|were out of|buy) (some |more )?(milk|bread|eggs|butter|coffee|groceries)\b|^whats on (my|the) (shopping |grocery )?list|^add (milk|bread|eggs|butter|coffee)\b/],
    ["s-notes", /\b(notes|prep|prepare|ready) for (my |the )?(\S+ )?(call|meeting)\b|^(write|take|make)( up)? (some |my |the )?(meeting )?notes\b|^who is dana\b/],
    ["s-mail", /^(reply|respond|answer)\b.*\b(to|sam|email|him|her|them|back|message)\b|^reply$|^(write|draft|send|compose)\b.*\b(reply|email|mail|message|sam)\b|^email \S+|^show me the reply|^look (through|in|at) my (inbox|mail|email)\b/],
    ["s-night", /^(good ?night|g ?night|nighty night|im (going|off|heading) to (bed|sleep)|bedtime|time for bed)\b/],
    ["s-sleep", /^how (did|was|well did) (i|my) sle(ep|pt)|\bsleep (score|last night)\b|^did i sleep|^how many steps/],
    ["s-day", /^(whats|what is|what do i have|do i have|anything(?! new)|show|read|check|how does|hows|how is|plan|give|run)\b.*\b(today|tomorrow|this week|my day|my calendar|my schedule|agenda|clashes)\b|^(check|read|show me) (my )?(email|mail|inbox|calendar)\b|^(my day|today|agenda|my calendar|my schedule)$|^(good )?morning$|^what should i do( today)?$/]
  ];
  function sum(t) { // "15% of 80", "12 * 4", "84 divided by 4", "tablespoons in a cup"
    if (/\btablespoons? (are |is )?(there )?in (a|one|1) cup\b/.test(t)) return "16 tablespoons in a US cup.";
    t = t.replace(/^(whats|what is|calculate|how much is|work out)\s+/, "").replace(/\s*percent\b/, "%").replace(/\bdivided by\b/, "/").replace(/\b(times|x|multiplied by)\b/, "*").replace(/\bplus\b/, "+").replace(/\bminus\b/, "-");
    var m = /^(\d+(?:\.\d+)?)\s*(% of|[+*\/-])\s*(\d+(?:\.\d+)?)$/.exec(t), a, b, r;
    if (!m) return "";
    a = +m[1]; b = +m[3];
    if (m[2] === "/" && !b) return "You can’t divide by zero.";
    r = m[2] === "% of" ? a * b / 100 : m[2] === "+" ? a + b : m[2] === "-" ? a - b : m[2] === "*" ? a * b : a / b;
    return m[1] + (m[2] === "% of" ? "% of " : " " + { "+": "+", "-": "−", "*": "×", "/": "÷" }[m[2]] + " ") + m[3] + " is " + +r.toFixed(4) + ".";
  }

  // text -> { id, sure, close: three nearest topics, text: the mended words }
  function match(text) {
    var clean = tidy(text), t = clean.split(" ").map(mend).join(" ");
    var ask = t.replace(/^((hey|hi|hello|ok|okay|please|just|tactwell|can you|could you|would you|will you|can u|i want you to|i need you to|i need to|go ahead and|now)\s+)+/, "");
    if (/\b(suicid\w*|(kill|hurt|harm|cut)(ing)? my ?self|end my life|want to die|self harm)\b/.test(clean)) return { id: "crisis", sure: true, close: [], text: t };
    if (sum(clean)) return { id: "s-sum", sure: true, close: [], text: clean };
    for (var i = 0; i < JOB.length; i++) if (JOB[i][1].test(ask)) return { id: JOB[i][0], sure: true, close: [], text: ask };
    if (/^(hi|hello|hey|yo|howdy|hiya|sup|good (afternoon|evening)|hows it going|how are you|whats up|thanks|thank you|thx|cheers|bye|goodbye|cool|nice|great|ok|okay|test)( (there|tactwell|you|so much|a lot))*$/.test(clean)) return { id: "hello", sure: true, close: [], text: t };
    for (i = 0; i < IDS.length; i++) if (tidy(TOPICS[IDS[i]][0]) === clean) return { id: IDS[i], sure: true, close: [], text: t };
    var r = rank(words(t)), top = r.best[0], close = r.best.slice(0, 3).map(function (x) { return x[0]; });
    ["what", "next", "cost"].forEach(function (id) { if (close.length < 3 && close.indexOf(id) < 0) close.push(id); });
    if (!r.uses) return { id: "what", sure: t.indexOf(" ") > 0, close: close, text: t };
    return { id: top ? top[0] : "", sure: !!top && top[1] >= (r.tell ? .48 : r.odd ? .68 : .6), score: top ? top[1] : 0, close: close, text: t };
  }

  root.chat = { topics: TOPICS, jobs: JOBS, match: match, sum: sum };
})(window);
