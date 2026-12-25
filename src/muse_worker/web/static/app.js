import { $, call, control, el, fileUrl, MODELS, notice, readText, usd } from "./lib.js";
import { channelOptions, loadChannels, PANELS } from "./channels.js";

// Mỗi loại việc là một mục trong TYPES. Thêm loại mới: thêm một mục ở đây.
const PROMPT = { name: "prompt", label: "Mô tả", kind: "text", required: true };
const TYPES = {
  van_ban: { label: "Chat", hint: "Nói chuyện với Muse, nhớ cả cuộc đang mở." },
  video: {
    label: "Video", hint: "Tạo video từ mô tả, có thể kèm ảnh mẫu.", action: "Tạo video",
    fields: [
      PROMPT,
      { name: "duration", label: "Số giây (4–30)", kind: "number", value: 4, min: 4, max: 30 },
      { name: "ratio", label: "Khung hình", kind: "choice", options: ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"] },
      { name: "images", label: "Ảnh mẫu (không bắt buộc)", kind: "files", accept: "image/png,image/jpeg,image/webp", multiple: true },
    ],
    body: ({ images, ...rest }) => ({ ...rest, ...(images.length && { reference_images: images.map(imageUrl) }) }),
  },
  anh: {
    label: "Ảnh", hint: "Tạo ảnh từ mô tả. Chọn ảnh có sẵn thì Muse sửa ảnh đó.", action: "Tạo ảnh",
    fields: [
      PROMPT,
      { name: "n", label: "Số ảnh (1–10)", kind: "number", value: 1, min: 1, max: 10 },
      { name: "size", label: "Kích thước", kind: "choice", options: ["1280x720", "720x1280", "1024x1024"] },
      { name: "images", label: "Ảnh cần sửa (không bắt buộc)", kind: "files", accept: "image/png,image/jpeg,image/webp", multiple: true },
    ],
    body: ({ images, ...rest }) => ({ ...rest, ...(images.length && { images: images.map(imageUrl) }) }),
  },
  nghe: {
    label: "Nghe", hint: "Chuyển file tiếng thành chữ, tối đa 10 phút một file.", action: "Chuyển thành chữ",
    fields: [
      { name: "audio", label: "File tiếng (WAV hoặc OGG)", kind: "files", accept: ".wav,.ogg,.opus", required: true },
      { name: "language", label: "Ngôn ngữ", kind: "choice", options: [["vi", "Tiếng Việt"], ["en", "Tiếng Anh"], ["", "Tự nhận"]] },
    ],
    body: ({ audio, language }) => ({ audio: audio[0], ...(language && { languageBias: [language] }) }),
  },
  tach: {
    label: "Tách vật thể", hint: "Tìm và tách một vật thể khỏi ảnh. Kết quả là mặt nạ thô, chưa phải ảnh.", action: "Tách",
    fields: [
      { name: "text", label: "Vật thể (tiếng Anh, ví dụ: hand)", kind: "line", required: true },
      { name: "image", label: "Ảnh", kind: "files", accept: "image/png,image/jpeg,image/webp", required: true },
    ],
    body: ({ text, image }) => ({
      input: [{ type: "message", role: "user", content: [{ type: "input_text", text }, { type: "input_image", ...imageUrl(image[0]) }] }],
    }),
  },
  dang: {
    label: "Đăng Facebook", hint: "Đăng chữ, ảnh hoặc video lên một kênh. Không tốn tiền Muse.", action: "Đăng",
    fields: [
      { name: "channel", label: "Kênh", kind: "choice", options: channelOptions, required: true },
      { name: "message", label: "Nội dung", kind: "text" },
      { name: "file", label: "Ảnh hoặc video (không bắt buộc)", kind: "files", accept: ".png,.jpg,.jpeg,.mp4,.mov" },
      { name: "public", label: "Ai xem được", kind: "choice", options: [["", "Chưa công khai (xem lại trước)"], ["1", "Công khai ngay"]] },
    ],
    body: ({ channel, message, file, public: open }) => ({
      channel: Number(channel), message, public: open === "1",
      ...(file.length ? { file: file[0] } : picked && { from_job: [picked.job, picked.number] }),
    }),
    confirm: ({ body }) => !body.public || confirm("Đăng công khai ngay, mọi người đều thấy. Đăng?"),
  },
};
const WAITING = ["queued", "sending", "running", "reconciling"];
const RETRY = ["failed", "cancelled", "uncertain"];
const CHAT_KEY = "muse-worker-chat";

const imageUrl = (path) => ({ image_url: path });
let current = "van_ban";
let state = null;
let picked = null; // file kết quả đang chọn để đăng: { job, number, name }

// ---- khung chung

function show(type) {
  current = type;
  const isChat = type === "van_ban";
  const panel = PANELS[type];
  if (type !== "dang") picked = null;
  $("title").textContent = VIEWS[type].label;
  $("hint").textContent = VIEWS[type].hint;
  $("panel").hidden = !panel;
  $("chat").hidden = $("new-chat").hidden = !isChat;
  $("work").hidden = isChat || Boolean(panel);
  if (panel) panel.open($("panel"));
  else if (!isChat) { buildForm(); $("jobs").replaceChildren(); cards.clear(); }
  render();
}

const VIEWS = { ...TYPES, ...PANELS };
const tabs = {};
for (const [type, { label }] of Object.entries(VIEWS)) {
  const dot = el("span", { className: "dot" });
  const count = el("span", { className: "count", hidden: true });
  if (type === "kenh") dot.hidden = true; // chỉ là cấu hình, không có worker
  const button = el("button", { type: "button", onclick: () => show(type) }, el("span", {}, label, " ", count), dot);
  tabs[type] = { button, dot, count };
  $("nav").append(button);
}

function render() {
  for (const [type, { button, dot }] of Object.entries(tabs)) {
    if (type === current) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
    const on = Boolean(state?.workers[type]);
    dot.className = on ? "dot on" : "dot";
    dot.title = on ? "worker đang bật" : "worker đang tắt";
  }
  if (!state) return;
  tabs.tra_loi.count.hidden = !state.waiting;
  tabs.tra_loi.count.textContent = state.waiting;
  $("spent").textContent = usd(state.spent);
  $("meter").value = Math.min(1, state.spent / (state.limit || 1));
  $("limit").textContent = `Trần mỗi ngày ${usd(state.limit)}`;
  const on = state.workers[current];
  $("power").hidden = !state.can_manage || current === "kenh";
  $("power").textContent = on ? "Tắt worker" : "Bật worker";
  notice(!state.has_key ? "Chưa có khóa. Điền MODEL_API_KEY vào file .env rồi khởi động lại."
    : !on && current !== "kenh" ? `Worker này đang tắt nên việc gửi vào sẽ nằm chờ.${state.can_manage ? "" : " Bật bằng: docker compose up -d"}` : "");
  if (current in TYPES && current !== "van_ban") renderJobs();
}

async function refresh() {
  try {
    state = await call("/api/state");
    render();
    await PANELS[current]?.refresh?.();
    await updateChat();
  } catch (error) {
    notice(error.message);
  }
}

$("power").onclick = async () => {
  $("power").disabled = true;
  try {
    state = await call("/api/workers", { on: !state.workers[current], types: [current] });
    render();
  } catch (error) {
    notice(error.message);
  }
  $("power").disabled = false;
};

// ---- biểu mẫu tạo việc

function buildForm() {
  const { fields, action, body, confirm: agree } = TYPES[current];
  const type = current;
  const inputs = {};
  const uploads = new Map();
  const error = el("div", { className: "error-text" });
  error.setAttribute("role", "alert");
  const price = el("small");
  const submit = el("button", { className: "primary", textContent: action });

  const controls = fields.map((field) => {
    const { input, label } = control(field);
    inputs[field.name] = input;
    return label;
  });

  async function upload(file) {
    if (!uploads.has(file)) {
      const sending = call(`/api/uploads?name=${encodeURIComponent(file.name)}`, file).then((result) => result.path);
      sending.catch(() => uploads.delete(file));
      uploads.set(file, sending);
    }
    return uploads.get(file);
  }

  async function request() {
    const values = {};
    for (const { name, kind } of fields) {
      const input = inputs[name];
      values[name] = kind === "files" ? await Promise.all([...input.files].map(upload))
        : kind === "number" ? input.valueAsNumber : input.value.trim();
    }
    return { type, body: body(values) };
  }

  let turn = 0;
  let timer;
  function preview() {
    clearTimeout(timer);
    const mine = ++turn;
    price.textContent = error.textContent = "";
    timer = setTimeout(async () => {
      if (!$("form").checkValidity()) return;
      try {
        const { estimate } = await call("/api/estimate", await request());
        if (mine === turn) price.textContent = `Tối đa ${usd(estimate)}`;
      } catch (problem) {
        if (mine === turn) error.textContent = problem.message;
      }
    }, 400);
  }

  if (type === "dang" && picked) controls.push(el("p", {}, `File đăng: ${picked.name} của việc #${picked.job} `,
    el("button", { type: "button", textContent: "Bỏ", onclick: () => { picked = null; buildForm(); } })));
  if (type === "dang" && !channelOptions.length) error.textContent = "Chưa có kênh nào đang bật. Thêm ở mục Kênh.";
  $("form").replaceChildren(...controls, error, el("div", { className: "row" }, price, submit));
  $("form").oninput = preview;
  $("form").onsubmit = async (event) => {
    event.preventDefault();
    submit.disabled = true;
    error.textContent = "";
    try {
      const job = await request();
      if (!agree || agree(job)) {
        await call("/api/jobs", job);
        await refresh();
      }
    } catch (problem) {
      error.textContent = problem.message;
    }
    submit.disabled = false;
  };
}

// ---- danh sách việc

const cards = new Map(); // chỉ vẽ lại việc có thay đổi, để video đang xem không bị ngắt

function renderJobs() {
  const jobs = state.jobs.filter((job) => job.type === current);
  const nodes = jobs.map((job) => {
    const version = JSON.stringify(job);
    if (cards.get(job.id)?.version !== version) cards.set(job.id, { version, node: jobCard(job) });
    return cards.get(job.id).node;
  });
  if (!nodes.length) nodes.push(el("p", { className: "empty", textContent: "Chưa có việc nào. Kết quả sẽ hiện ở đây." }));
  const old = [...$("jobs").children];
  if (old.length !== nodes.length || old.some((node, index) => node !== nodes[index])) $("jobs").replaceChildren(...nodes);
}

function jobCard(job) {
  const links = el("div", { className: "links" });
  const previews = job.files.map((name, number) => {
    const url = fileUrl(job, number);
    if (/\.(png|jpe?g|mp4)$/.test(name)) links.append(el("a", {
      href: "#", textContent: "Đăng Facebook",
      onclick: (event) => { event.preventDefault(); picked = { job: job.id, number, name }; show("dang"); },
    }));
    links.append(el("a", { href: url, download: `${job.id}_${name}`, textContent: `Tải ${name}` }));
    if (/\.(png|jpe?g|webp)$/.test(name)) return el("img", { src: url, alt: job.title, loading: "lazy" });
    if (name.endsWith(".mp4")) return el("video", { src: url, controls: true, preload: "metadata" });
    if (name === "bai_dang.json") {
      const link = el("a", { target: "_blank", rel: "noopener noreferrer", textContent: "Xem trên Facebook" });
      call(url).then((post) => { link.href = post.link; }, () => link.remove());
      return link;
    }
    if (name === "loi.txt") {
      const text = el("pre");
      readText(job).then((content) => { text.textContent = content; }, (error) => { text.textContent = error.message; });
      return text;
    }
    return null;
  });
  const act = (label, path, body = {}, question = "") => el("button", {
    type: "button", textContent: label,
    onclick: async () => {
      if (question && !confirm(question)) return;
      try { await call(`/api/jobs/${job.id}/${path}`, body); await refresh(); } catch (error) { notice(error.message); }
    },
  });
  const unsure = job.status === "uncertain";
  return el("article", { className: "job" },
    el("div", { className: "row" },
      el("span", { className: `status ${job.status}`, textContent: job.label }),
      el("small", { textContent: `#${job.id} · ${usd(job.price)}` })),
    ...previews,
    job.title && el("p", { textContent: job.title }),
    job.error && el("small", { className: "error-text", textContent: job.error }),
    job.files.length > 0 && links,
    job.status === "queued" && act("Hủy", "cancel"),
    RETRY.includes(job.status) && act("Gửi lại", "retry", { sure: unsure },
      !unsure ? ""
        : job.type === "dang" ? "Bài có thể đã lên trang. Hãy mở trang xem trước, gửi lại có thể thành hai bài. Vẫn gửi?"
          : "Meta có thể đã nhận và tính tiền việc này. Gửi lại có thể mất tiền lần hai. Vẫn gửi?"));
}

// ---- chat: mỗi tin là một việc van_ban, kèm cả đoạn trước để Muse nhớ

function loadChat() {
  try { return JSON.parse(localStorage.getItem(CHAT_KEY)) ?? { messages: [], job: null }; } catch { return { messages: [], job: null }; }
}
let chat = loadChat();

function saveChat() {
  try { localStorage.setItem(CHAT_KEY, JSON.stringify(chat)); } catch { /* trình duyệt chặn lưu: vẫn chat được, chỉ mất khi tải lại trang */ }
  renderChat();
}

function renderChat(waiting = "") {
  const nodes = chat.messages.map(({ role, content }) => el("div", { className: `message ${role}`, textContent: content }));
  if (chat.job) nodes.push(el("div", { className: "message assistant wait", textContent: waiting || "Đang chờ Muse…" }));
  if (chat.error) nodes.push(el("div", { className: "message assistant error", textContent: chat.error }));
  if (!nodes.length) nodes.push(el("p", { className: "empty", textContent: "Gõ tin nhắn bên dưới để bắt đầu." }));
  $("messages").replaceChildren(...nodes);
  $("messages").scrollTop = $("messages").scrollHeight;
  $("chat-send").disabled = Boolean(chat.job);
}

let checking = false;
async function updateChat() {
  if (!chat.job || checking) return;
  checking = true;
  const id = chat.job;
  try {
    const job = await call(`/api/jobs/${id}`);
    if (WAITING.includes(job.status)) {
      const text = job.error ? `Đang chờ: ${job.error}` : "Đang chờ Muse…";
      if (chat.job === id && !$("messages").textContent.endsWith(text)) renderChat(text);
      return;
    }
    const reply = job.status === "done" ? await readText(job) : "";
    if (chat.job !== id) return; // đã mở cuộc mới trong lúc chờ
    chat.job = null;
    if (reply) chat.messages.push({ role: "assistant", content: reply });
    else restoreDraft(job.status === "done" ? "Muse không trả lời gì." : `Chưa nhận được trả lời (${job.label}). ${job.error ?? ""}`);
    saveChat();
  } finally {
    checking = false;
  }
}

// Tin bị lỗi quay lại ô nhập, để cuộc nói chuyện không có hai tin người dùng liền nhau.
function restoreDraft(error) {
  chat.error = error;
  const last = chat.messages.pop();
  if (!$("chat-input").value) $("chat-input").value = last.content;
}

const chatBody = (text) => ({
  type: "van_ban",
  body: { model: $("chat-model").value, input: [...chat.messages, { role: "user", content: text }] },
});

let priceTimer;
let priceTurn = 0;
function previewChat() {
  clearTimeout(priceTimer);
  const mine = ++priceTurn;
  $("chat-price").textContent = "";
  const text = $("chat-input").value.trim();
  if (!text) return;
  priceTimer = setTimeout(async () => {
    try {
      const { estimate } = await call("/api/estimate", chatBody(text));
      if (mine === priceTurn) $("chat-price").textContent = `Tối đa ${usd(estimate)}`;
    } catch { /* lỗi sẽ hiện khi gửi */ }
  }, 400);
}

$("chat-form").oninput = previewChat;
$("chat-form").onsubmit = async (event) => {
  event.preventDefault();
  const text = $("chat-input").value.trim();
  if (!text || chat.job || $("chat-send").disabled) return;
  $("chat-send").disabled = true;
  try {
    const job = await call("/api/jobs", chatBody(text));
    chat.messages.push({ role: "user", content: text });
    chat.job = job.id;
    chat.error = "";
    $("chat-input").value = "";
    previewChat();
  } catch (error) {
    chat.error = error.message;
  }
  saveChat();
};
$("chat-input").onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { // isComposing: đang gõ dấu tiếng Việt
    event.preventDefault();
    $("chat-form").requestSubmit();
  }
};
$("new-chat").onclick = () => {
  if (chat.messages.length && !confirm("Xóa cuộc đang mở và bắt đầu cuộc mới?")) return;
  chat = { messages: [], job: null };
  saveChat();
  $("chat-input").focus();
};

$("chat-model").append(...MODELS.map(([value, textContent]) => el("option", { value, textContent })));
await loadChannels().catch((error) => notice(error.message));
show(current);
renderChat();
(async function loop() {
  if (!document.hidden) await refresh();
  setTimeout(loop, 1500);
})();
