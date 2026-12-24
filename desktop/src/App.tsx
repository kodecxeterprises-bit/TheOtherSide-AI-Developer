import { useEffect, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import { Bot, Box, Check, CheckCircle2, CircleHelp, Code2, Copy, FolderOpen, MessageSquare, Play, Plus, Send, ShieldCheck, Sparkles, Trash2, UserRound, WandSparkles } from "lucide-react";
import "./App.css";

type Message = { role: "assistant" | "user"; text: string; created_at?: string };
type Conversation = { id: string; title: string; updated_at: string };
type BackendStatus = { ok: boolean; gemini_configured: boolean; project_configured: boolean; project_path: string | null; database?: string };
type CharacterPipelineStatus = { ok: boolean; blender: { available: boolean; path: string | null; running?: boolean; pid?: number | null }; makehuman: { available: boolean; path: string | null; running?: boolean; pid?: number | null }; supported_inputs: string[]; supported_outputs: string[]; capabilities: string[]; limitations: string[] };
type CharacterCreateResult = { ok: boolean; name: string; output: string; output_bytes: number; rigged: boolean; message: string; spec?: Record<string,string> };
type CharacterResult = { ok: boolean; output: string; output_bytes: number; rigged: boolean; report?: { objects?: Array<{ name: string; vertices: number; polygons: number; materials: number }>; armatures?: string[]; warnings?: string[] }; message: string };
type UnrealStatus = { connected: boolean; editor_connected?: boolean; integration_connected?: boolean; integration_configured?: boolean; integration_message?: string; integration_plugin?: string | null; integration_version?: string | null; integration_capabilities?: string[]; pid: number | null; editor_path: string | null; project_path: string | null; message: string };
const API = "http://127.0.0.1:8765";

export default function App() {
  const [mode, setMode] = useState<"approval" | "autonomous">("approval");
  const [activeNav, setActiveNav] = useState<"workspace" | "project" | "unreal" | "characters">("workspace");

  function navigateTo(section: typeof activeNav, elementId: string) {
    setActiveNav(section);
    document.getElementById(elementId)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  const [prompt, setPrompt] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [projectPath, setProjectPath] = useState("");
  const [status, setStatus] = useState<BackendStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [setupMessage, setSetupMessage] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversation, setActiveConversation] = useState("");
  const [unrealStatus, setUnrealStatus] = useState<UnrealStatus>({ connected: false, pid: null, editor_path: null, project_path: null, message: "Checking for Unreal Editor…" });
  const [launchingEditor, setLaunchingEditor] = useState(false);
  const [mcpTools, setMcpTools] = useState<string[]>([]);
  const [mcpMessage, setMcpMessage] = useState("Unreal MCP tools have not been discovered yet.");
  const [checkingMcp, setCheckingMcp] = useState(false);
  const [copiedMessage, setCopiedMessage] = useState<number | null>(null);
  const [characterStatus, setCharacterStatus] = useState<CharacterPipelineStatus | null>(null);
  const [characterFile, setCharacterFile] = useState("");
  const [characterFormat, setCharacterFormat] = useState<"fbx" | "glb">("fbx");
  const [characterBusy, setCharacterBusy] = useState(false);
  const [characterMessage, setCharacterMessage] = useState("");
  const [characterResult, setCharacterResult] = useState<CharacterResult | null>(null);
  const [characterPrompt, setCharacterPrompt] = useState("");
  const [creatingCharacter, setCreatingCharacter] = useState(false);
  const [createdCharacter, setCreatedCharacter] = useState<CharacterCreateResult | null>(null);

  async function refreshConversations(preferredId?: string) {
    const response = await fetch(`${API}/api/conversations`);
    if (!response.ok) throw new Error("Could not load chat history.");
    const data = await response.json();
    const items = data.conversations as Conversation[];
    setConversations(items);
    const nextId = preferredId && items.some((item) => item.id === preferredId) ? preferredId : activeConversation && items.some((item) => item.id === activeConversation) ? activeConversation : items[0]?.id;
    if (nextId && nextId !== activeConversation) await selectConversation(nextId);
    if (!nextId) {
      setActiveConversation("");
      setMessages([]);
    }
  }

  async function selectConversation(id: string) {
    setActiveConversation(id);
    const response = await fetch(`${API}/api/conversations/${id}/messages`);
    if (!response.ok) return;
    const data = await response.json();
    setMessages(data.messages as Message[]);
  }

  async function newConversation() {
    try {
      const response = await fetch(`${API}/api/conversations`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: "New chat" }) });
      if (!response.ok) throw new Error("Could not create a new chat.");
      const data = await response.json();
      setActiveConversation(data.id);
      setMessages([]);
      await refreshConversations(data.id);
    } catch (error) {
      setSetupMessage(error instanceof Error ? error.message : "Could not create a chat.");
    }
  }

  async function deleteConversation(id: string) {
    if (!window.confirm("Delete this conversation and its messages permanently?")) return;
    const response = await fetch(`${API}/api/conversations/${id}`, { method: "DELETE" });
    if (!response.ok) { setSetupMessage("Could not delete this conversation."); return; }
    const remaining = conversations.filter((item) => item.id !== id);
    setConversations(remaining);
    if (activeConversation === id) {
      if (remaining[0]) await selectConversation(remaining[0].id);
      else { setActiveConversation(""); setMessages([]); await newConversation(); }
    }
  }

  useEffect(() => {
    let active = true;
    let historyLoaded = false;
    const check = async () => {
      try {
        const response = await fetch(`${API}/api/status`);
        if (!response.ok) throw new Error("Backend unavailable");
        const data = (await response.json()) as BackendStatus;
        if (active) {
          setStatus(data);
          if (data.project_path) setProjectPath(data.project_path);
          if (!historyLoaded) {
            await refreshConversations();
            historyLoaded = true;
          }
        }
      } catch {
        if (active) setStatus(null);
      }
    };
    void check();
    const timer = window.setInterval(check, 10000);
    void checkUnrealStatus();
    void refreshCharacterStatus();
    const unrealTimer = window.setInterval(() => void checkUnrealStatus(), 2000);
    // The packaged backend can finish starting after the React shell. Keep the
    // tool inventory fresh so an early failed request never leaves stale
    // "Not detected" labels on screen.
    const characterTimer = window.setInterval(() => void refreshCharacterStatus(), 5000);
    return () => {
      active = false;
      window.clearInterval(timer);
      window.clearInterval(unrealTimer);
      window.clearInterval(characterTimer);
    };
  }, []);

  async function refreshCharacterStatus() {
    try {
      const response = await fetch(`${API}/api/character-pipeline/status`, { cache: "no-store" });
      if (!response.ok) throw new Error("Character pipeline status unavailable.");
      const data = await response.json() as CharacterPipelineStatus;
      setCharacterStatus(data);
      if (data.ok) setCharacterMessage("");
    } catch (error) {
      setCharacterStatus(null);
      setCharacterMessage(error instanceof Error ? error.message : "Character pipeline status unavailable.");
    }
  }

  async function chooseCharacterFile() {
    try {
      const selected = await open({ multiple: false, title: "Choose a character mesh", filters: [{ name: "3D character mesh", extensions: ["fbx", "glb", "gltf", "obj", "dae", "stl", "ply"] }] });
      if (typeof selected === "string") { setCharacterFile(selected); setCharacterResult(null); setCharacterMessage(""); }
    } catch (error) { setCharacterMessage(error instanceof Error ? error.message : "Could not open the file picker."); }
  }

  async function launchCharacterTool(tool: "makehuman" | "blender") {
    setCharacterBusy(true);
    try {
      const response = await fetch(`${API}/api/character-pipeline/launch-${tool}`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || tool + " could not be launched.");
      setCharacterMessage(data.message || tool + " launch requested.");
      await refreshCharacterStatus();
    } catch (error) { setCharacterMessage(error instanceof Error ? error.message : tool + " could not be launched."); }
    finally { setCharacterBusy(false); }
  }

  async function createCharacter() {
    if (!characterPrompt.trim() || creatingCharacter) return;
    setCreatingCharacter(true); setCreatedCharacter(null);
    setCharacterMessage("Gemini is preparing the character spec; Blender is building the starter mesh…");
    try {
      const response = await fetch(API + "/api/character-pipeline/create", { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({prompt:characterPrompt,output_format:characterFormat}) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Character creation failed.");
      setCreatedCharacter(data as CharacterCreateResult); setCharacterMessage(data.message || "Character exported.");
    } catch(error) { setCharacterMessage(error instanceof Error ? error.message : "Character creation failed."); }
    finally { setCreatingCharacter(false); }
  }

  async function processCharacter() {
    if (!characterFile || characterBusy) return;
    setCharacterBusy(true); setCharacterMessage("Blender is processing the mesh…"); setCharacterResult(null);
    try {
      const response = await fetch(`${API}/api/character-pipeline/process`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ source_path: characterFile, output_format: characterFormat }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Character processing failed.");
      setCharacterResult(data as CharacterResult); setCharacterMessage(data.message || "Mesh processing complete.");
    } catch (error) { setCharacterMessage(error instanceof Error ? error.message : "Character processing failed."); }
    finally { setCharacterBusy(false); }
  }

  async function checkUnrealStatus() {
    try {
      const response = await fetch(`${API}/api/unreal/status`);
      if (!response.ok) throw new Error("Could not check Unreal Editor status.");
      setUnrealStatus(await response.json() as UnrealStatus);
    } catch {
      setUnrealStatus({ connected: false, pid: null, editor_path: null, project_path: null, message: "Unreal status service unavailable." });
    }
  }

  async function discoverUnrealMcpTools() {
    setCheckingMcp(true);
    try {
      const response = await fetch(`${API}/api/unreal/mcp/tools`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "MCP discovery failed.");
      const names = (data.tools || []).map((tool: { name?: string }) => tool.name || "Unnamed tool");
      setMcpTools(names);
      setMcpMessage(data.connected ? `Connected to MCP server · ${names.length} tools discovered` : (data.message || "No MCP server connected."));
    } catch (error) {
      setMcpMessage(error instanceof Error ? error.message : "MCP discovery failed.");
      setMcpTools([]);
    } finally {
      setCheckingMcp(false);
    }
  }

  async function installUnrealBridgePlugin() {
    try {
      const response = await fetch(`${API}/api/unreal/bridge/install`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not install the Unreal plugin.");
      setSetupMessage(data.message || "Plugin installed. Configure the bridge and restart Unreal Editor.");
      await checkUnrealStatus();
    } catch (error) {
      setSetupMessage(error instanceof Error ? error.message : "Could not install the Unreal plugin.");
    }
  }

  async function configureUnrealBridge() {
    try {
      const response = await fetch(`${API}/api/unreal/bridge/configure`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not configure the Unreal integration.");
      setSetupMessage(data.message || "Bridge configured. Restart Unreal Editor after installing the plugin.");
      await checkUnrealStatus();
    } catch (error) {
      setSetupMessage(error instanceof Error ? error.message : "Could not configure the Unreal integration.");
    }
  }

  async function launchUnrealEditor() {
    if (launchingEditor || !status?.project_configured) return;
    setLaunchingEditor(true);
    setUnrealStatus((current) => ({ ...current, message: "Launching Unreal Editor…" }));
    try {
      const response = await fetch(`${API}/api/unreal/launch`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not launch Unreal Editor.");
      setUnrealStatus(data as UnrealStatus);
      window.setTimeout(() => void checkUnrealStatus(), 2500);
    } catch (error) {
      setUnrealStatus((current) => ({ ...current, message: error instanceof Error ? error.message : "Could not launch Unreal Editor." }));
    } finally {
      setLaunchingEditor(false);
    }
  }

  async function sendMessage(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = prompt.trim();
    if (!value || busy || !status?.ok) return;
    let conversationId = activeConversation;
    if (!conversationId) {
      const created = await fetch(`${API}/api/conversations`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: "New chat" }) });
      if (!created.ok) return;
      const item = await created.json();
      conversationId = item.id;
      setActiveConversation(conversationId);
    }
    setMessages((current) => [...current, { role: "user", text: value }]);
    setPrompt("");
    setBusy(true);
    try {
      const response = await fetch(`${API}/api/chat`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: value, session_id: conversationId, mode }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "The AI request failed.");
      setMessages((current) => [...current, { role: "assistant", text: data.reply }]);
      await refreshConversations(conversationId);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Could not reach the local AI backend.";
      setMessages((current) => [...current, { role: "assistant", text: `I couldn't complete that request: ${message}` }]);
    } finally { setBusy(false); }
  }

  async function copyAssistantMessage(text: string, index: number) {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const textarea = document.createElement("textarea");
        textarea.value = text;
        textarea.style.position = "fixed";
        textarea.style.opacity = "0";
        document.body.appendChild(textarea);
        textarea.select();
        const copied = document.execCommand("copy");
        textarea.remove();
        if (!copied) throw new Error("Clipboard access was denied.");
      }
      setCopiedMessage(index);
      window.setTimeout(() => setCopiedMessage((current) => current === index ? null : current), 1800);
    } catch {
      setSetupMessage("Couldn't copy that response. Check Windows clipboard permissions and try again.");
    }
  }

  async function saveApiKey(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!apiKey.trim()) return;
    setSetupMessage("Saving API key locally…");
    try {
      const response = await fetch(`${API}/api/settings`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ api_key: apiKey.trim() }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not save the key.");
      setApiKey("");
      setSetupMessage("Gemini API key saved locally. It was not uploaded to GitHub.");
      const check = await fetch(`${API}/api/status`);
      setStatus((await check.json()) as BackendStatus);
    } catch (error) { setSetupMessage(error instanceof Error ? error.message : "Could not save the key."); }
  }

  async function browseProject() {
    try {
      const selected = await open({ directory: true, multiple: false, title: "Select your Unreal Engine project folder" });
      if (typeof selected === "string") { setProjectPath(selected); setSetupMessage("Project folder selected. Click Connect to finish."); }
    } catch (error) { setSetupMessage(error instanceof Error ? error.message : "Could not open the folder picker."); }
  }

  async function saveProject(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!projectPath.trim()) return;
    setSetupMessage("Checking Unreal project folder…");
    try {
      const response = await fetch(`${API}/api/project`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ project_path: projectPath.trim() }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not configure project.");
      setSetupMessage("Unreal project folder connected.");
      const check = await fetch(`${API}/api/status`);
      setStatus((await check.json()) as BackendStatus);
    } catch (error) { setSetupMessage(error instanceof Error ? error.message : "Could not configure project."); }
  }

  const backendOnline = Boolean(status?.ok);
  return (
    <main className="shell">
      <aside className="sidebar">
        <div className="brand"><div className="brand-mark"><Sparkles size={20} /></div><div><strong>THE OTHER SIDE</strong><span>AI DEVELOPER</span></div></div>
        <button className={`nav-item ${activeNav === "workspace" ? "active" : ""}`} onClick={() => navigateTo("workspace", "workspace-chat")}><MessageSquare size={17} /> Workspace</button>
        <button className={`nav-item ${activeNav === "project" ? "active" : ""}`} onClick={() => navigateTo("project", "project-setup")}><FolderOpen size={17} /> Project Setup</button>
        <button className={`nav-item ${activeNav === "unreal" ? "active" : ""}`} onClick={() => navigateTo("unreal", "unreal-tools")}><Box size={17} /> Unreal Engine</button>
        <button className={`nav-item ${activeNav === "characters" ? "active" : ""}`} onClick={() => navigateTo("characters", "character-studio")}><WandSparkles size={17} /> Character Studio</button>
        <div className="history-heading"><span>CHAT HISTORY</span><button onClick={() => void newConversation()} title="New chat" aria-label="New chat"><Plus size={16} /></button></div>
        <div className="conversation-list">
          {conversations.map((conversation) => <div className={`conversation-item ${activeConversation === conversation.id ? "selected" : ""}`} key={conversation.id}>
            <button className="conversation-select" onClick={() => void selectConversation(conversation.id)} title={conversation.title}><MessageSquare size={14} /><span>{conversation.title}</span></button>
            <button className="conversation-delete" onClick={() => void deleteConversation(conversation.id)} title="Delete chat" aria-label="Delete chat"><Trash2 size={13} /></button>
          </div>)}
          {conversations.length === 0 && <p className="empty-history">Your saved chats will appear here.</p>}
        </div>
        <div className="sidebar-bottom"><div className="connection"><span className={backendOnline ? "dot" : "dot offline"} /> {backendOnline ? "Python backend online" : "Connecting to backend…"}</div><small>SQLite · Local chat storage</small></div>
      </aside>
      <section className="workspace">
        <header className="topbar"><div><span className="eyebrow">PROJECT WORKSPACE</span><h1>Development assistant</h1></div><div className="mode-switch"><ShieldCheck size={16} /><select value={mode} onChange={(event) => setMode(event.target.value as "approval" | "autonomous")}><option value="approval">Approval mode</option><option value="autonomous">Autonomous mode</option></select></div></header>
        <div className="notice"><ShieldCheck size={17} /><span><strong>{backendOnline ? "Python backend connected." : "Starting local Python backend."}</strong> {backendOnline ? "Your chats are saved locally in a SQLite database and restored when you reopen the app." : "The bundled service should start automatically. Keep the app open while it starts."}</span></div>
        <section className="setup-panel" id="project-setup">
          <div className="setup-title"><strong>Connect your AI workspace</strong><span>{status?.gemini_configured ? "Gemini configured" : "Gemini API key required"} · {status?.project_configured ? "Unreal project connected" : "Project folder required"}</span></div>
          <div className="setup-grid">
            <form onSubmit={saveApiKey} className="setup-form"><label htmlFor="gemini-key">Gemini API key</label><div className="setup-input-row"><input id="gemini-key" type="password" autoComplete="off" value={apiKey} onChange={(event) => setApiKey(event.target.value)} placeholder={status?.gemini_configured ? "Key saved — enter to replace" : "Paste your Gemini API key"} /><button type="submit" disabled={!apiKey.trim()}>Save key</button></div></form>
            <form onSubmit={saveProject} className="setup-form"><label htmlFor="project-path">Unreal project folder</label><div className="setup-input-row"><input id="project-path" value={projectPath} onChange={(event) => setProjectPath(event.target.value)} placeholder="Choose your Unreal project folder" readOnly /><button type="button" onClick={browseProject}>Browse…</button><button type="submit" disabled={!projectPath.trim()}>Connect</button></div></form>
          </div>
          {setupMessage && <p className="setup-message">{setupMessage}</p>}
          <p className="setup-footnote">Your API key and chat database stay in your Windows user configuration folder, not in the repository.</p>
        </section>
        <section className="unreal-panel" id="unreal-tools">
          <div className="unreal-panel-copy">
            <div className="unreal-panel-title"><Box size={18} /><strong>Unreal Engine Editor</strong></div>
            <span className={`unreal-connection ${unrealStatus.connected ? "connected" : "disconnected"}`}>
              <span className="dot" /> {unrealStatus.connected ? `Editor connected · PID ${unrealStatus.pid}` : "Editor not connected"}
            </span>
            <small>{unrealStatus.message}</small>
            <span className={`unreal-connection ${unrealStatus.integration_connected ? "connected" : "disconnected"}`}>
              <span className="dot" /> {unrealStatus.integration_connected ? `AI integration connected · ${unrealStatus.integration_version || "plugin"}` : "AI integration not connected"}
            </span>
            <small>{unrealStatus.integration_message || "Install the custom plugin and configure its local bridge."}</small>
            {unrealStatus.integration_capabilities?.length ? <small>Capabilities: {unrealStatus.integration_capabilities.join(", ")}</small> : null}
          </div>
          <div className="mcp-discovery">
            <button className="launch-editor-button secondary" onClick={() => void discoverUnrealMcpTools()} disabled={!backendOnline || checkingMcp}>
              <Code2 size={15} /> {checkingMcp ? "Discovering tools…" : "Discover Unreal MCP tools"}
            </button>
            <small>{mcpMessage}</small>
            {mcpTools.length > 0 && <small>Available tools: {mcpTools.join(", ")}</small>}
          </div>
          <div className="unreal-panel-actions">
            <button className="launch-editor-button secondary" onClick={() => void installUnrealBridgePlugin()} disabled={!backendOnline || !status?.project_configured}>Install AI plugin</button>
            <button className="launch-editor-button secondary" onClick={() => void configureUnrealBridge()} disabled={!backendOnline || !status?.project_configured}>
              <ShieldCheck size={15} /> Configure AI bridge
            </button>
            <button className="launch-editor-button" onClick={() => void launchUnrealEditor()} disabled={!backendOnline || !status?.project_configured || launchingEditor || unrealStatus.connected}>
              <Play size={15} /> {unrealStatus.connected ? "Editor is open" : launchingEditor ? "Launching…" : "Launch Unreal Editor"}
            </button>
          </div>
        </section>
        <section className="character-studio" id="character-studio">
          <div className="character-studio-heading"><div className="character-studio-icon"><UserRound size={19} /></div><div><strong>Character Studio</strong><span>Free-first human creation · Blender processing · Unreal-ready export</span></div><button type="button" className="studio-refresh" onClick={() => void refreshCharacterStatus()}>Refresh tools</button></div>
          <div className="character-tools-grid">
            <div className={`character-tool ${characterStatus?.makehuman.available ? "available" : ""}`}><span className="tool-indicator" /><div><strong>MakeHuman</strong><small>{characterStatus?.makehuman.running ? "Running · PID " + (characterStatus.makehuman.pid ?? "—") : characterStatus?.makehuman.available ? "Installed · ready to launch" : "Not detected · optional install"}</small></div><button type="button" className="launch-editor-button secondary" onClick={() => void launchCharacterTool("makehuman")} disabled={!backendOnline || !characterStatus?.makehuman.available || characterBusy || Boolean(characterStatus?.makehuman.running)}>{characterStatus?.makehuman.running ? "MakeHuman is open" : "Open MakeHuman"}</button></div>
            <div className={`character-tool ${characterStatus?.blender.available ? "available" : ""}`}><span className="tool-indicator" /><div><strong>Blender</strong><small>{characterStatus?.blender.running ? "Running · PID " + (characterStatus.blender.pid ?? "—") : characterStatus?.blender.available ? "Installed · mesh processing ready" : "Not detected · required for processing"}</small></div><button type="button" className="launch-editor-button secondary" onClick={() => void launchCharacterTool("blender")} disabled={!backendOnline || !characterStatus?.blender.available || characterBusy || Boolean(characterStatus?.blender.running)}>{characterStatus?.blender.running ? "Blender is open" : "Open Blender"}</button></div>
          </div>
          <div className="character-workflow"><div className="character-workflow-title"><WandSparkles size={16} /><strong>AI Character Creator</strong></div><p>Describe an original character. Gemini creates a visual specification and Blender builds a stylized humanoid starter mesh with a basic skeleton.</p><textarea className="character-prompt" value={characterPrompt} onChange={(event) => setCharacterPrompt(event.target.value)} placeholder="Example: An athletic young student with warm brown skin, short curly black hair, a forest-green hoodie, dark jeans and white sneakers." rows={3} /><div className="character-file-row"><button type="button" className="launch-editor-button" onClick={() => void createCharacter()} disabled={!backendOnline || !characterStatus?.blender.available || !characterPrompt.trim() || creatingCharacter}>{creatingCharacter ? "Creating…" : "Generate character"}</button></div>{createdCharacter && <div className="character-result"><div><CheckCircle2 size={16} /><strong>{createdCharacter.name} exported</strong><span>Basic skeleton included</span></div><code>{createdCharacter.output}</code><small>{createdCharacter.output_bytes.toLocaleString()} bytes · {createdCharacter.message}</small></div>}</div>
          <div className="character-workflow"><div className="character-workflow-title"><WandSparkles size={16} /><strong>Prepare a character mesh</strong></div><p>MakeHuman can create an adjustable human base. Export the character as FBX or GLB, then select it below for Blender normalization.</p>
            <div className="character-file-row"><input aria-label="Selected character mesh" value={characterFile} readOnly placeholder="Choose an FBX, GLB, OBJ, DAE, STL or PLY file" /><button type="button" className="launch-editor-button secondary" onClick={() => void chooseCharacterFile()}>Browse mesh…</button><select value={characterFormat} onChange={(event) => setCharacterFormat(event.target.value as "fbx" | "glb")} aria-label="Export format"><option value="fbx">FBX for Unreal</option><option value="glb">GLB</option></select><button type="button" className="launch-editor-button" onClick={() => void processCharacter()} disabled={!backendOnline || !characterStatus?.blender.available || !characterFile || characterBusy}>{characterBusy ? "Processing…" : "Process mesh"}</button></div>
            {characterMessage && <p className="character-feedback">{characterMessage}</p>}
            {characterResult && <div className="character-result"><div><CheckCircle2 size={16} /><strong>Export created</strong><span>{characterResult.rigged ? "Existing armature detected and preserved" : "No armature detected — rigging still required"}</span></div><code>{characterResult.output}</code><small>{characterResult.output_bytes.toLocaleString()} bytes · {characterResult.report?.objects?.length || 0} mesh object(s) · {characterResult.report?.armatures?.length || 0} armature(s)</small>{characterResult.report?.warnings?.map((warning) => <small key={warning}>{warning}</small>)}</div>}
          </div>
          <div className="character-limitations"><strong>Pipeline boundaries</strong><span>Text-to-3D human generation, automatic skinning/rig creation, animation authoring and one-click Unreal skeletal-mesh import are not yet supported. This stage preserves an existing armature and exports a validated mesh; it does not pretend those later stages happened.</span></div>
        </section>
        <section className="chat" id="workspace-chat">
          <div className="chat-heading"><div className="assistant-avatar"><Bot size={21} /></div><div><strong>AI development chat</strong><span>Gemini-powered · Unreal project inspection</span></div><span className="status-pill"><span className={backendOnline ? "dot" : "dot offline"} /> {backendOnline ? "Backend online" : "Backend offline"}</span></div>
          <div className="messages">{messages.length === 0 && <article className="message assistant"><div className="message-avatar"><Bot size={16} /></div><p>Welcome! Start a new conversation and I’ll help you develop THE OTHER SIDE. Your messages will be saved automatically.</p></article>}{messages.map((message, index) => <article className={`message ${message.role}`} key={message.created_at || index}><div className="message-avatar">{message.role === "assistant" ? <Bot size={16} /> : "You"}</div><div className="message-content"><p>{message.text}</p>{message.role === "assistant" && <button className="copy-message-button" type="button" onClick={() => void copyAssistantMessage(message.text, index)} aria-label={copiedMessage === index ? "Response copied" : "Copy response"} title={copiedMessage === index ? "Copied!" : "Copy response"}>{copiedMessage === index ? <Check size={14} /> : <Copy size={14} />}<span>{copiedMessage === index ? "Copied" : "Copy"}</span></button>}</div></article>)}{busy && <article className="message assistant"><div className="message-avatar"><Bot size={16} /></div><p>Thinking…</p></article>}</div>
          <form className="composer" onSubmit={sendMessage}><textarea value={prompt} onChange={(event) => setPrompt(event.target.value)} placeholder={backendOnline ? "Ask about your Unreal project…" : "Waiting for local backend…"} rows={2} disabled={!backendOnline || busy} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); event.currentTarget.form?.requestSubmit(); } }} /><button type="submit" aria-label="Send message" disabled={!prompt.trim() || !backendOnline || busy}>{busy ? "…" : <Send size={18} />}</button></form>
          <p className="composer-hint">Enter to send · Shift + Enter for a new line · Saved automatically to this PC</p>
        </section>
        <footer className="footer"><span><CheckCircle2 size={14} /> {backendOnline ? "Local service ready" : "Waiting for service"}</span><span><CircleHelp size={14} /> Approval mode is the default</span><span><Code2 size={14} /> Built for Unreal Engine 5.8</span></footer>
      </section>
    </main>
  );
}
