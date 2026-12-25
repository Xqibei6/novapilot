import { useState } from 'react';
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  CloudSun,
  Code2,
  Database,
  FileText,
  Globe,
  Loader2,
  Wrench,
  XCircle,
} from 'lucide-react';
import type { ToolTraceItem } from '../types';

const TOOL_LABELS: Record<string, { label: string; icon: typeof Wrench }> = {
  search_knowledge_base: { label: '知识库混合检索', icon: Database },
  web_search: { label: '互联网搜索', icon: Globe },
  code_interpreter: { label: 'Python 代码解释器', icon: Code2 },
  get_weather: { label: '实时天气查询', icon: CloudSun },
  get_current_time: { label: '获取当前时间', icon: Clock },
  read_session_file: { label: '读取会话附件', icon: FileText },
};

export function ToolTracePanel({ traces }: { traces: ToolTraceItem[] }) {
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});

  if (!traces.length) return null;

  const toggle = (id: string) =>
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));

  return (
    <div className="mb-3 space-y-1.5">
      {traces.map((trace) => {
        const meta = TOOL_LABELS[trace.tool_name] ?? { label: trace.tool_name, icon: Wrench };
        const Icon = meta.icon;
        const isOpen = !!expandedIds[trace.call_id];

        return (
          <div
            key={trace.call_id}
            className="rounded-xl border border-slate-200/80 bg-slate-50/80 text-xs overflow-hidden"
          >
            <button
              type="button"
              onClick={() => toggle(trace.call_id)}
              className="w-full flex items-center justify-between gap-2 px-3 py-2 hover:bg-slate-100/70 transition-colors text-left"
            >
              <div className="flex items-center gap-2 min-w-0">
                {trace.status === 'running' ? (
                  <Loader2 className="w-3.5 h-3.5 text-indigo-600 animate-spin shrink-0" />
                ) : trace.status === 'error' ? (
                  <XCircle className="w-3.5 h-3.5 text-rose-500 shrink-0" />
                ) : (
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
                )}
                <Icon className="w-3.5 h-3.5 text-slate-500 shrink-0" />
                <span className="font-medium text-slate-700 truncate">{meta.label}</span>
                {trace.args && Object.keys(trace.args).length > 0 && (
                  <span className="text-slate-400 truncate max-w-[260px]">
                    {Object.entries(trace.args)
                      .map(([k, v]) => `${k}=${typeof v === 'string' ? v.slice(0, 40) : JSON.stringify(v)}`)
                      .join(', ')}
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 shrink-0 text-slate-400">
                {trace.duration_ms > 0 && <span>{trace.duration_ms} ms</span>}
                {isOpen ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
              </div>
            </button>

            {isOpen && (
              <div className="border-t border-slate-200/70 px-3 py-2.5 bg-white space-y-2">
                <div>
                  <div className="text-[11px] font-medium text-slate-400 mb-1">输入参数</div>
                  <pre className="text-[11px] bg-slate-900 text-slate-100 p-2.5 rounded-lg overflow-x-auto whitespace-pre-wrap">
                    {JSON.stringify(trace.args, null, 2)}
                  </pre>
                </div>
                {trace.output_preview && (
                  <div>
                    <div className="text-[11px] font-medium text-slate-400 mb-1">返回结果摘要</div>
                    <pre className="text-[11px] bg-slate-50 text-slate-700 border border-slate-200/70 p-2.5 rounded-lg overflow-x-auto whitespace-pre-wrap max-h-48">
                      {trace.output_preview}
                    </pre>
                  </div>
                )}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
