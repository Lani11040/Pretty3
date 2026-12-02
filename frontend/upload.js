const input = document.querySelector("#picture");
const preview = document.querySelector("#preview");
const statusText = document.querySelector("#status");
let currentUrl;
input.addEventListener("change", () => {
  if (currentUrl) URL.revokeObjectURL(currentUrl);
  preview.hidden = true;
  preview.removeAttribute("src");
  statusText.textContent = "";
  const file = input.files[0];
  if (!file) return;
  if (!["image/png", "image/jpeg"].includes(file.type)) {
    statusText.textContent = "PNG 또는 JPG 파일을 선택해 주세요.";
    return;
  }
  currentUrl = URL.createObjectURL(file);
  preview.src = currentUrl;
});
preview.onload = () => { preview.hidden = false; };
preview.onerror = () => { statusText.textContent = "이미지를 읽을 수 없습니다."; };
