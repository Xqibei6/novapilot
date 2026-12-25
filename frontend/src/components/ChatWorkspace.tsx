import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  BarChart3,
  CloudSun,
  Database,
  FileText,
  Globe,
  Loader2,
  Paperclip,
  Send,
  Settings2,
  Sparkles,
  Square,
  X,
} from 'lucide-react';
import type { AttachmentItem, ChatMessage, SystemConfig } from '../types';
import { MessageBubble } from './MessageBubble';

interface ChatWorkspaceProps {
  loadingSession: boolean;
  title: string;
  messages: ChatMessage[];
  attachments: AttachmentItem[];
  isStreaming: boolean;
  uploadingFiles: boolean;
  systemConfig: SystemConfig | null;
  onSendMessage: (query: string) => Promise<void>;
  onStopStreaming: () => void;
  onUploadFiles: (files: File[]) => Promise<void>;
  onDeleteAttachment: (attachmentId: string) => Promise<void>;
  onOpenSettings: () => void;
}

const QUICK_PROMPTS = [
  {
    icon: Database,
    title: '检索私有知识库',
    desc: '优先从本地 FAISS + BM25 知识库精准召回',
    prompt: '请先检索我本地的知识库，总结里面的核心内容并注明来源。',
  },
  {
    icon: BarChart3,
    title: 'Python 数据分析与绘图',
    desc: '在本机 Python 子进程中计算并生成图表',
    prompt: '请只用 numpy 和 matplotlib 生成 200 个正态分布样本，计算均值和标准差，绘制直方图并叠加拟合正态分布曲线。',
  },
  {
    icon: Globe,
    title: '联网搜索最新资讯',
    desc: '结合互联网搜索引擎补充最新动态',
    prompt: '帮我联网搜索一下 LangGraph 的最新核心特性和典型应用场景。',
  },
  {
    icon: CloudSun,
    title: '时间与实时天气',
    desc: '多工具协同调用示例',
    prompt: '告诉我今天是几月几号星期几，顺便查一下北京和上海今天的天气预报。',
  },
];

export function ChatWorkspace({
  loadingSession,
  title,
  messages,
  attachments,
  isStreaming,
  uploadingFiles,
  systemConfig,
  onSendMessage,
  onStopStreaming,
  onUploadFiles,
  onDeleteAttachment,
  onOpenSettings,
}: ChatWorkspaceProps) {
  const [input, setInput] = useState('');
  const [isDragging, setIsDragging] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const busy = uploadingFiles || isStreaming || loadingSession || !systemConfig;

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const handleSubmit = async () => {
    const trimmed = input.trim();
    if (!trimmed || busy) return;
    setInput('');
    await onSendMessage(trimmed);
  };

  const handleFilePick = async (fileList: FileList | null) => {
    if (busy || !fileList || fileList.length === 0) return;
    await onUploadFiles(Array.from(fileList));
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  return (
    <div
      className="flex-1 min-w-0 flex flex-col h-screen bg-slate-50 relative"
      onDragOver={(e) => {
        e.preventDefault();
        setIsDragging(!busy);
      }}
      onDragLeave={() => setIsDragging(false)}
      onDrop={(e) => {
        e.preventDefault();
        setIsDragging(false);
        void handleFilePick(e.dataTransfer.files);
      }}
    >
      {/* Top Header */}
      <header className="h-14 px-6 bg-white/90 backdrop-blur border-b border-slate-200 flex items-center justify-between shrink-0">
        <div className="flex items-center gap-2.5 min-w-0">
          <h1 className="font-semibold text-slate-800 truncate">{title || '新对话'}</h1>
          {attachments.length > 0 && (
            <span className="text-xs px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 font-medium shrink-0">
              {attachments.length} 个会话附件
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={onOpenSettings}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-medium text-slate-600 transition-colors"
        >
          <Settings2 className="w-3.5 h-3.5" />
          参数与工具
        </button>
      </header>

      {/* API Key Notice Banner */}
      {systemConfig && !systemConfig.llm_configured && (
        <div className="mx-6 mt-3 px-4 py-2.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-xs flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0 text-amber-600" />
          <span>
            检测到尚未配置 <code className="font-mono font-semibold">LLM_API_KEY</code>：请复制项目根目录的{' '}
            <code className="font-mono">.env.example</code> 为 <code className="font-mono">.env</code>，填入你的
            OpenAI 兼容 API Key（如硅基流动 / DeepSeek / 通义千问）后重启后端服务。
          </span>
        </div>
      )}

      {/* Message List */}
      <div className="flex-1 overflow-y-auto px-6 py-6">
        <div className="max-w-4xl mx-auto space-y-5">
          {loadingSession || !systemConfig ? (
            <div role="status" className="text-center py-10 text-sm text-slate-500">
              {loadingSession ? '正在加载会话…' : '正在连接后端，连接失败时每 3 秒自动重试…'}
            </div>
          ) : messages.length === 0 ? (
            <div className="pt-10 pb-6 text-center">
              <div className="w-14 h-14 mx-auto rounded-2xl bg-gradient-to-br from-indigo-600 to-violet-600 text-white flex items-center justify-center shadow-md mb-4">
                <Sparkles className="w-7 h-7" />
              </div>
              <h2 className="text-xl font-semibold text-slate-900">你好，我是 NovaPilot 私人 AI 助理</h2>
              <p className="text-sm text-slate-500 mt-1.5 max-w-lg mx-auto">
                基于 LangGraph 原生 Tool Calling 与混合 RAG 引擎，我可以自主检索你的本地知识库、联网查证、阅读文档或运行 Python 分析数据并画图。
              </p>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mt-8 text-left">
                {QUICK_PROMPTS.map((item) => {
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.title}
                      type="button"
                      onClick={() => setInput(item.prompt)}
                      className="p-4 rounded-2xl bg-white border border-slate-200/90 hover:border-indigo-300 hover:shadow-sm transition-all group"
                    >
                      <div className="flex items-center gap-2 text-sm font-semibold text-slate-800 group-hover:text-indigo-700">
                        <Icon className="w-4 h-4 text-indigo-600" />
                        {item.title}
                      </div>
                      <div className="text-xs text-slate-500 mt-1">{item.desc}</div>
                    </button>
                  );
                })}
              </div>
            </div>
          ) : (
            messages.map((msg) => <MessageBubble key={msg.id} message={msg} />)
          )}
          <div ref={bottomRef} />
        </div>
      </div>

      {/* Composer Area */}
      <div className="px-6 pb-5 pt-2 bg-gradient-to-t from-slate-50 via-slate-50 to-transparent shrink-0">
        <div className="max-w-4xl mx-auto">
          {/* Attached Files Strip */}
          {attachments.length > 0 && (
            <div className="flex flex-wrap gap-2 mb-2">
              {attachments.map((att) => (
                <div
                  key={att.id}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white border border-slate-200 text-xs text-slate-700 shadow-2xs"
                >
                  <FileText className="w-3.5 h-3.5 text-indigo-600" />
                  <span className="max-w-[180px] truncate font-medium">{att.filename}</span>
                  <span className="text-slate-400">({att.char_count} 字)</span>
                  <button
                    type="button"
                    onClick={() => void onDeleteAttachment(att.id)}
                    className="text-slate-400 hover:text-rose-500 ml-0.5"
                    title="移除附件"
                    disabled={busy}
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}

          <div className="rounded-2xl bg-white border border-slate-300/90 focus-within:border-indigo-500 focus-within:ring-2 focus-within:ring-indigo-100 shadow-sm transition-all p-2.5">
            <textarea
              rows={2}
              disabled={loadingSession}
              maxLength={12000}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  void handleSubmit();
                }
              }}
              placeholder="输入你的问题…（支持拖拽 PDF / Word / CSV / Excel / TXT / 代码文件到此处，Enter 发送，Shift+Enter 换行）"
              className="w-full resize-none bg-transparent px-2 py-1 text-sm text-slate-800 placeholder:text-slate-400 focus:outline-none max-h-44"
            />
            <div className="flex items-center justify-between pt-1.5 border-t border-slate-100 mt-1">
              <div className="flex items-center gap-2">
                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  className="hidden"
                  accept=".txt,.md,.pdf,.docx,.csv,.xlsx,.xls,.json,.py,.js,.ts,.yaml,.yml,.log"
                  onChange={(e) => void handleFilePick(e.target.files)}
                />
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => fileInputRef.current?.click()}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium text-slate-600 hover:bg-slate-100 transition-colors disabled:opacity-50"
                >
                  {uploadingFiles ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin text-indigo-600" />
                  ) : (
                    <Paperclip className="w-3.5 h-3.5" />
                  )}
                  {uploadingFiles ? '解析上传中…' : '上传附件'}
                </button>
                <span className="text-[11px] text-slate-400 hidden sm:inline">
                  表格附件可直接交由 Python 代码解释器分析绘图
                </span>
              </div>

              {isStreaming ? (
                <button
                  type="button"
                  onClick={onStopStreaming}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-rose-600 hover:bg-rose-700 text-white text-xs font-medium transition-colors"
                >
                  <Square className="w-3 h-3 fill-current" />
                  停止生成
                </button>
              ) : (
                <button
                  type="button"
                  disabled={busy || !input.trim()}
                  onClick={() => void handleSubmit()}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:bg-slate-200 disabled:text-slate-400 text-white text-xs font-medium transition-colors"
                >
                  <Send className="w-3.5 h-3.5" />
                  发送
                </button>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Drag Overlay */}
      {isDragging && (
        <div className="absolute inset-0 z-40 bg-indigo-600/10 backdrop-blur-[2px] border-2 border-dashed border-indigo-500 m-3 rounded-2xl flex items-center justify-center pointer-events-none">
          <div className="bg-white px-6 py-4 rounded-2xl shadow-lg text-sm font-medium text-indigo-700 flex items-center gap-2">
            <Paperclip className="w-5 h-5" />
            松开鼠标即可上传附件到当前会话
          </div>
        </div>
      )}
    </div>
  );
}
