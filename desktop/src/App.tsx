import { useState } from "react";
import { Bot, Box, CheckCircle2, CircleHelp, Code2, FolderOpen, MessageSquare, Send, ShieldCheck, Sparkles } from "lucide-react";
import "./App.css";

type Message = { role: "assistant" | "user"; text: string };

export default function App() {
  const [mode, setMode] = useState<"approval" | "autonomous">("approval");
  const [prompt, setPrompt] = useState("");
  const [messages, setMessages] = useState<Message[]>([
    { role: "assistant", text: "Welcome back. I'm the development workspace for THE OTHER SIDE. Start by asking me to inspect a system, explain an error, or plan a change. Project access and Unreal integration are not connected in this starter build yet." },
  ]);

  function sendMessage(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = prompt.trim();
    if (!value) return;
    setMessages((current) => [...current, { role: "user", text: value }, { role: "assistant", text: "Your request is saved in this local interface state. The AI service is not connected yet, so no project files have been read or changed." }]);
    setPrompt("");
  }

  return (
    <main className="shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><Sparkles size={20} /></div><div><strong>THE OTHER SIDE</strong><span>AI DEVELOPER</span></div></div>
        <button className="nav-item active"><MessageSquare size={17} /> Workspace</button>
        <button className="nav-item"><FolderOpen size={17} /> Project files</button>
        <button className="nav-item"><Box size={17} /> Unreal Engine</button>
        <div className="sidebar-bottom"><div className="connection"><span className="dot" /> Starter workspace</div><small>v0.1.0 · Desktop</small></div>
      </aside>

      <section className="workspace">
        <header className="topbar"><div><span className="eyebrow">PROJECT WORKSPACE</span><h1>Development assistant</h1></div><div className="mode-switch"><ShieldCheck size={16} /><select value={mode} onChange={(event) => setMode(event.target.value as "approval" | "autonomous")}><option value="approval">Approval mode</option><option value="autonomous">Autonomous mode (preview)</option></select></div></header>
        <div className="notice"><ShieldCheck size={17} /><span><strong>Safe by default.</strong> This starter interface cannot access or modify your Unreal project yet. Autonomous mode is a preview selector only.</span></div>
        <section className="chat">
          <div className="chat-heading"><div className="assistant-avatar"><Bot size={21} /></div><div><strong>AI development chat</strong><span>Plan, troubleshoot, and build — one step at a time</span></div><span className="status-pill"><span className="dot" /> UI online</span></div>
          <div className="messages">{messages.map((message, index) => <article className={`message ${message.role}`} key={index}><div className="message-avatar">{message.role === "assistant" ? <Bot size={16} /> : "You"}</div><p>{message.text}</p></article>)}</div>
          <form className="composer" onSubmit={sendMessage}><textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} placeholder="Ask about your Unreal project..." rows={2} /><button type="submit" aria-label="Send message" disabled={!prompt.trim()}><Send size={18} /></button></form>
          <p className="composer-hint">Enter to send · Shift + Enter for a new line · No files are changed by this starter UI</p>
        </section>
        <footer className="footer"><span><CheckCircle2 size={14} /> Interface ready</span><span><CircleHelp size={14} /> Backend connection coming next</span><span><Code2 size={14} /> Built for Unreal Engine 5.8</span></footer>
      </section>
    </main>
  );
}
