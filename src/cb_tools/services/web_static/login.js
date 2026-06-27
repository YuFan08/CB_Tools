const form = document.querySelector("#loginForm");
const username = document.querySelector("#username");
const password = document.querySelector("#password");
const errorBox = document.querySelector("#loginError");
const submitButton = document.querySelector("#submitButton");
const togglePassword = document.querySelector("#togglePassword");

togglePassword.addEventListener("click", () => {
  const showing = password.type === "text";
  password.type = showing ? "password" : "text";
  togglePassword.setAttribute("aria-label", showing ? "显示密码" : "隐藏密码");
  togglePassword.textContent = showing ? "◉" : "◎";
  password.focus();
});

form.addEventListener("submit", async event => {
  event.preventDefault();
  errorBox.classList.add("hidden");
  submitButton.disabled = true;
  submitButton.querySelector("span").textContent = "正在验证…";
  try {
    const response = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: username.value.trim(),
        password: password.value,
      }),
    });
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || "登录失败");
    window.location.replace("/");
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.classList.remove("hidden");
    password.select();
  } finally {
    submitButton.disabled = false;
    submitButton.querySelector("span").textContent = "进入控制台";
  }
});
