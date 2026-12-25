export interface ToolTraceItem {
  call_id: string;
  tool_name: string;
  args: Record<string, unknown>;
  output_preview: string;
  duration_ms: number;
  status: 'running' | 'success' | 'error';
}

export interface ArtifactItem {
  type: 'image' | 'code' | string;
  url?: string | null;
  title: string;
  code?: string | null;
}

export interface SourceItem {
  source_type: 'kb' | 'web' | 'file' | string;
  title: string;
  snippet: string;
  url?: string | null;
  kb_name?: string | null;
  score?: number | null;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  tool_traces: ToolTraceItem[];
  artifacts: ArtifactItem[];
  sources: SourceItem[];
  created_at: string;
  isStreaming?: boolean;
}

export interface AttachmentItem {
  id: string;
  filename: string;
  file_size: number;
  char_count: number;
  file_type: string;
  preview_text: string;
  created_at: string;
}

export interface SessionSummary {
  id: string;
  title: string;
  message_count: number;
  attachment_count: number;
  created_at: string;
  updated_at: string;
}

export interface SessionDetail {
  id: string;
  title: string;
  system_prompt: string;
  messages: ChatMessage[];
  attachments: AttachmentItem[];
  created_at: string;
  updated_at: string;
}

export interface KnowledgeBase {
  id: string;
  name: string;
  description: string;
  embedding_model: string;
  document_count: number;
  total_chunks: number;
  created_at: string;
  updated_at: string;
}

export interface KBDocument {
  id: string;
  kb_id: string;
  filename: string;
  file_size: number;
  chunk_count: number;
  chunk_size: number;
  chunk_overlap: number;
  status: string;
  error_message?: string | null;
  created_at: string;
}

export type RetrievalMode = 'hybrid' | 'vector' | 'bm25';

export interface KBSearchHit {
  kb_name: string;
  doc_id: string;
  filename: string;
  chunk_index: number;
  content: string;
  score: number;
  retrieval_method: string;
}

export interface ToolMeta {
  name: string;
  label: string;
  description: string;
  default_enabled: boolean;
}

export interface SystemConfig {
  retrieval_modes?: RetrievalMode[];
  llm_configured: boolean;
  embedding_configured: boolean;
  llm_model: string;
  llm_base_url: string;
  embedding_model: string;
  rerank_enabled: boolean;
  rerank_model?: string | null;
  web_search_provider: string;
  weather_provider: string;
  default_temperature: number;
  default_max_tokens: number;
  tools: ToolMeta[];
}

export interface ChatSettings {
  system_prompt: string;
  history_turns: number;
  temperature: number;
  max_tokens: number;
  enabled_tools: string[];
}
