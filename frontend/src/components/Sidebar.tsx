import { useState } from 'react';
import {
  Check,
  Database,
  MessageSquare,
  Pencil,
  Plus,
  Settings2,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import type { SessionSummary, SystemConfig } from '../types';

interface SidebarProps {
  activeTab: 'chat' | 'kb';
  onTabChange: (tab: 'chat' | 'kb') => void;
  sessions: SessionSummary[];
  activeSessionId: string | null;
  onSelectSession: (id: string) => void;
  onNewSession: () => void;
  onRenameSession: (id: string, title: string) => Promise<void>;
  onDeleteSession: (id: string) => Promise<void>;
  systemConfig: SystemConfig | null;
  onOpenSettings: () => void;
}

export function Sidebar({
  activeTab,
  onTabChange,
  sessions,
  activeSessionId,
  onSelectSession,
  onNewSession,
  onRenameSession,
  onDeleteSession,
  systemConfig,
  onOpenSettings,
}: SidebarProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState('');

  const startRename = (s: SessionSummary) => {
    setEditingId(s.id);
    setEditTitle(s.title);
  };

  const commitRename = async (id: string) => {
    const trimmed = editTitle.trim();
    setEditingId(null);
    if (trimmed) {
      await onRenameSession(id, trimmed);
    }
  };

  return (
    <aside className="w-72 shrink-0 h-screen bg-white border-r border-slate-200 flex flex-col">
      {/* Brand */}
      <div className="px-4 py-4 border-b border-slate-100 flex items-center gap-2.5">
        <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-indigo-600 to-violet-600 text-white flex items-center justify-center shadow-sm">
          <Sparkles className="w-5 h-5" />
        </div>
        <div>
          <div className="font-semibold text-slate-900 leading-tight">NovaPilot</div>
          <div className="text-[11px] text-slate-400">LangGraph · Hybrid RAG 助理</div>
        </div>
      </div>

      {/* Mode Switch */}
      <div className="p-3 pb-2">
        <div className="grid grid-cols-2 gap-1 p-1 bg-slate-100 rounded-xl text-xs font-medium">
          <button
            type="button"
            onClick={() => onTabChange('chat')}
            className={`flex items-center justify-center gap-1.5 py-2 rounded-lg transition-all ${
              activeTab === 'chat'
                ? 'bg-white text-indigo-700 shadow-xs'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <MessageSquare className="w-3.5 h-3.5" />
            对话工作台
          </button>
          <button
            type="button"
            onClick={() => onTabChange('kb')}
            className={`flex items-center justify-center gap-1.5 py-2 rounded-lg transition-all ${
              activeTab === 'kb'
                ? 'bg-white text-indigo-700 shadow-xs'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <Database className="w-3.5 h-3.5" />
            知识库管理
          </button>
        </div>
      </div>

      {/* New Chat Button */}
      <div className="px-3 pb-2">
        <button
          type="button"
          onClick={() => {
            onTabChange('chat');
            onNewSession();
          }}
          className="w-full flex items-center justify-center gap-2 py-2.5 px-3 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-sm font-medium shadow-xs transition-colors"
        >
          <Plus className="w-4 h-4" />
          新建对话
        </button>
      </div>

      {/* Conversation List */}
      <div className="flex-1 overflow-y-auto px-3 py-1 space-y-1">
        <div className="px-2 py-1 text-[11px] font-medium text-slate-400 uppercase tracking-wider">
          历史会话 ({sessions.length})
        </div>
        {sessions.length === 0 ? (
          <div className="px-3 py-6 text-center text-xs text-slate-400">
            暂无历史会话，开始提问即可自动创建
          </div>
        ) : (
          sessions.map((s) => {
            const isActive = activeTab === 'chat' && activeSessionId === s.id;
            const isEditing = editingId === s.id;

            return (
              <div
                key={s.id}
                onClick={() => {
                  if (!isEditing) {
                    onTabChange('chat');
                    onSelectSession(s.id);
                  }
                }}
                className={`group flex items-center justify-between gap-2 px-3 py-2.5 rounded-xl cursor-pointer transition-colors ${
                  isActive
                    ? 'bg-indigo-50 text-indigo-800'
                    : 'text-slate-700 hover:bg-slate-100/80'
                }`}
              >
                {isEditing ? (
                  <div
                    className="flex items-center gap-1 flex-1 min-w-0"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <input
                      maxLength={120}
                      value={editTitle}
                      onChange={(e) => setEditTitle(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' && !e.nativeEvent.isComposing) void commitRename(s.id);
                        if (e.key === 'Escape') setEditingId(null);
                      }}
                      autoFocus
                      className="flex-1 min-w-0 bg-white border border-indigo-300 rounded-md px-2 py-0.5 text-xs text-slate-800 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => void commitRename(s.id)}
                      className="p-1 text-emerald-600 hover:bg-emerald-50 rounded"
                    >
                      <Check className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setEditingId(null)}
                      className="p-1 text-slate-400 hover:bg-slate-200 rounded"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-medium truncate">{s.title}</div>
                      <div className="text-[11px] text-slate-400">
                        {s.message_count} 条消息
                        {s.attachment_count > 0 ? ` · ${s.attachment_count} 个附件` : ''}
                      </div>
                    </div>
                    <div
                      className="hidden group-hover:flex items-center gap-0.5 shrink-0"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <button
                        type="button"
                        title="重命名"
                        onClick={() => startRename(s)}
                        className="p-1.5 rounded-lg text-slate-400 hover:text-indigo-600 hover:bg-white"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                      </button>
                      <button
                        type="button"
                        title="删除会话"
                        onClick={() => void onDeleteSession(s.id)}
                        className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-white"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  </>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Footer Status & Settings */}
      <div className="p-3 border-t border-slate-100 bg-slate-50/70">
        <div className="flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl bg-white border border-slate-200/80">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
              <span
                className={`w-2 h-2 rounded-full shrink-0 ${
                  systemConfig?.llm_configured ? 'bg-emerald-500' : 'bg-amber-500'
                }`}
              />
              <span className="truncate">
                {systemConfig?.llm_model ?? '连接后端中…'}
              </span>
            </div>
            <div className="text-[11px] text-slate-400 truncate mt-0.5">
              {systemConfig
                ? systemConfig.llm_configured
                  ? `搜索: ${systemConfig.web_search_provider}`
                  : '请在 .env 中配置 API Key'
                : '等待服务响应'}
            </div>
          </div>
          <button
            type="button"
            onClick={onOpenSettings}
            title="模型与工具设置"
            className="p-2 rounded-lg text-slate-500 hover:text-indigo-600 hover:bg-indigo-50 transition-colors shrink-0"
          >
            <Settings2 className="w-4 h-4" />
          </button>
        </div>
      </div>
    </aside>
  );
}
