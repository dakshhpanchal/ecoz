// Penger's background script: the right-click menu, and the one place that talks to the native host.
// Every request goes through the host (app.penger.browser), which the browser starts for that one
// message and stops afterwards; the extension itself has no network access.
const api = globalThis.browser ?? chrome;
const HOST = "app.penger.browser";

function isWeb(url) {
  return typeof url === "string" && /^https?:\/\//.test(url);
}

async function ask(message) {
  try {
    return await api.runtime.sendNativeMessage(HOST, message);
  } catch (e) {
    return { ok: false, error: "Penger's browser helper isn't installed. Run install.sh again." };
  }
}

function sent(reply, what) {
  if (!reply || !reply.ok) return reply?.error || "That didn't work.";
  return reply.status === "delivered" ? `Sent ${what} to your phone.`
    : `Your phone isn't connected; ${what} goes over when it is (within 10 minutes).`;
}

async function sendTab(tab) {
  if (!tab || !isWeb(tab.url)) return "Only web pages can be sent.";
  return sent(await ask({ op: "tab", url: tab.url, title: tab.title || "" }), "the page");
}

async function sendAllTabs() {
  const tabs = (await api.tabs.query({ currentWindow: true })).filter((t) => isWeb(t.url));
  if (!tabs.length) return "No web pages in this window.";
  const reply = await ask({ op: "tabs", tabs: tabs.map((t) => ({ url: t.url, title: t.title || "" })) });
  return sent(reply, reply?.count === 1 ? "the page" : `${reply?.count ?? tabs.length} tabs`);
}

async function sendText(text) {
  return sent(await ask({ op: "text", text }), "it");
}

async function createMenus() {
  await api.contextMenus.removeAll();
  api.contextMenus.create({ id: "penger-page", title: "Send page to phone", contexts: ["page"] });
  api.contextMenus.create({ id: "penger-link", title: "Send link to phone", contexts: ["link"] });
  api.contextMenus.create({ id: "penger-selection", title: "Send selection to phone", contexts: ["selection"] });
}

api.runtime.onInstalled.addListener(createMenus);

api.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === "penger-page") await sendTab(tab);
  else if (info.menuItemId === "penger-link" && isWeb(info.linkUrl)) await ask({ op: "tab", url: info.linkUrl, title: "" });
  else if (info.menuItemId === "penger-selection" && info.selectionText) await sendText(info.selectionText);
});

// "Continue on phone" (off by default, switched in Penger's settings): keep one helper open so the
// service can ask, at the moment you walk away, which page is open. Nothing is sent until it asks.
// With the setting off, the helper says so and closes, and we don't keep it.
let port = null;

function ensurePort() {
  if (port) return;
  try {
    port = api.runtime.connectNative(HOST);
  } catch (e) {
    port = null;
    return;
  }
  port.onMessage.addListener(async (message) => {
    if (message?.listening === false) {
      port?.disconnect();
      port = null;
    } else if (message?.ask === "tab") {
      const [tab] = await api.tabs.query({ active: true, lastFocusedWindow: true });
      const win = tab ? await api.windows.get(tab.windowId) : null;
      port?.postMessage({
        id: message.id, url: tab?.url ?? "", title: tab?.title ?? "",
        focused: Boolean(win?.focused), lastAccessed: tab?.lastAccessed ?? 0,
      });
    }
  });
  port.onDisconnect.addListener(() => { port = null; });
  port.postMessage({ op: "listen" });
}

api.runtime.onStartup.addListener(ensurePort);
ensurePort();

// The popup asks here, so there is one copy of the sending code.
api.runtime.onMessage.addListener((message, _sender, respond) => {
  ensurePort(); // picks up "Continue on phone" switched on since the browser started
  const work = {
    tab: async () => sendTab((await api.tabs.query({ active: true, currentWindow: true }))[0]),
    all: sendAllTabs,
    recent: async () => ask({ op: "recent" }),
  }[message?.op];
  if (!work) return false;
  work().then(respond, (e) => respond(String(e)));
  return true; // answering later
});
