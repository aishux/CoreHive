// CoreHive live voice agent — Gemini Live API in the browser.
// Real-time: mic audio streams up, spoken answers stream back, optional
// webcam frames for "point at a thing and ask". The agent is grounded in
// the CoreHive engine through two tools it can call mid-conversation:
//   search_supplies(query)  -> /api/agent/search  (Slack RTS + the store)
//   dm_me_link(permalink)   -> /api/agent/dm      (DMs the logged-in user)

import { GoogleGenAI, Modality } from "https://esm.run/@google/genai";

const CFG = window.COREHIVE || {};
const $ = (id) => document.getElementById(id);
const fab = $("va-fab"), panel = $("va-panel"), statusEl = $("va-status"),
      logEl = $("va-log"), micBtn = $("va-mic"), camBtn = $("va-cam"),
      video = $("va-video"), textForm = $("va-text"), textInput = $("va-input");

let session = null, micCtx = null, micStream = null, micNode = null;
let playCtx = null, playTime = 0, playingSources = [];
let camStream = null, camTimer = null;
let userLine = null, agentLine = null;
let recognizer = null;

// Show the user's spoken words in English using the browser's own speech
// recognition (locked to en-US), independent of Gemini. This keeps the
// transcript strictly English even for accented speech.
function startAsr() {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return;  // unsupported browser: no user bubble, better than wrong script
  try {
    recognizer = new SR();
    recognizer.lang = "en-US";
    recognizer.continuous = true;
    recognizer.interimResults = true;
    recognizer.onresult = (e) => {
      let interim = "", finalTxt = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const t = e.results[i][0].transcript;
        if (e.results[i].isFinal) finalTxt += t; else interim += t;
      }
      const text = (finalTxt || interim).trim();
      if (!text) return;
      if (!userLine) userLine = addMsg("user", "");
      userLine.textContent = text;
      logEl.scrollTop = logEl.scrollHeight;
      if (finalTxt) userLine = null;  // next utterance starts a fresh bubble
    };
    recognizer.onerror = () => {};
    recognizer.onend = () => {
      if (micStream && recognizer) { try { recognizer.start(); } catch (e) {} }
    };
    recognizer.start();
  } catch (e) { recognizer = null; }
}

function stopAsr() {
  const r = recognizer; recognizer = null;
  if (r) { try { r.stop(); } catch (e) {} }
}

// Not every API key has access to every Live model — try these in order.
const MODEL_CHAIN = [
  CFG.voiceModel,
  "gemini-2.5-flash-native-audio-preview-09-2025",
  "gemini-live-2.5-flash-preview",
  "gemini-2.0-flash-live-001",
].filter((m, i, a) => m && a.indexOf(m) === i);
let modelIdx = 0, sessionOpenedAt = 0;

fab.onclick = () => panel.classList.toggle("hidden");
$("va-close").onclick = () => panel.classList.add("hidden");

function setStatus(text, listening = false) {
  statusEl.textContent = text;
  statusEl.classList.toggle("listening", listening);
}

function addMsg(cls, text) {
  const div = document.createElement("div");
  div.className = `va-msg ${cls}`;
  if (cls === "agent") div.innerHTML = linkify(text); else div.textContent = text;
  logEl.appendChild(div);
  logEl.scrollTop = logEl.scrollHeight;
  return div;
}

function linkify(s) {
  // normalize Slack mrkdwn: <url|label> -> label, <url> -> url, *bold*
  let t = s.replace(/<(https:\/\/[^|>]+)\|([^>]+)>/g, "$2 ⟶ $1")
           .replace(/<(https:\/\/[^>]+)>/g, "$1");
  t = t.replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  t = t.replace(/\*([^*\n]+)\*/g, "<strong>$1</strong>");
  return t.replace(/(https:\/\/[^\s)]+)/g,
    '<a href="$1" target="_blank">open in Slack</a>');
}

// ---------------------------------------------------------------- tools

const TOOLS = [{
  functionDeclarations: [
    {
      name: "search_supplies",
      description: "Search EVERYTHING the community has said in Slack — " +
        "offers of help, requests, supplies, funders. Always call this " +
        "before answering any question about availability or history.",
      parameters: {
        type: "OBJECT",
        properties: { query: { type: "STRING",
          description: "plain keywords, e.g. 'insulin offer Springfield'" } },
        required: ["query"],
      },
    },
    {
      name: "dm_me_link",
      description: "Send the logged-in user a Slack DM containing the exact " +
        "message link (permalink) you found, so they have it on their phone.",
      parameters: {
        type: "OBJECT",
        properties: {
          permalink: { type: "STRING", description: "the Slack permalink" },
          note: { type: "STRING", description: "one short sentence of context" },
        },
        required: ["permalink"],
      },
    },
    {
      name: "post_help_request",
      description: "Post a message to the team's Slack help channels on the " +
        "user's behalf: a NEED goes to #help-needed, an OFFER to " +
        "#help-available. The CoreHive agent then automatically searches for " +
        "matches. Only call this AFTER telling the user the exact wording " +
        "and getting their yes.",
      parameters: {
        type: "OBJECT",
        properties: {
          kind: { type: "STRING", enum: ["need", "offer"],
                  description: "'need' if they are asking for something, " +
                               "'offer' if they are giving something" },
          text: { type: "STRING",
                  description: "the message to post, in clear simple English, " +
                               "including what, how many/much, and where" },
        },
        required: ["kind", "text"],
      },
    },
  ],
}];

async function runTool(call) {
  try {
    if (call.name === "search_supplies") {
      addMsg("tool", `🔎 searching Slack: ${call.args.query}`);
      const r = await fetch("/api/agent/search", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: call.args.query }) });
      return await r.json();
    }
    if (call.name === "dm_me_link") {
      addMsg("tool", "✉️ sending you the link in a Slack DM…");
      const r = await fetch("/api/agent/dm", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(call.args) });
      return await r.json();
    }
    if (call.name === "post_help_request") {
      addMsg("tool", `📣 posting to Slack (${call.args.kind}): ${call.args.text}`);
      const r = await fetch("/api/agent/post", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(call.args) });
      return await r.json();
    }
    return { error: `unknown tool ${call.name}` };
  } catch (e) {
    return { error: String(e) };
  }
}

// ---------------------------------------------------------------- live session

const SYSTEM = `You are CoreHive's live voice assistant for ${CFG.orgName},
a community mutual-aid group. You help volunteers find out what help and
supplies the community has, instantly.

Rules:
- ALWAYS speak and write in ENGLISH, no matter what language the user speaks
  or what you hear in the background. Never switch languages, even if asked
  in Hindi or any other language — reply in simple English.
- For ANY question about availability, needs, offers or funders, call
  search_supplies first, then answer from its results only.
- If the user wants something posted to the team (a request or an offer),
  say the exact wording you plan to post, get their yes, then call
  post_help_request. Tell them which channel it went to.
- You only know what's in this team's Slack workspace. For ANY question about
  the team, its channels, activity, needs, offers or funders, call
  search_supplies with good keywords. For questions about the outside world
  (news, medical advice, weather), say plainly that you only know the team's
  Slack and can't look that up.
- Speak like a helpful neighbor: short sentences, plain English, no jargon.
- When you find a relevant Slack message, say who posted it and what it says,
  then ask if they want the exact message link sent to them by DM — if yes,
  call dm_me_link with the permalink.
- If the camera is on and the user shows you an object (like a medicine box),
  identify it out loud, then search for it with search_supplies.
- If you find nothing, say so honestly and suggest posting in #help-needed.
- Keep every spoken reply under 3 sentences unless reading out details.`;

async function connect() {
  if (session) return true;
  if (!CFG.geminiKey) {
    setStatus("No GEMINI_API_KEY set — voice disabled. Text chat still works.");
    return false;
  }
  const model = MODEL_CHAIN[modelIdx];
  setStatus(`Connecting (${model})…`);
  const ai = new GoogleGenAI({ apiKey: CFG.geminiKey });
  try {
    session = await ai.live.connect({
      model,
      config: {
        responseModalities: [Modality.AUDIO],
        systemInstruction: SYSTEM,
        tools: TOOLS,
        speechConfig: { languageCode: "en-US" },  // pin the spoken reply to English
        // NOTE: we do NOT enable Gemini inputAudioTranscription — with accented
        // English it transliterates into other scripts (e.g. Hindi). We show
        // the user's words via the browser's own English speech recognition
        // instead. Gemini still understands the audio and replies in English.
        outputAudioTranscription: {},
      },
      callbacks: {
        onopen: () => setStatus("Connected — talk to me!", true),
        onmessage: onMessage,
        onerror: (e) => { setStatus("Connection error: " + (e.message || e)); },
        onclose: (e) => {
          // A close within seconds of connecting usually means this model
          // isn't available for this API key — try the next one.
          const early = Date.now() - sessionOpenedAt < 5000;
          const hadMic = !!micStream, hadCam = !!camStream;
          cleanupLive();
          if (early && modelIdx < MODEL_CHAIN.length - 1) {
            modelIdx++;
            setStatus(`Model unavailable — trying ${MODEL_CHAIN[modelIdx]}…`);
            if (hadMic) startMic(); else if (hadCam) startCam();
          } else {
            setStatus("Disconnected." +
              (e && e.reason ? " Reason: " + String(e.reason).slice(0, 140) : ""));
          }
        },
      },
    });
    sessionOpenedAt = Date.now();
    return true;
  } catch (e) {
    setStatus("Couldn't connect: " + (e.message || e));
    session = null;
    return false;
  }
}

async function onMessage(msg) {
  const sc = msg.serverContent;
  if (msg.toolCall?.functionCalls?.length) {
    const responses = [];
    for (const call of msg.toolCall.functionCalls) {
      const result = await runTool(call);
      responses.push({ id: call.id, name: call.name, response: { result } });
    }
    session.sendToolResponse({ functionResponses: responses });
    return;
  }
  if (sc?.interrupted) { stopPlayback(); return; }
  if (sc?.outputTranscription?.text) {
    if (!agentLine) agentLine = addMsg("agent", "");
    agentLine.dataset.raw = (agentLine.dataset.raw || "") + sc.outputTranscription.text;
    agentLine.innerHTML = linkify(agentLine.dataset.raw);
    logEl.scrollTop = logEl.scrollHeight;
  }
  for (const part of sc?.modelTurn?.parts || []) {
    if (part.inlineData?.data) playChunk(part.inlineData.data);
  }
  if (sc?.turnComplete) { userLine = null; agentLine = null; }
}

function cleanupLive() {
  stopMic(); stopCam(); stopPlayback();
  session = null;
  micBtn.textContent = "🎙️ Start talking";
  micBtn.classList.remove("live");
}

// ---------------------------------------------------------------- audio out (24 kHz)

function playChunk(b64) {
  if (!playCtx) playCtx = new AudioContext({ sampleRate: 24000 });
  const bytes = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
  const pcm = new Int16Array(bytes.buffer);
  const floats = new Float32Array(pcm.length);
  for (let i = 0; i < pcm.length; i++) floats[i] = pcm[i] / 32768;
  const buf = playCtx.createBuffer(1, floats.length, 24000);
  buf.getChannelData(0).set(floats);
  const src = playCtx.createBufferSource();
  src.buffer = buf; src.connect(playCtx.destination);
  playTime = Math.max(playTime, playCtx.currentTime);
  src.start(playTime);
  playTime += buf.duration;
  playingSources.push(src);
  src.onended = () => { playingSources = playingSources.filter(s => s !== src); };
}

function stopPlayback() {
  for (const s of playingSources) { try { s.stop(); } catch {} }
  playingSources = []; playTime = 0;
}

// ---------------------------------------------------------------- mic in (16 kHz)

async function startMic() {
  if (!(await connect())) return;
  try {
    micStream = await navigator.mediaDevices.getUserMedia({ audio: {
      channelCount: 1, echoCancellation: true, noiseSuppression: true } });
  } catch {
    setStatus("Microphone blocked — allow mic access in the browser.");
    return;
  }
  micCtx = new AudioContext({ sampleRate: 16000 });
  const source = micCtx.createMediaStreamSource(micStream);
  micNode = micCtx.createScriptProcessor(4096, 1, 1);
  micNode.onaudioprocess = (e) => {
    if (!session) return;
    const f32 = e.inputBuffer.getChannelData(0);
    const i16 = new Int16Array(f32.length);
    for (let i = 0; i < f32.length; i++)
      i16[i] = Math.max(-32768, Math.min(32767, f32[i] * 32768));
    const b64 = btoa(String.fromCharCode(...new Uint8Array(i16.buffer)));
    session.sendRealtimeInput({ audio: { data: b64, mimeType: "audio/pcm;rate=16000" } });
  };
  source.connect(micNode);
  micNode.connect(micCtx.destination);
  startAsr();  // English transcript of the user's speech
  micBtn.textContent = "⏹ Stop";
  micBtn.classList.add("live");
  setStatus("Listening — ask me anything.", true);
}

function stopMic() {
  stopAsr();
  micNode?.disconnect(); micCtx?.close(); micStream?.getTracks().forEach(t => t.stop());
  micNode = micCtx = micStream = null;
  micBtn.textContent = "🎙️ Start talking";
  micBtn.classList.remove("live");
  if (session) setStatus("Paused — press Start to talk again.");
}

micBtn.onclick = () => (micStream ? stopMic() : startMic());

// ---------------------------------------------------------------- camera (1 fps)

async function startCam() {
  if (!(await connect())) return;  // camera frames need a live session
  try {
    camStream = await navigator.mediaDevices.getUserMedia({ video: {
      width: 640, facingMode: "environment" } });
  } catch {
    setStatus("Camera blocked — allow camera access in the browser.");
    return;
  }
  video.srcObject = camStream;
  video.classList.remove("hidden");
  const canvas = document.createElement("canvas");
  camTimer = setInterval(() => {
    if (!session || video.videoWidth === 0) return;
    canvas.width = 640;
    canvas.height = Math.round(640 * video.videoHeight / video.videoWidth);
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    const b64 = canvas.toDataURL("image/jpeg", 0.7).split(",")[1];
    session.sendRealtimeInput({ media: { data: b64, mimeType: "image/jpeg" } });
  }, 1000);
  camBtn.textContent = "⏹ Camera off";
  setStatus("Camera on — show me something and ask about it.", true);
}

function stopCam() {
  clearInterval(camTimer); camTimer = null;
  camStream?.getTracks().forEach(t => t.stop()); camStream = null;
  video.classList.add("hidden"); video.srcObject = null;
  camBtn.textContent = "📷 Camera";
}

camBtn.onclick = () => (camStream ? stopCam() : startCam());

// ---------------------------------------------------------------- text fallback

textForm.onsubmit = async (e) => {
  e.preventDefault();
  const q = textInput.value.trim();
  if (!q) return;
  textInput.value = "";
  addMsg("user", q);
  if (session) {
    session.sendClientContent({
      turns: [{ role: "user", parts: [{ text: q }] }], turnComplete: true });
    return;
  }
  // no live session: server-side cited Q&A (always works)
  setStatus("Thinking…");
  try {
    const r = await fetch("/api/agent/ask", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: q }) });
    const out = await r.json();
    addMsg("agent", out.answer || out.error || "No answer.");
  } catch (err) {
    addMsg("agent", "Something went wrong: " + err);
  }
  setStatus(CFG.geminiKey ? "Ready." : "Voice disabled (no GEMINI_API_KEY) — text chat works.");
};

setStatus(CFG.geminiKey
  ? "Ready — press Start talking."
  : "Voice disabled: add GEMINI_API_KEY to .env (free at aistudio.google.com). Text chat works.");
