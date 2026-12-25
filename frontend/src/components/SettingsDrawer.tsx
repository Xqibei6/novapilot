import { X } from 'lucide-react';
import type { ChatSettings, SystemConfig } from '../types';

interface SettingsDrawerProps {
  open: boolean;
  onClose: () => void;
  settings: ChatSettings;
  onChange: (next: ChatSettings) => void;
  systemConfig: SystemConfig | null;
}

export function SettingsDrawer({
  open,
  onClose,
  settings,
  onChange,
  systemConfig,
}: SettingsDrawerProps) {
  if (!open) return null;

  const toggleTool = (toolName: string) => {
    const exists = settings.enabled_tools.includes(toolName);
    const nextTools = exists
      ? settings.enabled_tools.filter((t) => t !== toolName)
      : [...settings.enabled_tools, toolName];
    onChange({ ...settings, enabled_tools: nextTools });
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/30 backdrop-blur-[1px]" onClick={onClose}>
      <div
        className="w-full max-w-md bg-white h-full shadow-2xl border-l border-slate-200 flex flex-col"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="h-14 px-5 border-b border-slate-200 flex items-center justify-between">
          <h2 className="font-semibold text-slate-900">模型参数与 Agent 工具配置</h2>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-6 text-sm">
          {/* System Prompt */}
          <div>
            <label className="block font-medium text-slate-700 mb-1.5">系统提示词 (System Prompt)</label>
            <textarea
              rows={4}
              value={settings.system_prompt}
              onChange={(e) => onChange({ ...settings, system_prompt: e.target.value })}
              className="w-full rounded-xl border border-slate-200 p-3 text-xs leading-relaxed focus:outline-none focus:border-indigo-500"
            />
          </div>

          {/* Sliders */}
          <div className="space-y-4">
            <div>
              <div className="flex justify-between text-xs mb-1">
                <span className="font-medium text-slate-700">保留历史对话轮数</span>
                <span className="font-mono text-indigo-600">{settings.history_turns} 轮</span>
              </div>
              <input
                type="range"
                min={0}
                max={20}
                value={settings.history_turns}
                onChange={(e) => onChange({ ...settings, history_turns: Number(e.target.value) })}
                className="w-full accent-indigo-600"
              />
            </div>

            <div>
              <div className="flex justify-between text-xs mb-1">
                <span className="font-medium text-slate-700">采样温度 (Temperature)</span>
                <span className="font-mono text-indigo-600">{settings.temperature.toFixed(2)}</span>
              </div>
              <input
                type="range"
                min={0}
                max={1.5}
                step={0.05}
                value={settings.temperature}
                onChange={(e) => onChange({ ...settings, temperature: Number(e.target.value) })}
                className="w-full accent-indigo-600"
              />
            </div>

            <div>
              <div className="flex justify-between text-xs mb-1">
                <span className="font-medium text-slate-700">最大生成 Token 数</span>
                <span className="font-mono text-indigo-600">{settings.max_tokens}</span>
              </div>
              <input
                type="range"
                min={256}
                max={8192}
                step={256}
                value={settings.max_tokens}
                onChange={(e) => onChange({ ...settings, max_tokens: Number(e.target.value) })}
                className="w-full accent-indigo-600"
              />
            </div>
          </div>

          {/* Tool Toggles */}
          <div>
            <div className="font-medium text-slate-700 mb-2">启用 Agent 工具</div>
            <div className="space-y-2">
              {(systemConfig?.tools ?? []).map((tool) => {
                const checked = settings.enabled_tools.includes(tool.name);
                return (
                  <label
                    key={tool.name}
                    className="flex items-start gap-3 p-3 rounded-xl border border-slate-200/80 hover:bg-slate-50 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleTool(tool.name)}
                      className="mt-0.5 rounded accent-indigo-600"
                    />
                    <div className="min-w-0">
                      <div className="text-xs font-semibold text-slate-800">{tool.label}</div>
                      <div className="text-[11px] text-slate-500 mt-0.5">{tool.description}</div>
                    </div>
                  </label>
                );
              })}
            </div>
          </div>

          {/* Runtime Info */}
          {systemConfig && (
            <div className="rounded-xl bg-slate-50 border border-slate-200 p-3.5 text-xs space-y-1.5 text-slate-600">
              <div className="font-semibold text-slate-800 mb-1">后端运行环境（.env 配置）</div>
              <div>对话模型：<span className="font-mono">{systemConfig.llm_model}</span></div>
              <div>向量模型：<span className="font-mono">{systemConfig.embedding_model}</span></div>
              <div>重排模型：{systemConfig.rerank_enabled ? systemConfig.rerank_model : '未启用（使用 RRF 融合）'}</div>
              <div>联网搜索：{systemConfig.web_search_provider}</div>
              <div>天气服务：{systemConfig.weather_provider}</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
