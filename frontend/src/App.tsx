import { useEffect, useRef, useState } from 'react';
import { api, streamChat } from './api/client';
import { ChatWorkspace } from './components/ChatWorkspace';
import { KnowledgeManager } from './components/KnowledgeManager';
import { SettingsDrawer } from './components/SettingsDrawer';
import { Sidebar } from './components/Sidebar';
import type {
  AttachmentItem,
  ChatMessage,
  ChatSettings,
  SessionSummary,
  SystemConfig,
} from './types';

const DEFAULT_SYSTEM_PROMPT =
  '你是 NovaPilot，一名专业、严谨、善于使用工具和本地知识库解决问题的私人 AI 助理。请默认使用清晰规范的中文回复。';

export default function App() {
  const [activeTab, setActiveTab] = useState<'chat' | 'kb'>('chat');
  const [systemConfig, setSystemConfig] = useState<SystemConfig | null>(null);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [sessionTitle, setSessionTitle] = useState('新对话');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [attachments, setAttachments] = useState<AttachmentItem[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [uploadingFiles, setUploadingFiles] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const [settings, setSettings] = useState<ChatSettings>({
    system_prompt: DEFAULT_SYSTEM_PROMPT,
    history_turns: 8,
    temperature: 0.5,
    max_tokens: 2048,
    enabled_tools: [
      'search_knowledge_base',
      'web_search',
      'code_interpreter',
      'get_weather',
      'get_current_time',
      'read_session_file',
    ],
  });

  const abortRef = useRef<AbortController | null>(null);

  const navigation = useRef(0);
  const listRequest = useRef(0);
  const [loadingSession, setLoadingSession] = useState(false);
  const [notice, setNotice] = useState('');

  const refreshSessions = async () => {
    const request = ++listRequest.current;
    try {
      const list = await api.listSessions();
      if (request === listRequest.current) setSessions(list);
    } catch {
      if (request === listRequest.current) setNotice('会话列表读取失败，请检查后端连接。');
    }
  };

  useEffect(() => {
    let disposed = false;
    let timer: number | undefined;
    const connect = async () => {
      try {
        const cfg = await api.getSystemConfig();
        if (disposed) return;
        setSystemConfig(cfg);
        setSettings((prev) => ({
          ...prev,
          temperature: cfg.default_temperature,
          max_tokens: cfg.default_max_tokens,
          enabled_tools: cfg.tools.filter((t) => t.default_enabled).map((t) => t.name),
        }));
        await refreshSessions();
      } catch {
        if (!disposed) timer = window.setTimeout(connect, 3000);
      }
    };
    void connect();
    return () => {
      disposed = true;
      window.clearTimeout(timer);
    };
  }, []);

  const leaveSession = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setIsStreaming(false);
    setLoadingSession(false);
    setUploadingFiles(false);
    setNotice('');
    setMessages([]);
    setAttachments([]);
    setActiveSessionId(null);
    setSessionTitle('新对话');
    return ++navigation.current;
  };

  const handleSelectSession = async (id: string) => {
    const ticket = leaveSession();
    setLoadingSession(true);
    try {
      const detail = await api.getSession(id);
      if (ticket !== navigation.current) return;
      setActiveSessionId(detail.id);
      setSessionTitle(detail.title);
      setMessages(detail.messages);
      setAttachments(detail.attachments);
      setSettings((prev) => ({ ...prev, system_prompt: detail.system_prompt }));
    } catch (err) {
      if (ticket === navigation.current) setNotice((err as Error).message);
      await refreshSessions();
    } finally {
      if (ticket === navigation.current) setLoadingSession(false);
    }
  };

  const handleNewSession = () => {
    leaveSession();
    setSettings((prev) => ({ ...prev, system_prompt: DEFAULT_SYSTEM_PROMPT }));
  };

  const handleRenameSession = async (id: string, title: string) => {
    const ticket = navigation.current;
    try {
      await api.renameSession(id, title);
      if (ticket === navigation.current && id === activeSessionId) setSessionTitle(title);
      await refreshSessions();
    } catch (err) {
      setNotice((err as Error).message);
    }
  };

  const handleDeleteSession = async (id: string) => {
    if (!window.confirm('确定删除此会话及其全部消息、附件和图表吗？')) return;
    const ticket = navigation.current;
    try {
      await api.deleteSession(id);
      if (ticket === navigation.current && id === activeSessionId) handleNewSession();
      await refreshSessions();
    } catch (err) {
      setNotice((err as Error).message);
    }
  };

  const handleUploadFiles = async (files: File[]) => {
    if (uploadingFiles || isStreaming || loadingSession) return;
    const ticket = navigation.current;
    let sid = activeSessionId;
    setUploadingFiles(true);
    setNotice('');
    try {
      if (!sid) {
        const created = await api.createSession('新对话', settings.system_prompt);
        if (ticket !== navigation.current) return;
        sid = created.id;
        setActiveSessionId(created.id);
        setSessionTitle(created.title);
      }
      const failures: string[] = [];
      for (const file of files) {
        try {
          await api.uploadAttachments(sid, [file]);
        } catch (err) {
          failures.push(file.name + ' 上传失败，' + (err as Error).message);
        }
      }
      const detail = await api.getSession(sid);
      if (ticket === navigation.current) {
        setAttachments(detail.attachments);
        setNotice(failures.join('。'));
      }
    } catch (err) {
      if (ticket === navigation.current) setNotice((err as Error).message);
    } finally {
      if (ticket === navigation.current) setUploadingFiles(false);
      await refreshSessions();
    }
  };

  const handleDeleteAttachment = async (attachmentId: string) => {
    if (!activeSessionId || uploadingFiles || isStreaming) return;
    const ticket = navigation.current;
    setUploadingFiles(true);
    try {
      await api.deleteAttachment(activeSessionId, attachmentId);
      if (ticket === navigation.current) setAttachments((prev) => prev.filter((a) => a.id !== attachmentId));
      await refreshSessions();
    } catch (err) {
      if (ticket === navigation.current) setNotice((err as Error).message);
    } finally {
      if (ticket === navigation.current) setUploadingFiles(false);
    }
  };

  const handleSendMessage = async (query: string) => {
    if (abortRef.current || uploadingFiles || loadingSession || !systemConfig) return;
    setNotice('');
    const tempUserId = `user-${Date.now()}`;
    const tempAssistantId = `assistant-${Date.now()}`;
    const nowIso = new Date().toISOString();

    setMessages((prev) => [
      ...prev,
      {
        id: tempUserId,
        role: 'user',
        content: query,
        tool_traces: [],
        artifacts: [],
        sources: [],
        created_at: nowIso,
      },
      {
        id: tempAssistantId,
        role: 'assistant',
        content: '',
        tool_traces: [],
        artifacts: [],
        sources: [],
        created_at: nowIso,
        isStreaming: true,
      },
    ]);

    setIsStreaming(true);
    const controller = new AbortController();
    abortRef.current = controller;

    const updateAssistant = (updater: (msg: ChatMessage) => ChatMessage) => {
      if (abortRef.current !== controller) return;
      setMessages((prev) => prev.map((m) => (m.id === tempAssistantId ? updater(m) : m)));
    };

    try {
      await streamChat(
        {
          conversation_id: activeSessionId,
          query,
          system_prompt: settings.system_prompt,
          history_turns: settings.history_turns,
          temperature: settings.temperature,
          max_tokens: settings.max_tokens,
          enabled_tools: settings.enabled_tools,
        },
        {
          onSession: (data) => {
            if (abortRef.current !== controller) return;
            setActiveSessionId(data.conversation_id);
            setSessionTitle(data.title);
          },
          onToken: (chunk) => {
            updateAssistant((m) => ({ ...m, content: m.content + chunk }));
          },
          onToolStart: (trace) => {
            updateAssistant((m) => ({ ...m, tool_traces: [...m.tool_traces, trace] }));
          },
          onToolEnd: (data) => {
            updateAssistant((m) => ({
              ...m,
              tool_traces: m.tool_traces.map((t) =>
                t.call_id === data.call_id
                  ? {
                      ...t,
                      output_preview: data.output_preview,
                      duration_ms: data.duration_ms,
                      status: data.status,
                    }
                  : t,
              ),
            }));
          },
          onArtifacts: (data) => {
            updateAssistant((m) => ({
              ...m,
              artifacts: data.artifacts,
              sources: data.sources,
            }));
          },
          onDone: (data) => {
            if (abortRef.current !== controller) return;
            updateAssistant((m) => ({
              ...m,
              id: data.message_id || m.id,
              isStreaming: false,
            }));
            setActiveSessionId(data.conversation_id);
            setSessionTitle(data.title);
          },
          onError: (msg) => { throw new Error(msg); },
        },
        controller.signal,
      );
    } catch (err) {
      const stopped = controller.signal.aborted;
      const reason = stopped ? '（已手动停止生成）' : '⚠️ ' + (err as Error).message;
      updateAssistant((m) => ({
        ...m,
        content: [m.content, reason].filter(Boolean).join('\n\n'),
        isStreaming: false,
        tool_traces: m.tool_traces.map((t) => t.status === 'running'
          ? { ...t, status: 'error', output_preview: reason } : t),
      }));
    } finally {
      if (abortRef.current === controller) {
        setIsStreaming(false);
        abortRef.current = null;
      }
      await refreshSessions();
    }
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-slate-50">
      {notice && (
        <div role="alert" className="fixed top-3 left-1/2 -translate-x-1/2 z-50 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 p-3 text-sm shadow">
          {notice}<button className="ml-4 font-semibold" onClick={() => setNotice('')}>关闭</button>
        </div>
      )}
      <Sidebar
        activeTab={activeTab}
        onTabChange={setActiveTab}
        sessions={sessions}
        activeSessionId={activeSessionId}
        onSelectSession={(id) => void handleSelectSession(id)}
        onNewSession={handleNewSession}
        onRenameSession={handleRenameSession}
        onDeleteSession={handleDeleteSession}
        systemConfig={systemConfig}
        onOpenSettings={() => setSettingsOpen(true)}
      />

      {activeTab === 'chat' ? (
        <ChatWorkspace
          key={navigation.current}
          loadingSession={loadingSession}
          title={sessionTitle}
          messages={messages}
          attachments={attachments}
          isStreaming={isStreaming}
          uploadingFiles={uploadingFiles}
          systemConfig={systemConfig}
          onSendMessage={handleSendMessage}
          onStopStreaming={() => abortRef.current?.abort()}
          onUploadFiles={handleUploadFiles}
          onDeleteAttachment={handleDeleteAttachment}
          onOpenSettings={() => setSettingsOpen(true)}
        />
      ) : (
        <KnowledgeManager rerankAvailable={systemConfig?.rerank_enabled ?? false}
          modesAvailable={systemConfig?.retrieval_modes?.includes('bm25') ?? false} />
      )}

      <SettingsDrawer
        open={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        settings={settings}
        onChange={setSettings}
        systemConfig={systemConfig}
      />
    </div>
  );
}
