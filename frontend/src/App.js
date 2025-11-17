      import React, { useEffect, useRef, useState } from "react";

      function App() {
        const [messages, setMessages] = useState(() => JSON.parse(localStorage.getItem("chatMessages") || "[]"));
        const [input, setInput] = useState("");
        const [loading, setLoading] = useState(false);
        const [documentInfo, setDocumentInfo] = useState(null);
        const [sessionId, setSessionId] = useState(() => localStorage.getItem("chatSessionId") || "");
        const [uploading, setUploading] = useState(false);
        const [chatHistory, setChatHistory] = useState(() => JSON.parse(localStorage.getItem("chatHistory") || "[]"));

        const chatAbortRef = useRef(null);
        const uploadAbortRef = useRef(null);
        const fileInputRef = useRef(null);
        const listRef = useRef(null);

        useEffect(() => {
          localStorage.setItem("chatMessages", JSON.stringify(messages));
          if (sessionId) {
            const firstUserMsg = messages.find((m) => m.sender === "user");
            const title = firstUserMsg ? `${firstUserMsg.text.slice(0, 50)}...` : "New Chat";
            setChatHistory((prev) => {
              const filtered = prev.filter((h) => h.sessionId !== sessionId);
              const updated = [
                { sessionId, title, timestamp: Date.now(), messageCount: messages.length },
                ...filtered,
              ].slice(0, 20);
              localStorage.setItem("chatHistory", JSON.stringify(updated));
              return updated;
            });
          }
        }, [messages, sessionId]);

        useEffect(() => {
          if (sessionId) localStorage.setItem("chatSessionId", sessionId);
        }, [sessionId]);

        useEffect(() => {
          const url = sessionId
            ? `http://127.0.0.1:8000/documents?session_id=${sessionId}`
            : "http://127.0.0.1:8000/documents";
          fetch(url)
            .then((r) => r.json())
            .then((d) => setDocumentInfo(d))
            .catch(() => {});
        }, [sessionId]);

        useEffect(() => {
          if (listRef.current) {
            requestAnimationFrame(() => {
              if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight;
            });
          }
        }, [messages, loading]);

        const isGreeting = (text) => {
          if (!text) return false;
          const t = text.trim().toLowerCase();
          const simple = [
            "hi",
            "hello",
            "hey",
            "hii",
            "hola",
            "namaste",
            "good morning",
            "good afternoon",
            "good evening",
          ];
          if (simple.includes(t)) return true;
          return /^(hi|hello|hey)\b|\bgood (morning|afternoon|evening)\b/.test(t);
        };

        const sendMessage = async (messageText) => {
          const textToSend = (typeof messageText === "string" ? messageText : input) || input;
          if (!textToSend.trim()) return;
          setMessages((prev) => [...prev, { sender: "user", text: textToSend }]);
          setInput("");

          if (isGreeting(textToSend)) {
            const suggestionItems = [
              { label: "Upload PDF(s)", action: "upload" },
              { label: "How do I use this app?", action: "message", message: "How do I use this app?" },
              { label: "Summarize my document", action: "message", message: "Summarize my document." },
              { label: "Find mentions of a topic", action: "message", message: "Find mentions of cybersecurity in my PDFs." },
            ];
            setMessages((prev) => [
              ...prev,
              {
                sender: "bot",
                text:
                  "Hello! I’m your PDF assistant. You can upload one or more PDFs with the + button, then ask anything about them. Here are a few suggestions:",
                suggestions: suggestionItems,
              },
            ]);
            return;
          }

          setLoading(true);
          try {
            const controller = new AbortController();
            chatAbortRef.current = controller;
            const form = new FormData();
            form.append("message", textToSend);
            form.append("session_id", sessionId);
            form.append("use_kb", "true");
            form.append("show_pages", "true");
            const resp = await fetch("http://127.0.0.1:8000/chat", {
              method: "POST",
              body: form,
              signal: controller.signal,
            });
            const data = await resp.json();
            if (data.session_id && !sessionId) setSessionId(data.session_id);
            setMessages((prev) => [
              ...prev,
              { sender: "bot", text: data.reply, sources: data.sources || [] },
            ]);
          } catch (err) {
            setMessages((prev) => [
              ...prev,
              { sender: "bot", text: err?.name === "AbortError" ? "Stopped." : "Error: Could not connect to server." },
            ]);
          }
          setLoading(false);
          chatAbortRef.current = null;
        };

        const uploadFiles = async (filesToSend) => {
          if (!filesToSend || filesToSend.length === 0) return;
          setUploading(true);
          try {
            const controller = new AbortController();
            uploadAbortRef.current = controller;
            const form = new FormData();
            filesToSend.forEach((f) => form.append("files", f));
            if (sessionId) form.append("session_id", sessionId);
            const res = await fetch("http://127.0.0.1:8000/upload", {
              method: "POST",
              body: form,
              signal: controller.signal,
            });
            const data = await res.json();
            if (data.session_id && !sessionId) setSessionId(data.session_id);
            setMessages((prev) => [
              ...prev,
              { sender: "bot", text: `Uploaded ${data.uploaded} file(s). Indexed ${data.chunks_total} chunks.` },
            ]);
            const url = (data.session_id || sessionId)
              ? `http://127.0.0.1:8000/documents?session_id=${data.session_id || sessionId}`
              : "http://127.0.0.1:8000/documents";
            fetch(url)
              .then((r) => r.json())
              .then((d) => setDocumentInfo(d));
          } catch (err) {
            setMessages((prev) => [
              ...prev,
              { sender: "bot", text: err?.name === "AbortError" ? "Upload stopped." : "File upload failed." },
            ]);
          }
          setUploading(false);
          uploadAbortRef.current = null;
        };

        const stopCurrent = () => {
          if (loading && chatAbortRef.current) try {
            chatAbortRef.current.abort();
          } catch {}
          if (uploading && uploadAbortRef.current) try {
            uploadAbortRef.current.abort();
          } catch {}
        };

        const newChat = () => {
          setMessages([]);
          setSessionId("");
          setDocumentInfo(null);
          setInput("");
          localStorage.removeItem("chatMessages");
          localStorage.removeItem("chatSessionId");
        };

        const loadChat = (session) => {
          setSessionId(session.sessionId);
          fetch(`http://127.0.0.1:8000/conversation/${session.sessionId}`)
            .then((res) => res.json())
            .then((data) => {
              if (data.messages && data.messages.length > 0) {
                const formatted = data.messages.map((m) => ({
                  sender: m.role === "user" ? "user" : "bot",
                  text: m.content,
                  sources: m.sources || [],
                }));
                setMessages(formatted);
              }
            })
            .catch(() => newChat());
        };

        return (
          <div className="min-h-screen w-full bg-gradient-to-b from-[#0b1220] via-[#0b1020] to-[#0a0f1a] text-white">
            <header className="fixed top-0 left-0 right-0 z-10 px-4 md:px-6 py-4 md:py-5 border-b border-indigo-500/20 bg-[#0b1325]">
              <div className="w-full flex items-center justify-between">
                <div className="flex items-center gap-4">
                  <img src="/brand-logo.png" alt="AI Chatbot" className="h-12 w-12 rounded-xl object-cover shadow-lg border border-indigo-500/40" />
                  <div>
                    <div className="text-xl md:text-2xl font-extrabold leading-tight">Chat with AI</div>
                    <div className="text-sm md:text-base text-slate-300">PDF Knowledge Assistant</div>
                  </div>
                </div>
                <div className="ml-auto flex items-center gap-2">
                  {sessionId && (
                    <span className="text-[10px] md:text-xs px-2 py-1 rounded bg-indigo-600/20 border border-indigo-600/30">
                      Session: {sessionId.slice(0, 8)}…
                    </span>
                  )}
                  <input
                    ref={fileInputRef}
                    type="file"
                    multiple
                    accept=".pdf,.txt,.md,.docx"
                    onChange={(e) => {
                      const files = Array.from(e.target.files || []);
                      if (files.length) uploadFiles(files);
                      e.target.value = "";
                    }}
                    style={{ display: "none" }}
                  />
                </div>
              </div>
            </header>

            <div className="pt-24 px-0">
              <div className="w-full grid grid-cols-[24rem_1fr] gap-6 min-h-[calc(100vh-96px)]">
                <aside className="bg-[#0f172a] border border-indigo-500/20 rounded-r-xl h-[calc(100vh-96px)] sticky top-24 p-4 flex flex-col overflow-hidden">
                  <button
                    onClick={newChat}
                    className="w-full py-2 px-4 rounded-lg bg-gradient-to-br from-indigo-600 to-cyan-500 text-white font-semibold hover:scale-[1.02] transition"
                  >
                    + New Chat
                  </button>
                  <div className="flex-1 overflow-y-auto mt-4 pr-1">
                    <div className="text-xs text-slate-400 mb-2 font-semibold uppercase">Recent Chats</div>
                    {chatHistory.length === 0 ? (
                      <div className="text-sm text-slate-500 text-center py-8">No chat history</div>
                    ) : (
                      chatHistory.map((chat, idx) => (
                        <button
                          key={idx}
                          onClick={() => loadChat(chat)}
                          className={`w-full text-left p-3 mb-2 rounded-lg transition ${
                            chat.sessionId === sessionId
                              ? "bg-indigo-600/30 border border-indigo-500/40"
                              : "bg-[#1e293b] hover:bg-[#334155] border border-transparent"
                          }`}
                        >
                          <div className="text-sm font-medium text-slate-200 truncate">{chat.title}</div>
                          <div className="text-xs text-slate-400 mt-1">
                            {new Date(chat.timestamp).toLocaleDateString()} · {chat.messageCount} msgs
                          </div>
                        </button>
                      ))
                    )}
                  </div>
                </aside>

                <section className="flex flex-col min-h-0 pr-6 md:pr-8">
                  <main
                    className="chat-window flex-1 overflow-y-auto min-h-0 p-4 md:p-6"
                    ref={listRef}
                  >
                    {messages.length === 0 && !loading && (
                      <div className="max-w-2xl mx-auto text-center py-12">
                        <img src="/brand-logo.png" alt="Logo" className="mx-auto mb-4 h-16 w-16 md:h-20 md:w-20 rounded-xl object-cover shadow-lg border border-indigo-500/40" />
                        <h2 className="text-3xl md:text-5xl font-extrabold tracking-tight mb-3 bg-gradient-to-r from-indigo-400 to-cyan-400 bg-clip-text text-transparent">
                          Welcome to AI Chatbot
                        </h2>
                        <p className="text-base md:text-xl text-slate-200/95 mb-6">
                          Upload your PDFs and ask anything. Get crisp, factual answers with page citations.
                        </p>
                        {documentInfo && documentInfo.sample_questions && documentInfo.sample_questions.length > 0 && (
                          <div className="grid gap-2">
                            {documentInfo.sample_questions.map((q, i) => (
                              <button
                                key={i}
                                className="px-4 py-2 rounded-lg bg-[#0f172a] border border-indigo-500/20 hover:border-cyan-400/40 text-sm text-left"
                                onClick={() => sendMessage(q)}
                              >
                                💡 {q}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    )}

                    {messages.map((msg, idx) => (
                      <div key={idx} className={`row ${msg.sender === "user" ? "right" : "left"}`}>
                        <div className={`bubble ${msg.sender}`}>
                          <div className="sender">{msg.sender === "user" ? "You" : "Bot"}</div>
                          <div className="text">{msg.text}</div>
                          {msg.sender === "bot" && msg.sources && msg.sources.length > 0 && (() => {
                            const uniquePages = Array.from(new Set(
                              msg.sources
                                .map((s) => {
                                  try {
                                    const p = typeof s.page === "string" ? parseInt(s.page, 10) : s.page;
                                    return isNaN(p) ? s.page : p;
                                  } catch {
                                    return s.page;
                                  }
                                })
                                .filter((p) => p !== undefined && p !== null)
                            ))
                              .sort((a, b) => (typeof a === "number" && typeof b === "number" ? a - b : 0));
                            return (
                              <div className="mt-4 text-xs text-slate-300">
                                <div className="font-semibold text-slate-200">Sources (pages):</div>
                                <div className="opacity-80">{uniquePages.join(", ")}</div>
                              </div>
                            );
                          })()}
                          {msg.sender === "bot" && Array.isArray(msg.suggestions) && msg.suggestions.length > 0 && (
                            <div className="mt-3 flex flex-wrap gap-2">
                              {msg.suggestions.map((s, i) => (
                                <button
                                  key={i}
                                  className="px-3 py-1.5 rounded-lg bg-[#0f172a] border border-indigo-500/20 hover:border-cyan-400/40 text-xs"
                                  onClick={() => {
                                    if (s.action === "upload") {
                                      if (fileInputRef.current) fileInputRef.current.click();
                                    } else if (s.action === "message" && s.message) {
                                      sendMessage(s.message);
                                    }
                                  }}
                                >
                                  {s.label}
                                </button>
                              ))}
                            </div>
                          )}
                        </div>
                      </div>
                    ))}

                    {loading && (
                      <div className="row left">
                        <div className="bubble bot loading-bubble">
                          <div className="typing-indicator">
                            <span></span>
                            <span></span>
                            <span></span>
                          </div>
                        </div>
                      </div>
                    )}
                  </main>

                  <footer className="composer">
                    <button
                      onClick={() => fileInputRef.current && fileInputRef.current.click()}
                      disabled={uploading}
                      className={`h-11 w-11 rounded-xl text-xl font-bold shadow-md transition flex items-center justify-center flex-shrink-0 ${
                        uploading
                          ? "opacity-60 cursor-not-allowed bg-indigo-700/40 text-slate-200"
                          : "bg-gradient-to-br from-indigo-600 to-cyan-500 text-white hover:scale-[1.05]"
                      }`}
                      title="Upload PDFs"
                    >
                      {uploading ? "⏳" : "+"}
                    </button>
                    <textarea
                      value={input}
                      onChange={(e) => setInput(e.target.value)}
                      placeholder="Type your question... (Shift+Enter for newline)"
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey) {
                          e.preventDefault();
                          sendMessage();
                        }
                      }}
                    />
                    <button
                      onClick={loading || uploading ? stopCurrent : sendMessage}
                      disabled={!loading && !uploading && !input.trim()}
                      className="send-btn"
                    >
                      {loading || uploading ? (
                        <span>⏹ Stop</span>
                      ) : (
                        <span>
                          <span className="send-icon">➤</span> Send
                        </span>
                      )}
                    </button>
                  </footer>
                </section>
              </div>
            </div>
          </div>
        );
      }

      export default App;
 
