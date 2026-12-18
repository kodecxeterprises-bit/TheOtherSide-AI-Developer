import { useEffect, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { Bot, Box, CheckCircle2, CircleHelp, Code2, FolderOpen, MessageSquare, Send, ShieldCheck, Sparkles } from "lucide-react";
import "./App.css";

type Message = { role: "assistant" | "user"; text: string };
type BackendStatus = {
  ok: boolean;
  gemini_configured: boolean;
  project_configured: boolean;
  project_path: string | null;
};

const API = "http://127.0.0.1:8765";

export default function App() {
  const [mode, setMode] = useState<"approval" | "autonomous">("approval");
  const [prompt, setPrompt] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [projectPath, setProjectPath] = useState("");
  const [status, setStatus] = useState<BackendStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [setupMessage, setSetupMessage] = useState("");
  const [messages, setMessages] = useState<Message[]>([
    { role: "assistant", text: "Welcome back. I'm the development workspace for THE OTHER SIDE. The local Python service is starting. Once Gemini and your Unreal project are configured, I can inspect project files and help with development." },
  ]);

  useEffect(() => {
    let active = true;
    const check = async () => {
      try {
        const response = await fetch(`${API}/api/status`);
        if (!response.ok) throw new Error("Backend unavailable");
        const data = (await response.json()) as BackendStatus;
        if (active) {
          setStatus(data);
          if (data.project_path) setProjectPath(data.project_path);
        }
      } catch {
        if (active) setStatus(null);
      }
    };
    void check();
    const timer = window.setInterval(check, 2500);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  async function sendMessage(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = prompt.trim();
    if (!value || busy) return;
    setMessages((current) => [...current, { role: "user", text: value }]);
    setPrompt("");
    setBusy(true);
    try {
      const response = await fetch(`${API}/api/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: value, session_id: "desktop-main" }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "The AI request failed.");
      setMessages((current) => [...current, { role: "assistant", text: data.reply }]);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not reach the local AI backend.";
      setMessages((current) => [...current, { role: "assistant", text: `I couldn't complete that request: ${message}` }]);
    } finally {
      setBusy(false);
    }
  }

  async function saveApiKey(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!apiKey.trim()) return;
    setSetupMessage("Saving API key locally…");
    try {
      const response = await fetch(`${API}/api/settings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: apiKey.trim() }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not save the key.");
      setApiKey("");
      setSetupMessage("Gemini API key saved locally. It was not uploaded to GitHub.");
      const check = await fetch(`${API}/api/status`);
      setStatus((await check.json()) as BackendStatus);
    } catch (error) {
      setSetupMessage(error instanceof Error ? error.message : "Could not save the key.");
    }
  }

  async function browseProject() {
    try {
      const selected = await open({ directory: true, multiple: false, title: "Select your Unreal Engine project folder" });
      if (typeof selected === "string") {
        setProjectPath(selected);
        setSetupMessage("Project folder selected. Click Connect to finish.");
      }
    } catch (error) {
      setSetupMessage(error instanceof Error ? error.message : "Could not open the folder picker.");
    }
  }

  async function saveProject(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!projectPath.trim()) return;
    setSetupMessage("Checking Unreal project folder…");
    try {
      const response = await fetch(`${API}/api/project`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project_path: projectPath.trim() }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not configure project.");
      setSetupMessage("Unreal project folder connected.");
      const check = await fetch(`${API}/api/status`);
      setStatus((await check.json()) as BackendStatus);
    } catch (error) {
      setSetupMessage(error instanceof Error ? error.message : "Could not configure project.");
    }
  }

  const backendOnline = Boolean(status?.ok);

  return (
    <main className="shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><Sparkles size={20} /></div><div><strong>THE OTHER SIDE</strong><span>AI DEVELOPER</span></div></div>
        <button className="nav-item active"><MessageSquare size={17} /> Workspace</button>
        <button className="nav-item"><FolderOpen size={17} /> Project files</button>
        <button className="nav-item"><Box size={17} /> Unreal Engine</button>
        <div className="sidebar-bottom"><div className="connection"><span className={backendOnline ? "dot" : "dot offline"} /> {backendOnline ? "Python backend online" : "Connecting to backend…"}</div><small>v0.1.0 · Desktop</small></div>
      </aside>

      <section className="workspace">
        <header className="topbar"><div><span className="eyebrow">PROJECT WORKSPACE</span><h1>Development assistant</h1></div><div className="mode-switch"><ShieldCheck size={16} /><select value={mode} onChange={(event) => setMode(event.target.value as "approval" | "autonomous")}><option value="approval">Approval mode</option><option value="autonomous">Autonomous mode (preview)</option></select></div></header>
        <div className="notice"><ShieldCheck size={17} /><span><strong>{backendOnline ? "Python backend connected." : "Starting local Python backend."}</strong> {backendOnline ? "Your desktop app is talking to its local FastAPI service." : "The bundled service should start automatically. Keep the app open while it starts."}</span></div>

        <section className="setup-panel">
          <div className="setup-title"><strong>Connect your AI workspace</strong><span>{status?.gemini_configured ? "Gemini configured" : "Gemini API key required"} · {status?.project_configured ? "Unreal project connected" : "Project folder required"}</span></div>
          <div className="setup-grid">
            <form onSubmit={saveApiKey} className="setup-form">
              <label htmlFor="gemini-key">Gemini API key</label>
              <div className="setup-input-row"><input id="gemini-key" type="password" autoComplete="off" value={apiKey} onChange={(event) => setApiKey(event.target.value)} placeholder={status?.gemini_configured ? "Key saved — enter to replace" : "Paste your Gemini API key"} /><button type="submit" disabled={!apiKey.trim()} title={!backendOnline ? "Backend is offline; this will work when it starts." : undefined}>Save key</button></div>
            </form>
            <form onSubmit={saveProject} className="setup-form">
              <label htmlFor="project-path">Unreal project folder</label>
              <div className="setup-input-row"><input id="project-path" value={projectPath} onChange={(event) => setProjectPath(event.target.value)} placeholder="Choose your Unreal project folder" readOnly /><button type="button" onClick={browseProject}>Browse…</button><button type="submit" disabled={!projectPath.trim()} title={!backendOnline ? "Backend is offline; this will work when it starts." : undefined}>Connect</button></div>
            </form>
          </div>
          {setupMessage && <p className="setup-message">{setupMessage}</p>}
          <p className="setup-footnote">Your API key is saved in your Windows user configuration folder, not in the repository. Project inspection is read-only in this build.</p>
        </section>

        <section className="chat">
          <div className="chat-heading"><div className="assistant-avatar"><Bot size={21} /></div><div><strong>AI development chat</strong><span>Gemini-powered · Unreal project inspection</span></div><span className="status-pill"><span className={backendOnline ? "dot" : "dot offline"} /> {backendOnline ? "Backend online" : "Backend offline"}</span></div>
          <div className="messages">{messages.map((message, index) => <article className={`message ${message.role}`} key={index}><div className="message-avatar">{message.role === "assistant" ? <Bot size={16} /> : "You"}</div><p>{message.text}</p></article>)}</div>
          <form className="composer" onSubmit={sendMessage}><textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} placeholder={backendOnline ? "Ask about your Unreal project…" : "Waiting for local backend…"} rows={2} disabled={!backendOnline || busy} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} /><button type="submit" aria-label="Send message" disabled={!prompt.trim() || !backendOnline || busy}>{busy ? "…" : <Send size={18} />}</button></form>
          <p className="composer-hint">Enter to send · Shift + Enter for a new line · Project inspection is read-only</p>
        </section>
        <footer className="footer"><span><CheckCircle2 size={14} /> {backendOnline ? "Local service ready" : "Waiting for service"}</span><span><CircleHelp size={14} /> Approval mode is the default</span><span><Code2 size={14} /> Built for Unreal Engine 5.8</span></footer>
      </section>
    </main>
  );
}
