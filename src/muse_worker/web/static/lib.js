// Các hàm dùng chung của giao diện.
export const $ = (id) => document.getElementById(id);
export const usd = (value) => `${value.toLocaleString("vi-VN", { minimumFractionDigits: 2, maximumFractionDigits: 4 })} USD`;

// Tạo phần tử. Chữ luôn đi qua textContent nên nội dung lạ không chạy được thành mã.
export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter(Boolean));
  return node;
}

export async function call(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "X-Muse-Worker": "1" },
    body: body instanceof Blob ? body : JSON.stringify(body),
  };
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Mất kết nối với muse-worker");
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

export const fileUrl = (job, number) => `/api/jobs/${job.id}/files/${number}`;
export const readText = async (job) => {
  const response = await fetch(fileUrl(job, 0));
  if (!response.ok) throw new Error("Không đọc được file kết quả");
  return response.text();
};

export function notice(text) {
  $("notice").hidden = !text;
  if ($("notice").textContent !== text) $("notice").textContent = text;
}

// Ô nhập kèm nhãn, theo mô tả {label, kind, ...}. Dùng cho mọi biểu mẫu.
export function control(field) {
  const input = {
    text: () => el("textarea", { rows: field.rows ?? 5, value: field.value ?? "" }),
    line: () => el("input", { type: "text", value: field.value ?? "" }),
    secret: () => el("input", { type: "password", autocomplete: "off", placeholder: field.placeholder ?? "" }),
    check: () => el("input", { type: "checkbox", checked: Boolean(field.value) }),
    number: () => el("input", { type: "number", min: field.min, max: field.max, value: field.value, required: true }),
    files: () => el("input", { type: "file", accept: field.accept, multiple: Boolean(field.multiple) }),
    choice: () => {
      const select = el("select", {}, ...field.options.map((option) => {
        const [value, label] = Array.isArray(option) ? option : [option, option];
        return el("option", { value, textContent: label });
      }));
      if (field.value !== undefined) select.value = field.value;
      return select;
    },
  }[field.kind]();
  if (field.required) input.required = true;
  const label = el("label", field.kind === "check" ? { className: "check" } : {}, field.label, input);
  if (field.hint) label.append(el("small", { textContent: field.hint }));
  return { input, label };
}

export const MODELS = [
  ["muse-spark-1.3", "Muse Spark 1.3"],
  ["muse-ember-1.1", "Muse Ember 1.1 (rẻ nhất)"],
  ["muse-wonder-1.0", "Muse Wonder 1.0 (mạnh nhất)"],
];
