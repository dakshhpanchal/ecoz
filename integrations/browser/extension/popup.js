const api = globalThis.browser ?? chrome;
const note = document.getElementById("note");

function ago(seconds) {
  const minutes = Math.round((Date.now() / 1000 - seconds) / 60);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 24 ? `${hours} h ago` : `${Math.round(hours / 24)} d ago`;
}

for (const op of ["tab", "all"]) {
  const button = document.getElementById(op);
  button.addEventListener("click", async () => {
    button.disabled = true;
    note.textContent = "Sending…";
    note.textContent = await api.runtime.sendMessage({ op });
    button.disabled = false;
  });
}

async function showRecent() {
  const list = document.getElementById("recent");
  const reply = await api.runtime.sendMessage({ op: "recent" });
  list.replaceChildren();
  const links = reply?.ok ? reply.links : [];
  if (!reply?.ok) {
    const li = document.createElement("li");
    li.className = "dim";
    li.textContent = reply?.error || "Couldn't reach Penger.";
    list.append(li);
    return;
  }
  if (!links.length) {
    const li = document.createElement("li");
    li.className = "dim";
    li.textContent = "Links you share from the phone show up here.";
    list.append(li);
  }
  for (const link of links) {
    const li = document.createElement("li");
    const a = document.createElement("a");
    a.href = link.url;
    a.title = link.url;
    a.textContent = link.url.replace(/^https?:\/\/(www\.)?/, "");
    a.addEventListener("click", (event) => {
      event.preventDefault();
      api.tabs.create({ url: link.url });
      window.close();
    });
    const when = document.createElement("span");
    when.className = "when";
    when.textContent = ago(link.at);
    li.append(a, when);
    list.append(li);
  }
}

showRecent();
