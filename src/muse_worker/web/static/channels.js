// Hai mục Trả lời và Kênh.
import { call, control, el, MODELS, notice } from "./lib.js";

let channels = [];
export const channelOptions = []; // [mã, tên] của các kênh đang bật, dùng trong biểu mẫu đăng bài

function setChannels(result) {
  channels = result.channels;
  channelOptions.splice(0, Infinity, ...channels.filter((channel) => channel.enabled).map(({ id, name }) => [String(id), name]));
}
export const loadChannels = async () => setChannels(await call("/api/channels"));

const MODES = [
  ["off", "Tắt"],
  ["approve", "Muse soạn, tôi duyệt rồi mới gửi"],
  ["auto", "Tự gửi, không cần duyệt"],
];

// ---- Kênh

function openChannels(panel) {
  panel.replaceChildren(
    ...channels.map((channel) => el("article", { className: "card" },
      el("div", { className: "row" },
        el("b", { textContent: channel.name }),
        el("small", { textContent: `${channel.enabled ? "đang bật" : "đang tắt"} · ID ${channel.page_id}` })),
      el("small", { textContent: `Tin nhắn: ${modeName(channel.messages)}. Bình luận: ${modeName(channel.comments)}.` }),
      el("div", { className: "actions" },
        el("button", { type: "button", textContent: "Sửa", onclick: () => editChannel(panel, channel) }),
        el("button", { type: "button", textContent: "Xóa", onclick: () => removeChannel(panel, channel) })))),
    channels.length ? "" : el("p", { className: "empty", textContent: "Chưa có kênh nào." }),
    el("button", { type: "button", className: "primary", textContent: "Thêm kênh", onclick: () => editChannel(panel) }));
}
const modeName = (mode) => MODES.find(([value]) => value === mode)[1].toLowerCase();

async function removeChannel(panel, channel) {
  if (!confirm(`Xóa kênh "${channel.name}" và lịch sử trả lời khỏi máy này? Trang Facebook không bị ảnh hưởng.`)) return;
  try {
    setChannels(await call(`/api/channels/${channel.id}/delete`, {}));
    openChannels(panel);
  } catch (error) {
    notice(error.message);
  }
}

function editChannel(panel, channel) {
  const now = channel ?? {
    enabled: true, messages: "off", comments: "off", model: "muse-spark-1.3", daily_replies: 50,
    disclosure: "Đây là câu trả lời tự động.",
  };
  const fields = {
    enabled: { label: "Bật kênh này", kind: "check" },
    page_id: { label: "ID trang (dãy số)", kind: "line", required: true },
    token: {
      label: "Mã truy cập trang", kind: "secret", required: !channel,
      placeholder: channel ? "Để trống là giữ mã cũ" : "", hint: "Chỉ lưu trên máy này và không hiện lại.",
    },
    name: { label: "Tên kênh", kind: "line", hint: "Bỏ trống thì lấy tên trang." },
    messages: { label: "Trả lời tin nhắn", kind: "choice", options: MODES },
    comments: { label: "Trả lời bình luận", kind: "choice", options: MODES },
    guide: {
      label: "Thông tin và cách nói", kind: "text", rows: 8,
      hint: "Giờ mở cửa, giá, địa chỉ, cách xưng hô. Muse chỉ trả lời theo những gì ghi ở đây.",
    },
    disclosure: { label: "Câu báo trả lời tự động", kind: "line", hint: "Thêm vào đầu khi tự gửi, theo quy định của Meta." },
    model: { label: "Model", kind: "choice", options: MODELS },
    daily_replies: { label: "Tối đa mỗi ngày", kind: "number", min: 1, max: 1000 },
  };
  const parts = Object.fromEntries(Object.entries(fields).map(([name, field]) => [name, control({ ...field, value: now[name] })]));
  const label = (name) => parts[name].label;
  const error = el("div", { className: "error-text" });
  error.setAttribute("role", "alert");
  const save = el("button", { className: "primary", textContent: "Lưu" });
  const form = el("form", { className: "card" },
    label("enabled"),
    el("div", { className: "two" }, label("page_id"), label("name")),
    label("token"),
    el("div", { className: "two" }, label("messages"), label("comments")),
    label("guide"), label("disclosure"),
    el("div", { className: "two" }, label("model"), label("daily_replies")),
    error,
    el("div", { className: "actions" }, save,
      el("button", { type: "button", textContent: "Quay lại", onclick: () => openChannels(panel) })));
  form.onsubmit = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(Object.entries(parts).map(([name, { input }]) => [
      name, input.type === "checkbox" ? input.checked : input.type === "number" ? input.valueAsNumber : input.value.trim(),
    ]));
    const auto = (channel?.messages !== "auto" && values.messages === "auto") || (channel?.comments !== "auto" && values.comments === "auto");
    if (auto && !confirm("Muse sẽ tự gửi câu trả lời cho khách mà không cần duyệt. Bật?")) return;
    save.disabled = true;
    error.textContent = "";
    try {
      setChannels(await call("/api/channels", { ...values, ...(channel && { id: channel.id }) }));
      openChannels(panel);
    } catch (problem) {
      error.textContent = problem.message;
      save.disabled = false;
    }
  };
  panel.replaceChildren(form);
}

// ---- Trả lời

const cards = new Map(); // chỉ vẽ lại câu có thay đổi, để chữ đang sửa không bị mất
let inbox = null;

function openInbox(panel) {
  inbox = panel;
  cards.clear();
  panel.replaceChildren();
}

async function refreshInbox() {
  const { replies } = await call("/api/replies");
  const nodes = replies.map((reply) => {
    const version = JSON.stringify(reply);
    if (cards.get(reply.id)?.version !== version) cards.set(reply.id, { version, node: replyCard(reply) });
    return cards.get(reply.id).node;
  });
  if (!nodes.length) nodes.push(el("p", { className: "empty", textContent: "Chưa có tin nào. Bật trả lời cho kênh ở mục Kênh." }));
  const old = [...inbox.children];
  if (old.length !== nodes.length || old.some((node, index) => node !== nodes[index])) inbox.replaceChildren(...nodes);
}

function replyCard(reply) {
  const answer = el("textarea", { rows: 4, value: reply.answer });
  answer.setAttribute("aria-label", "Câu trả lời");
  const act = (label, path, className = "") => el("button", {
    type: "button", textContent: label, className,
    onclick: async (event) => {
      event.target.disabled = true;
      try {
        await call(`/api/replies/${reply.id}/${path}`, path === "send" ? { text: answer.value } : {});
        await refreshInbox();
      } catch (error) {
        notice(error.message);
        event.target.disabled = false;
      }
    },
  });
  const time = new Date(reply.received_at * 1000).toLocaleString("vi-VN", { dateStyle: "short", timeStyle: "short" });
  const kind = reply.kind === "message" ? "tin nhắn" : "bình luận";
  return el("article", { className: "card" },
    el("div", { className: "row" },
      el("b", { textContent: reply.sender || "Khách" }),
      el("small", { textContent: `${reply.channel} · ${kind} · ${time}` })),
    el("div", { className: "question", textContent: reply.question }),
    reply.editable ? answer : reply.answer && el("p", { textContent: reply.answer }),
    el("div", { className: "row" },
      el("small", { textContent: [reply.label, reply.error].filter(Boolean).join(": ") }),
      reply.editable && el("div", { className: "actions" }, act("Bỏ qua", "skip"), act("Gửi", "send", "primary"))));
}

export const PANELS = {
  tra_loi: { label: "Trả lời", hint: "Tin nhắn và bình luận của khách, Muse soạn sẵn câu trả lời.", open: openInbox, refresh: refreshInbox },
  kenh: { label: "Kênh", hint: "Các trang Facebook được quản lý từ đây.", open: openChannels },
};
