import { useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  Bot,
  Check,
  Code2,
  Copy,
  Database,
  ExternalLink,
  Globe,
  User,
} from 'lucide-react';
import type { ChatMessage } from '../types';
import { ToolTracePanel } from './ToolTracePanel';

function CodeBlock({ className, children }: { className?: string; children?: React.ReactNode }) {
  const [copied, setCopied] = useState(false);
  const raw = String(children ?? '').replace(/\n$/, '');
  const lang = className?.replace('language-', '') || '';

  const handleCopy = async () => {
    await navigator.clipboard.writeText(raw);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  if (!className && !raw.includes('\n')) {
    return <code>{children}</code>;
  }

  return (
    <div className="my-3 rounded-xl overflow-hidden border border-slate-800 bg-slate-900 text-slate-100">
      <div className="flex items-center justify-between px-3 py-1.5 bg-slate-800/90 text-xs text-slate-300">
        <span className="font-mono uppercase tracking-wide text-[11px]">{lang || 'code'}</span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 hover:text-white transition-colors"
        >
          {copied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
          <span>{copied ? '已复制' : '复制'}</span>
        </button>
      </div>
      <pre className="p-3.5 overflow-x-auto text-[13px] leading-relaxed font-mono">
        <code>{raw}</code>
      </pre>
    </div>
  );
}

export function MessageBubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === 'user';
  const [showCodeIdx, setShowCodeIdx] = useState<number | null>(null);
  const [lightboxUrl, setLightboxUrl] = useState<string | null>(null);

  return (
    <div className={`flex gap-3.5 ${isUser ? 'justify-end' : 'justify-start'}`}>
      {!isUser && (
        <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-indigo-600 to-violet-600 text-white flex items-center justify-center shrink-0 shadow-sm mt-0.5">
          <Bot className="w-4 h-4" />
        </div>
      )}

      <div className={`max-w-[84%] ${isUser ? 'order-1' : 'flex-1 min-w-0'}`}>
        {isUser ? (
          <div className="rounded-2xl rounded-tr-sm bg-indigo-600 text-white px-4 py-2.5 text-sm leading-relaxed shadow-sm whitespace-pre-wrap">
            {message.content}
          </div>
        ) : (
          <div className="rounded-2xl rounded-tl-sm bg-white border border-slate-200/80 px-4 py-3.5 shadow-xs">
            <ToolTracePanel traces={message.tool_traces} />

            {message.content ? (
              <div className="prose-chat text-sm text-slate-800">
                <ReactMarkdown
                  remarkPlugins={[remarkGfm]}
                  components={{
                    pre: ({ children }) => <>{children}</>,
                    code: ({ className, children }) => (
                      <CodeBlock className={className}>{children}</CodeBlock>
                    ),
                  }}
                >
                  {message.content}
                </ReactMarkdown>
              </div>
            ) : message.isStreaming ? (
              <div className="flex items-center gap-2 text-xs text-slate-400 py-1">
                <span className="inline-block w-2 h-2 rounded-full bg-indigo-500 animate-pulse" />
                正在思考并组织回答…
              </div>
            ) : null}

            {/* Artifacts: Generated Charts / Code */}
            {message.artifacts.length > 0 && (
              <div className="mt-3 pt-3 border-t border-slate-100 space-y-3">
                {message.artifacts.map((art, idx) => (
                  <div key={`${art.title}-${idx}`} className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
                    {art.type === 'image' && art.url && (
                      <div>
                        <div className="flex items-center justify-between mb-2">
                          <span className="text-xs font-medium text-slate-600">📊 生成图表 · {art.title}</span>
                          {art.code && (
                            <button
                              type="button"
                              onClick={() => setShowCodeIdx(showCodeIdx === idx ? null : idx)}
                              className="inline-flex items-center gap-1 text-xs text-indigo-600 hover:text-indigo-700"
                            >
                              <Code2 className="w-3.5 h-3.5" />
                              {showCodeIdx === idx ? '收起代码' : '查看绘图代码'}
                            </button>
                          )}
                        </div>
                        <img
                          src={art.url}
                          alt={art.title}
                          onClick={() => setLightboxUrl(art.url ?? null)}
                          className="rounded-lg border border-slate-200 bg-white max-h-96 object-contain cursor-zoom-in mx-auto"
                        />
                        {showCodeIdx === idx && art.code && (
                          <pre className="mt-2.5 p-3 rounded-lg bg-slate-900 text-slate-100 text-xs overflow-x-auto font-mono">
                            <code>{art.code}</code>
                          </pre>
                        )}
                      </div>
                    )}

                    {art.type === 'code' && art.code && (
                      <div>
                        <button
                          type="button"
                          onClick={() => setShowCodeIdx(showCodeIdx === idx ? null : idx)}
                          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-indigo-600"
                        >
                          <Code2 className="w-3.5 h-3.5" />
                          {showCodeIdx === idx ? '收起已执行的 Python 代码' : '查看已执行的 Python 代码'}
                        </button>
                        {showCodeIdx === idx && (
                          <pre className="mt-2 p-3 rounded-lg bg-slate-900 text-slate-100 text-xs overflow-x-auto font-mono">
                            <code>{art.code}</code>
                          </pre>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}

            {/* Source Citations */}
            {message.sources.length > 0 && (
              <div className="mt-3 pt-2.5 border-t border-slate-100">
                <div className="text-[11px] font-medium text-slate-400 mb-1.5">参考来源</div>
                <div className="flex flex-wrap gap-1.5">
                  {message.sources.map((src, idx) =>
                    src.url && /^https?:\/\//i.test(src.url) ? (
                      <a
                        key={idx}
                        href={src.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-slate-100 hover:bg-indigo-50 text-slate-600 hover:text-indigo-700 text-xs transition-colors max-w-[260px]"
                        title={src.snippet}
                      >
                        <Globe className="w-3 h-3 shrink-0" />
                        <span className="truncate">{src.title}</span>
                        <ExternalLink className="w-3 h-3 shrink-0 opacity-60" />
                      </a>
                    ) : (
                      <span
                        key={idx}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-indigo-50/80 text-indigo-700 text-xs max-w-[280px]"
                        title={src.snippet}
                      >
                        <Database className="w-3 h-3 shrink-0" />
                        <span className="truncate">
                          {src.kb_name ? `${src.kb_name} / ` : ''}
                          {src.title}
                        </span>
                      </span>
                    ),
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {isUser && (
        <div className="w-8 h-8 rounded-xl bg-slate-200 text-slate-700 flex items-center justify-center shrink-0 mt-0.5 order-2">
          <User className="w-4 h-4" />
        </div>
      )}

      {lightboxUrl && (
        <div
          onClick={() => setLightboxUrl(null)}
          className="fixed inset-0 z-50 bg-slate-950/80 flex items-center justify-center p-6 cursor-zoom-out"
        >
          <img
            src={lightboxUrl}
            alt="Zoomed chart"
            className="max-w-full max-h-full rounded-xl bg-white p-2 shadow-2xl"
          />
        </div>
      )}
    </div>
  );
}
