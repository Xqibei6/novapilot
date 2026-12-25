import type {
  ArtifactItem,
  AttachmentItem,
  KBDocument,
  KBSearchHit,
  KnowledgeBase,
  RetrievalMode,
  SessionDetail,
  SessionSummary,
  SourceItem,
  SystemConfig,
  ToolTraceItem,
} from '../types';

const API_BASE = '/api/v1';

function errorMessage(body: { error?: { message?: string }; detail?: unknown }, fallback: string) {
  if (body.error?.message) return body.error.message;
  if (typeof body.detail === 'string') return body.detail;
  if (Array.isArray(body.detail)) {
    return body.detail.map((e) => [e.loc?.at(-1), e.msg].filter(Boolean).join(' ')).join('，') || fallback;
  }
  return fallback;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    let msg = `请求失败 (${resp.status})`;
    try {
      const errBody = await resp.json();
      msg = errorMessage(errBody, msg);
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

export const api = {
  // System
  getSystemConfig: () => requestJson<SystemConfig>(`${API_BASE}/system/config`),

  // Sessions
  listSessions: () => requestJson<SessionSummary[]>(`${API_BASE}/sessions`),
  createSession: (title = '新对话', system_prompt?: string) =>
    requestJson<SessionDetail>(`${API_BASE}/sessions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title, system_prompt }),
    }),
  getSession: (id: string) => requestJson<SessionDetail>(`${API_BASE}/sessions/${id}`),
  renameSession: (id: string, title: string) =>
    requestJson<SessionSummary>(`${API_BASE}/sessions/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title }),
    }),
  deleteSession: (id: string) =>
    requestJson<{ message: string }>(`${API_BASE}/sessions/${id}`, { method: 'DELETE' }),
  uploadAttachments: (sessionId: string, files: File[]) => {
    const fd = new FormData();
    files.forEach((f) => fd.append('files', f));
    return requestJson<AttachmentItem[]>(`${API_BASE}/sessions/${sessionId}/attachments`, {
      method: 'POST',
      body: fd,
    });
  },
  deleteAttachment: (sessionId: string, attachmentId: string) =>
    requestJson<{ message: string }>(`${API_BASE}/sessions/${sessionId}/attachments/${attachmentId}`, {
      method: 'DELETE',
    }),

  // Knowledge Bases
  listKBs: () => requestJson<KnowledgeBase[]>(`${API_BASE}/knowledge-bases`),
  createKB: (name: string, description: string) =>
    requestJson<KnowledgeBase>(`${API_BASE}/knowledge-bases`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, description }),
    }),
  updateKB: (kbId: string, description: string) =>
    requestJson<KnowledgeBase>(`${API_BASE}/knowledge-bases/${kbId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ description }),
    }),
  deleteKB: (kbId: string) =>
    requestJson<{ message: string }>(`${API_BASE}/knowledge-bases/${kbId}`, { method: 'DELETE' }),
  listKBDocuments: (kbId: string) =>
    requestJson<KBDocument[]>(`${API_BASE}/knowledge-bases/${kbId}/documents`),
  uploadKBDocuments: (kbId: string, files: File[], chunkSize: number, chunkOverlap: number) => {
    const fd = new FormData();
    files.forEach((f) => fd.append('files', f));
    fd.append('chunk_size', String(chunkSize));
    fd.append('chunk_overlap', String(chunkOverlap));
    return requestJson<{ succeeded: KBDocument[]; failed: { filename: string; error: string }[] }>(
      `${API_BASE}/knowledge-bases/${kbId}/documents`,
      { method: 'POST', body: fd },
    );
  },
  deleteKBDocument: (kbId: string, docId: string) =>
    requestJson<{ message: string }>(`${API_BASE}/knowledge-bases/${kbId}/documents/${docId}`, {
      method: 'DELETE',
    }),
  searchKB: (query: string, kb_name: string | null, top_k = 5, use_rerank = true, mode: RetrievalMode = 'hybrid') =>
    requestJson<KBSearchHit[]>(`${API_BASE}/knowledge-bases/search`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query, kb_name: kb_name || null, top_k, use_rerank, mode }),
    }),
};

export interface StreamCallbacks {
  onSession?: (data: { conversation_id: string; title: string }) => void;
  onToken?: (content: string) => void;
  onToolStart?: (trace: ToolTraceItem) => void;
  onToolEnd?: (data: {
    call_id: string;
    tool_name: string;
    output_preview: string;
    duration_ms: number;
    status: 'success' | 'error';
  }) => void;
  onArtifacts?: (data: { artifacts: ArtifactItem[]; sources: SourceItem[] }) => void;
  onDone?: (data: { message_id: string; conversation_id: string; title: string }) => void;
  onError?: (message: string) => void;
}

export async function streamChat(
  payload: {
    conversation_id: string | null;
    query: string;
    system_prompt: string;
    history_turns: number;
    temperature: number;
    max_tokens: number;
    enabled_tools: string[];
  },
  callbacks: StreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const resp = await fetch(`${API_BASE}/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
    signal,
  });

  if (!resp.ok || !resp.body) {
    let msg = `请求失败 (${resp.status})`;
    try {
      const err = await resp.json();
      msg = errorMessage(err, msg);
    } catch {
      // ignore
    }
    callbacks.onError?.(msg);
    return;
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  let finished = false;

  const dispatchBlock = (block: string) => {
    const lines = block.split(/\r?\n/);
    let eventName = 'message';
    const dataLines: string[] = [];

    for (const line of lines) {
      if (line.startsWith('event:')) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim());
      }
    }

    if (dataLines.length === 0) return;
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(dataLines.join('\n')) as Record<string, unknown>;
    } catch {
      return;
    }

    if (eventName === 'session') {
      callbacks.onSession?.(parsed as { conversation_id: string; title: string });
    } else if (eventName === 'token') {
      callbacks.onToken?.(String(parsed.content ?? ''));
    } else if (eventName === 'tool_start') {
      callbacks.onToolStart?.({
        call_id: String(parsed.call_id ?? ''),
        tool_name: String(parsed.tool_name ?? ''),
        args: (parsed.args as Record<string, unknown>) ?? {},
        output_preview: '',
        duration_ms: 0,
        status: 'running',
      });
    } else if (eventName === 'tool_end') {
      callbacks.onToolEnd?.({
        call_id: String(parsed.call_id ?? ''),
        tool_name: String(parsed.tool_name ?? ''),
        output_preview: String(parsed.output_preview ?? ''),
        duration_ms: Number(parsed.duration_ms ?? 0),
        status: parsed.status === 'error' ? 'error' : 'success',
      });
    } else if (eventName === 'artifacts') {
      callbacks.onArtifacts?.(parsed as { artifacts: ArtifactItem[]; sources: SourceItem[] });
    } else if (eventName === 'done') {
      finished = true;
      callbacks.onDone?.(parsed as { message_id: string; conversation_id: string; title: string });
    } else if (eventName === 'error') {
      finished = true;
      callbacks.onError?.(String(parsed.message ?? '未知错误'));
    }
  };

  try {
    while (!finished) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split(/\r?\n\r?\n/);
      buffer = parts.pop() ?? '';
      for (const part of parts) {
        if (!finished && part.trim()) dispatchBlock(part);
      }
    }
    if (!finished && buffer.trim()) dispatchBlock(buffer);
    if (!finished) throw new Error('连接提前中断，请重新发送。');
  } finally {
    await reader.cancel().catch(() => {});
  }
}
