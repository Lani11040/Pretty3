"use strict";

const $ = id => document.getElementById(id);
const form = $("options");
const fields = form.elements;
const picture = $("picture");
const preview = $("preview");
const drop = $("drop");
let selected, result, busy = false;

function message(text, field) {
  $("status").textContent = text;
  form.querySelector("[aria-invalid]")?.removeAttribute("aria-invalid");
  if (text) {
    fields.namedItem(field)?.setAttribute("aria-invalid", "true");
    $("status").scrollIntoView({ block: "nearest" });
  }
}

function show(step) {
  message("");
  for (const section of document.querySelectorAll("main section")) {
    section.hidden = section.id !== step;
  }
  for (const tab of document.querySelectorAll("nav button")) {
    if (tab.dataset.step === step) tab.setAttribute("aria-current", "step");
    else tab.removeAttribute("aria-current");
    tab.disabled = (tab.dataset.step === "settings" && !selected) ||
                   (tab.dataset.step === "ready" && !result);
  }
  $(step).querySelector("h1").focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

function lock(value) {
  busy = value;
  document.querySelector("nav").inert = value;
  document.querySelector("main").inert = value;
  document.querySelector("main").setAttribute("aria-busy", String(value));
}

function estimate() {
  const width = fields.width_mm.valueAsNumber;
  const depth = fields.thickness_mm.valueAsNumber;
  const auto = fields.keep_aspect_ratio.checked;
  fields.height_mm.disabled = auto;
  $("estimate").hidden = !auto;
  if (auto) {
    const height = width * preview.naturalHeight / preview.naturalWidth;
    fields.height_mm.value = height > 0 ? Number(height.toFixed(3)) : "";
  }
  $("spanWidth").textContent = (width > 0 ? width : "–") + " mm";
  $("spanDepth").textContent = (depth > 0 ? depth : "–") + " mm";
  $("bar").style.height = (width > 0 && depth > 0 ? Math.min(40, Math.max(2, 296 * depth / width)) : 2) + "px";
}

async function example(name) {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 512;
  const ctx = canvas.getContext("2d");
  // Each sample draws its own thumbnail artwork, so the result does not depend on fonts.
  const art = document.querySelector(`[data-sample="${name}"] .thumb img:last-child`);
  await art.decode();
  const scale = 480 / Math.max(art.naturalWidth, art.naturalHeight);
  const width = art.naturalWidth * scale;
  const height = art.naturalHeight * scale;
  // White paper keeps the drawn lines. Transparency gives the logo and keyring a solid body.
  if (name === "drawing") {
    ctx.fillStyle = "white";
    ctx.fillRect(0, 0, 512, 512);
  }
  ctx.drawImage(art, (512 - width) / 2, (512 - height) / 2, width, height);
  if (name === "keyring") {
    ctx.globalCompositeOperation = "source-in";
    ctx.fillRect(0, 0, 512, 512);
  }
  const png = await new Promise(resolve => canvas.toBlob(resolve));
  if (!png) throw new Error();
  return new File([png], name + ".png", { type: "image/png" });
}

async function select(files, sample) {
  if (busy || (!sample && !files.length)) return;
  if (!sample && files.length !== 1) return message("그림 한 장만 선택해 주세요.");
  message("");
  lock(true);
  let url;
  try {
    const file = sample ? await example(sample) : files[0];
    if (!["image/png", "image/jpeg"].includes(file.type)) return message("PNG 또는 JPG 파일을 선택해 주세요.");
    if (file.size > 5 * 1024 * 1024) return message("5 MiB 이하의 그림을 선택해 주세요.");
    url = URL.createObjectURL(file);
    const image = new Image();
    image.src = url;
    await image.decode();
    if (image.width * image.height > 16000000 || Math.max(image.width, image.height) > 8192) {
      return message("그림의 해상도를 줄여 주세요. 한 변 8,192픽셀, 전체 1,600만 픽셀까지 가능해요.");
    }
    if (selected) URL.revokeObjectURL(preview.src);
    preview.src = url;
    selected = file;
    result = null;
    form.reset();
    fields.keyring_enabled.checked = sample === "keyring";
    fields.auto_correct.checked = sample === "drawing";
    $("name").textContent = file.name;
    await preview.decode();
    estimate();
    show("settings");
  } catch {
    message("그림을 읽을 수 없습니다. 다른 PNG 또는 JPG를 선택해 주세요.");
  } finally {
    if (url && url !== preview.src) URL.revokeObjectURL(url);
    picture.value = "";
    lock(false);
  }
}

$("help").onclick = () => $("instructions").showModal();
$("choose").onclick = () => picture.click();
picture.onchange = () => select(picture.files);
document.querySelectorAll("[data-step]").forEach(button => {
  button.onclick = () => show(button.dataset.step);
});
document.querySelectorAll("[data-sample]").forEach(button => {
  button.onclick = () => select([], button.dataset.sample);
});
drop.ondragover = event => {
  event.preventDefault();
  drop.classList.add("drag");
};
drop.ondragleave = () => drop.classList.remove("drag");
drop.ondrop = event => {
  event.preventDefault();
  drop.classList.remove("drag");
  select(event.dataTransfer.files);
};
form.oninput = () => {
  message("");
  estimate();
};

const hints = {
  NO_CONTOUR: "선이 진하고 배경과 색이 확실히 다른 그림인지 확인해 주세요.",
  KEYRING_NOT_FIT: "가로 길이를 늘리거나 키링 구멍을 끄고 다시 만들어 보세요.",
};

async function apiError(response) {
  const data = await response.json().catch(() => null);
  const detail = data?.detail;
  const text = detail?.message || "요청을 처리하지 못했어요. 서버 상태를 확인해 주세요. (" + response.status + ")";
  message([text, hints[detail?.code]].filter(Boolean).join(" "), detail?.field);
}

form.onsubmit = async event => {
  event.preventDefault();
  if (busy || !selected) return;
  message("");
  const body = new FormData(form);
  body.set("file", selected);
  for (const name of ["keep_aspect_ratio", "keyring_enabled", "auto_correct"]) {
    body.set(name, String(fields[name].checked));
  }
  lock(true);
  $("make").textContent = "STL 만드는 중…";
  try {
    const response = await fetch("/api/conversions", { method: "POST", body });
    if (response.status !== 201) return await apiError(response);
    result = await response.json();
    $("thumbnail").src = preview.src;
    $("filename").textContent = result.filename;
    $("dimensions").textContent = [result.width_mm, result.height_mm, result.thickness_mm].join(" × ") + " mm";
    $("details").textContent = result.size_bytes.toLocaleString("ko-KR") + " 바이트 · 바닥판 없음" +
      (fields.keyring_enabled.checked ? " · 키링 구멍 포함" : "");
    $("warnings").replaceChildren(...result.warnings.map(warning => {
      const line = document.createElement("p");
      line.textContent = warning.message;
      return line;
    }));
    show("ready");
  } catch {
    message("변환 결과를 확인하지 못했어요. 연결을 확인해 주세요. 자동으로 다시 보내지 않습니다.");
  } finally {
    $("make").textContent = "STL 만들기 →";
    lock(false);
  }
};

$("download").onclick = async () => {
  if (busy || !result) return;
  message("");
  lock(true);
  $("download").textContent = "파일 받는 중…";
  try {
    const response = await fetch(result.download_url, { cache: "no-store" });
    if (!response.ok) return await apiError(response);
    const file = await response.blob();
    if (file.size !== result.size_bytes) return message("파일 크기가 맞지 않아요. 다시 다운로드해 주세요.");
    const link = document.createElement("a");
    link.href = URL.createObjectURL(file);
    link.download = result.filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 30000);
    $("saved").showModal();
  } catch {
    message("파일을 받지 못했어요. 서버 연결을 확인해 주세요.");
  } finally {
    $("download").textContent = "↓　STL 다운로드";
    lock(false);
  }
};
